import io
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import User
from apps.reports.models import Report, ReportHistory
from conftest import MUNICIPIO


@pytest.fixture(autouse=True)
def geocoding(monkeypatch):
    result = {'valid': True, 'municipio': MUNICIPIO['nome'], 'uf': MUNICIPIO['uf'],
              'municipio_ibge_id': MUNICIPIO['id']}
    monkeypatch.setattr('apps.reports.api.get_city_from_location', lambda lat, lng: result)


def create(client, **extra):
    data = {'title': 'Buraco', 'description': 'Na via', 'category': 'via_publica',
            'lat': '-27.59', 'lng': '-48.54'}
    data.update(extra)
    response = client.post(reverse('api_create_report'), data)
    assert response.status_code == 201
    return Report.objects.get(pk=response.json()['data']['id'])


@pytest.fixture
def anonymous_report(client, citizen, agency):
    citizen.telefone = '49999990000'
    citizen.save()
    client.force_login(citizen)
    return create(client, anonymous='on')


def assert_hides_author(response, citizen):
    content = response.content.decode()
    for value in (citizen.name, citizen.email, citizen.telefone):
        assert value not in content


@pytest.mark.django_db
def test_report_is_identified_by_default(client, citizen, agency):
    client.force_login(citizen)
    assert not create(client).is_anonymous


@pytest.mark.django_db
def test_keeps_link_to_author(anonymous_report, citizen):
    assert anonymous_report.is_anonymous
    assert anonymous_report.user == citizen


@pytest.mark.django_db
@pytest.mark.parametrize('viewer', ['agency', 'other_citizen', 'admin_user'])
def test_author_is_hidden(client, request, anonymous_report, citizen, viewer):
    client.force_login(request.getfixturevalue(viewer))
    args = [anonymous_report.id]
    for url in (reverse('report_detail', args=args), reverse('api_get_report', args=args),
                reverse('api_report_history', args=args), reverse('api_get_reports')):
        response = client.get(url)
        assert response.status_code == 200
        assert_hides_author(response, citizen)
    data = client.get(reverse('api_get_report', args=args)).json()['data']
    assert data['user_id'] is None
    assert data['user_name'] == 'Anônimo'
    assert client.get(reverse('api_report_history', args=args)).json()['data'][0]['user_id'] is None


@pytest.mark.django_db
def test_agency_dashboard_hides_author(client, anonymous_report, citizen, agency):
    client.force_login(agency)
    response = client.get(reverse('dashboard_agency'))
    assert response.status_code == 200
    assert_hides_author(response, citizen)


@pytest.mark.django_db
def test_author_is_still_notified(client, anonymous_report, citizen, agency, monkeypatch):
    sent = []
    monkeypatch.setattr('apps.reports.services.notifications.send_templated_email',
                        lambda subject, to, template, context: sent.extend(to))
    client.force_login(agency)
    response = client.post(reverse('api_update_report', args=[anonymous_report.id]),
                           data=json.dumps({'status': 'resolvido'}), content_type='application/json')
    assert response.status_code == 200
    assert sent == [citizen.email]
    assert_hides_author(response, citizen)


@pytest.mark.django_db
def test_voter_name_is_hidden(client, report, other_citizen, agency):
    ReportHistory.objects.create(report=report, user=other_citizen, action='voto_urgencia')
    client.force_login(agency)
    for url in (reverse('report_detail', args=[report.id]), reverse('api_report_history', args=[report.id])):
        assert other_citizen.name not in client.get(url).content.decode()


@pytest.fixture
def staff(db):
    """Administrador que não é o dono da plataforma."""
    return User.objects.create_superuser(email='staff@example.com', name='Equipe', password='senha-forte-123',
                                         privacy_accepted_at=timezone.now())


@pytest.mark.django_db
def test_django_admin_reveals_author_only_to_owner(client, anonymous_report, citizen, staff, owner):
    entry = anonymous_report.history.get()
    change_pages = [
        reverse('admin:reports_report_change', args=[anonymous_report.id]),
        reverse('admin:reports_reporthistory_change', args=[entry.id]),
    ]
    history_list = reverse('admin:reports_reporthistory_changelist')

    client.force_login(staff)
    for url in change_pages:
        content = client.get(url).content.decode()
        assert 'name="user"' not in content
    assert 'name="is_anonymous"' not in client.get(change_pages[0]).content.decode()
    assert 'name="report"' not in client.get(change_pages[1]).content.decode()
    assert citizen.email not in client.get(history_list).content.decode()
    for name, lookup, value in (
        ('reports_report', 'user__id__exact', citizen.id),
        ('reports_reporthistory', 'user__id__exact', citizen.id),
        ('reports_reporthistory', 'report__user__id__exact', citizen.id),
        ('accounts_user', 'reports_created__id__exact', anonymous_report.id),
        ('accounts_user', 'actions_made__id__exact', entry.id),
    ):
        assert client.get(reverse(f'admin:{name}_changelist'), {lookup: value}).status_code == 400, lookup
    assert client.get(reverse('admin:accounts_user_delete', args=[citizen.id])).status_code == 403

    client.force_login(owner)
    for url in change_pages:
        assert f'selected>{citizen.email}</option>' in client.get(url).content.decode()
    assert citizen.email in client.get(history_list).content.decode()


@pytest.mark.django_db
def test_photo_metadata_is_removed(client, citizen, agency, settings):
    exif = Image.Exif()
    exif[0x010F] = 'FabricanteSecreto'
    exif[0x0112] = 6  # girar 90 graus
    exif[0x8825] = {1: 'S', 2: (27.0, 35.0, 0.0)}
    buffer = io.BytesIO()
    Image.new('RGB', (20, 10), 'blue').save(buffer, format='JPEG', exif=exif)
    assert b'FabricanteSecreto' in buffer.getvalue()

    client.force_login(citizen)
    report = create(client, image=SimpleUploadedFile('a.jpg', buffer.getvalue(), content_type='image/jpeg'))

    saved = (settings.MEDIA_ROOT / report.image_path).read_bytes()
    assert b'FabricanteSecreto' not in saved
    image = Image.open(io.BytesIO(saved))
    assert not image.getexif()
    assert image.size == (10, 20)
