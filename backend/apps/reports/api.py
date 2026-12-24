"""
API JSON de chamados (montada em /api/).

Todas as rotas que alteram dados exigem o token CSRF no cabeçalho
``X-CSRFToken`` (lido da meta tag ``csrf-token`` do template base).
"""
import json
import logging
import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import User, UserType
from apps.core.services.files import strip_image_metadata, validate_image_file
from apps.locations.services.geocoding import get_city_from_location
from apps.reports.models import (
    API_STATUS_ALIASES,
    Report,
    ReportCategory,
    ReportHistory,
    ReportStatus,
    ReportUrgencyVote,
)
from apps.reports.services.geo import distance_meters
from apps.reports.services.notifications import notify_report_update

logger = logging.getLogger(__name__)


def _order_by_priority(queryset):
    """Ordena por votos de urgência (desc) e data (desc)."""
    return queryset.annotate(
        vote_count=Count('urgency_votes', distinct=True)
    ).order_by('-vote_count', '-created_at')


@login_required
@require_GET
def get_reports(request):
    try:
        page = int(request.GET.get('page', 1))
        per_page = min(int(request.GET.get('per_page', 50)), 100)

        qs = Report.visible_to(request.user).select_related('user', 'assigned_user')

        status = request.GET.get('status')
        if status:
            qs = qs.filter(status=status)

        category = request.GET.get('category')
        if category:
            qs = qs.filter(category=category)

        qs = _order_by_priority(qs)
        paginator = Paginator(qs, per_page)
        page_obj = paginator.get_page(page)

        return JsonResponse({
            'success': True,
            'data': [r.to_dict() for r in page_obj],
            'pagination': {
                'page': page_obj.number,
                'per_page': per_page,
                'total': paginator.count,
                'pages': paginator.num_pages,
                'has_next': page_obj.has_next(),
                'has_prev': page_obj.has_previous(),
            },
        })
    except Exception as e:
        logger.exception(f'Erro ao listar reports: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao buscar denúncias'}, status=500)


@login_required
@require_POST
def vote_report_urgency(request, report_id):
    try:
        if not request.user.is_citizen:
            return JsonResponse({'success': False, 'error': 'Somente cidadãos podem votar urgência em chamados.'}, status=403)

        report = Report.objects.filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)

        if report.user_id == request.user.id:
            return JsonResponse({'success': False, 'error': 'Você não pode votar urgência no seu próprio chamado.'}, status=400)

        if request.user.municipio_origem_id and report.municipio_ibge_id:
            if request.user.municipio_origem_id != report.municipio_ibge_id:
                return JsonResponse({'success': False, 'error': 'Você só pode votar em chamados do seu município.'}, status=403)

        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            data = {}

        lat = data.get('lat')
        lng = data.get('lng')
        if lat is None or lng is None:
            return JsonResponse({'success': False, 'error': 'Para votar, informe sua localização atual (lat/lng).'}, status=400)

        try:
            user_lat = float(lat)
            user_lng = float(lng)
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'error': 'Coordenadas inválidas para votação.'}, status=400)

        max_distance_m = settings.URGENCY_VOTE_MAX_DISTANCE_METERS
        distance_m = distance_meters(user_lat, user_lng, report.lat, report.lng)
        if distance_m > max_distance_m:
            return JsonResponse({
                'success': False,
                'error': f'Votação permitida apenas no mesmo local do chamado (até {max_distance_m}m).',
                'distance_m': round(distance_m, 1),
            }, status=403)

        if ReportUrgencyVote.objects.filter(report=report, user=request.user).exists():
            return JsonResponse({
                'success': False,
                'error': 'Você já votou neste chamado.',
                'urgency_votes_count': report.urgency_votes_count,
            }, status=409)

        try:
            ReportUrgencyVote.objects.create(report=report, user=request.user)
        except IntegrityError:
            return JsonResponse({'success': False, 'error': 'Você já votou neste chamado.'}, status=409)
        ReportHistory.objects.create(
            report=report,
            user=request.user,
            action='voto_urgencia',
            comment='Chamado recebeu um voto de urgência',
        )

        report.refresh_from_db()
        return JsonResponse({
            'success': True,
            'message': 'Voto de urgência registrado com sucesso.',
            'urgency_votes_count': report.urgency_votes_count,
        }, status=201)

    except Exception as e:
        logger.exception(f'Erro ao votar urgência no report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao registrar voto de urgência'}, status=500)


def _reached_report_limit(user) -> bool:
    """Diz se o cidadão já abriu, na última hora, o máximo de chamados permitido."""
    limit = settings.REPORT_LIMIT_PER_HOUR
    if not limit or not user.is_citizen:
        return False
    since = timezone.now() - timedelta(hours=1)
    return Report.objects.filter(user=user, created_at__gte=since).count() >= limit


def _report_limit_response():
    message = (f'Você pode abrir até {settings.REPORT_LIMIT_PER_HOUR} chamados por hora. '
               'Tente novamente mais tarde.')
    return JsonResponse({'success': False, 'errors': [message]}, status=429)


@login_required
@require_POST
def create_report(request):
    try:
        # Barra cedo, antes de consultar o mapa e processar a foto
        if _reached_report_limit(request.user):
            return _report_limit_response()

        payload = request.POST.dict() if request.POST else {}
        if not payload and request.body:
            try:
                payload = json.loads(request.body)
            except (json.JSONDecodeError, ValueError):
                payload = {}

        def get_value(field, default=None):
            value = payload.get(field, default)
            return value if value not in ('', None) else default

        required_fields = ['title', 'description', 'category', 'lat', 'lng']
        errors = [f'Campo {f} é obrigatório' for f in required_fields if not get_value(f)]
        if errors:
            return JsonResponse({'success': False, 'errors': errors}, status=400)

        try:
            lat = float(get_value('lat'))
            lng = float(get_value('lng'))
            if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
                return JsonResponse({'success': False, 'errors': ['Coordenadas inválidas']}, status=400)
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'errors': ['Latitude e longitude devem ser números']}, status=400)

        if get_value('category') not in ReportCategory.values:
            return JsonResponse({'success': False, 'errors': ['Categoria inválida']}, status=400)

        # O município vem das coordenadas; o que o cliente enviar é ignorado
        place = get_city_from_location(lat, lng)
        if not place.get('valid'):
            return JsonResponse({'success': False, 'errors': [place.get('error')]}, status=400)
        municipio_ibge_id = place['municipio_ibge_id']

        is_anonymous = str(payload.get('anonymous', '')).lower() in {'1', 'true', 'on', 'yes'}

        image_path = None
        if 'image' in request.FILES:
            file = request.FILES['image']
            if file and file.name:
                validation = validate_image_file(file, max_size_mb=settings.REPORT_IMAGE_MAX_SIZE_MB)
                if not validation.get('valid'):
                    return JsonResponse({'success': False, 'errors': [validation.get('message')]}, status=400)
                ext = os.path.splitext(validation.get('safe_filename') or '')[1].lower()
                try:
                    clean_file = strip_image_metadata(file)
                except (OSError, ValueError):
                    return JsonResponse({'success': False, 'errors': ['Não foi possível ler a imagem']}, status=400)
                image_path = default_storage.save(f'{uuid.uuid4().hex}{ext}', clean_file)

        orgao = User.objects.filter(
            user_type=UserType.AGENCY,
            municipio_ibge_id=municipio_ibge_id,
            is_active=True,
            is_approved=True,
        ).first()

        with transaction.atomic():
            # Trava o cadastro para que envios simultâneos não passem juntos do limite
            User.objects.select_for_update().get(pk=request.user.pk)
            report = None
            if not _reached_report_limit(request.user):
                report = Report.objects.create(
                    title=get_value('title'),
                    description=get_value('description'),
                    category=get_value('category'),
                    lat=lat,
                    lng=lng,
                    image_path=image_path,
                    status=ReportStatus.OPEN,
                    user=request.user,
                    municipio_ibge_id=municipio_ibge_id,
                    municipio_nome=place['municipio'],
                    municipio_uf=place['uf'],
                    assigned_user=orgao,
                    is_anonymous=is_anonymous,
                )

        if report is None:
            if image_path:
                default_storage.delete(image_path)
            return _report_limit_response()

        ReportHistory.objects.create(
            report=report,
            user=request.user,
            action='criado',
            new_status=ReportStatus.OPEN,
            comment='Chamado criado anonimamente' if is_anonymous else f'Chamado criado por {request.user.name}',
        )

        logger.info(f'Report criado: {report.id} - {report.title}')
        return JsonResponse({'success': True, 'data': report.to_dict(), 'message': 'Denúncia criada com sucesso'}, status=201)

    except Exception as e:
        logger.exception(f'Erro ao criar report: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao criar denúncia'}, status=500)


@login_required
@require_GET
def get_report(request, report_id):
    try:
        report = Report.visible_to(request.user).select_related('user', 'assigned_user').filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)
        return JsonResponse({'success': True, 'data': report.to_dict()})
    except Exception as e:
        logger.exception(f'Erro ao buscar report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao buscar denúncia'}, status=500)


@login_required
@require_POST
def update_report_status(request, report_id):
    try:
        if not (request.user.is_agency or request.user.is_admin):
            return JsonResponse({'success': False, 'error': 'Apenas órgãos ou administradores podem atualizar chamados'}, status=403)

        report = Report.visible_to(request.user).filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)

        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            data = {}

        new_status = data.get('status')
        comment = data.get('comment', '')

        aliases = {alias: status for status, alias in API_STATUS_ALIASES.items()}
        canonical_status = aliases.get(new_status, new_status) if isinstance(new_status, str) else None
        if canonical_status not in ReportStatus.values:
            valid = sorted([*ReportStatus.values, *aliases])
            return JsonResponse({'success': False, 'error': f'Status inválido. Use: {", ".join(valid)}'}, status=400)

        old_status = report.status
        report.status = canonical_status
        # Usado nas métricas de tempo de resolução do painel do órgão
        if canonical_status == ReportStatus.RESOLVED:
            if old_status != ReportStatus.RESOLVED:
                report.completed_at = timezone.now()
        else:
            report.completed_at = None
        if not report.assigned_user_id:
            report.assigned_user = request.user
        report.save()

        ReportHistory.objects.create(
            report=report,
            user=request.user,
            action='status_alterado',
            old_status=old_status,
            new_status=canonical_status,
            comment=comment or f'Status alterado de {old_status} para {new_status}',
        )
        if canonical_status != old_status:
            notify_report_update(report, request.user, request, new_status=canonical_status, comment=comment)

        return JsonResponse({'success': True, 'data': report.to_dict(), 'message': 'Status atualizado com sucesso'})

    except Exception as e:
        logger.exception(f'Erro ao atualizar report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao atualizar denúncia'}, status=500)


@login_required
@require_http_methods(["POST", "DELETE"])
def delete_report(request, report_id):
    try:
        if not request.user.is_admin:
            return JsonResponse({'success': False, 'error': 'Apenas administradores podem deletar denúncias'}, status=403)

        report = Report.objects.filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)

        if report.image_path:
            try:
                default_storage.delete(report.image_path)
            except Exception as img_err:
                logger.warning(f'Erro ao deletar imagem: {img_err}')

        report.delete()
        return JsonResponse({'success': True, 'message': 'Denúncia deletada com sucesso'})

    except Exception as e:
        logger.exception(f'Erro ao deletar report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao deletar denúncia'}, status=500)


@login_required
@require_GET
def get_report_history(request, report_id):
    try:
        report = Report.visible_to(request.user).filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)
        history = ReportHistory.objects.filter(report=report).select_related('user', 'report').order_by('created_at')
        return JsonResponse({'success': True, 'data': [h.to_dict() for h in history]})
    except Exception as e:
        logger.exception(f'Erro ao buscar histórico do report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao buscar histórico'}, status=500)


@login_required
@require_POST
def add_comment(request, report_id):
    try:
        if not request.user.is_agency:
            return JsonResponse({'success': False, 'error': 'Apenas órgãos competentes podem adicionar comentários'}, status=403)

        report = Report.visible_to(request.user).filter(pk=report_id).first()
        if not report:
            return JsonResponse({'success': False, 'error': 'Denúncia não encontrada'}, status=404)

        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            data = {}

        comment = (data.get('comment') or '').strip()
        if not comment:
            return JsonResponse({'success': False, 'error': 'Comentário não pode ser vazio'}, status=400)

        history_entry = ReportHistory.objects.create(
            report=report,
            user=request.user,
            action='comentario',
            comment=comment,
        )
        report.save(update_fields=['updated_at'])
        notify_report_update(report, request.user, request, comment=comment)

        return JsonResponse({'success': True, 'data': history_entry.to_dict(), 'message': 'Comentário adicionado com sucesso'}, status=201)

    except Exception as e:
        logger.exception(f'Erro ao adicionar comentário ao report {report_id}: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao adicionar comentário'}, status=500)


@require_GET
def get_stats(request):
    try:
        stats = Report.objects.aggregate(
            total=Count('id'),
            abertos=Count('id', filter=Q(status='aberto')),
            visualizados=Count('id', filter=Q(status='visualizado')),
            em_andamento=Count('id', filter=Q(status='em_andamento')),
            resolvidos=Count('id', filter=Q(status='resolvido')),
            rejeitados=Count('id', filter=Q(status='rejeitado')),
        )
        counts = dict(Report.objects.values_list('category').annotate(total=Count('id')))
        categories = {cat: counts.get(cat, 0) for cat in ReportCategory.values}

        return JsonResponse({
            'success': True,
            'data': {
                'total': stats['total'] or 0,
                'by_status': {
                    'aberto': stats['abertos'] or 0,
                    'visualizado': stats['visualizados'] or 0,
                    'em_andamento': stats['em_andamento'] or 0,
                    'resolvido': stats['resolvidos'] or 0,
                    'rejeitado': stats['rejeitados'] or 0,
                },
                'by_category': categories,
            },
        })
    except Exception as e:
        logger.exception(f'Erro ao buscar estatísticas: {e}')
        return JsonResponse({'success': False, 'error': 'Erro interno ao buscar estatísticas'}, status=500)
