import json

import pytest
from django.urls import reverse

from apps.reports.models import Report, ReportHistory, ReportUrgencyVote
from apps.reports.services.geo import distance_meters
from conftest import MUNICIPIO


def test_distance_meters():
    assert distance_meters(0, 0, 0, 0) == 0
    assert 110_000 < distance_meters(0, 0, 1, 0) < 112_000


@pytest.mark.django_db
class TestCreateReport:
    @pytest.fixture(autouse=True)
    def geocoding(self, monkeypatch):
        """Evita chamar o Nominatim; cada teste pode trocar o resultado."""
        result = {
            'valid': True,
            'municipio': MUNICIPIO['nome'],
            'uf': MUNICIPIO['uf'],
            'municipio_ibge_id': MUNICIPIO['id'],
        }
        monkeypatch.setattr('apps.reports.api.get_city_from_location', lambda lat, lng: result)
        return result

    def payload(self, **extra):
        data = {
            'title': 'Buraco na rua',
            'description': 'Buraco grande na via',
            'category': 'via_publica',
            'lat': '-27.59',
            'lng': '-48.54',
            'municipio_ibge_id': MUNICIPIO['id'],
            'municipio_nome': MUNICIPIO['nome'],
            'municipio_uf': MUNICIPIO['uf'],
        }
        data.update(extra)
        return data

    def test_requires_login(self, client):
        response = client.post(reverse('api_create_report'), self.payload())
        assert response.status_code == 302

    def test_requires_csrf_token(self, csrf_client, citizen):
        csrf_client.force_login(citizen)
        response = csrf_client.post(reverse('api_create_report'), self.payload())
        assert response.status_code == 403

    def test_creates_report_with_image(self, client, citizen, agency, png_file):
        client.force_login(citizen)
        response = client.post(reverse('api_create_report'), self.payload(image=png_file))
        assert response.status_code == 201
        report = Report.objects.get()
        assert report.assigned_user == agency
        assert report.image_path.endswith('.png')
        assert ReportHistory.objects.filter(report=report, action='criado').exists()

    def test_rejects_unknown_category(self, client, citizen):
        client.force_login(citizen)
        response = client.post(reverse('api_create_report'), self.payload(category='inventada'))
        assert response.status_code == 400
        assert not Report.objects.exists()

    def test_ignores_municipality_sent_by_client(self, client, citizen, agency):
        client.force_login(citizen)
        data = self.payload(municipio_ibge_id=1, municipio_nome='Outra', municipio_uf='XX')
        assert client.post(reverse('api_create_report'), data).status_code == 201
        report = Report.objects.get()
        assert report.municipio_ibge_id == MUNICIPIO['id']
        assert report.municipio_nome == MUNICIPIO['nome']
        assert report.assigned_user == agency

    def test_rejects_location_without_municipality(self, client, citizen, geocoding):
        geocoding.clear()
        geocoding.update(valid=False, error='Município não identificado')
        client.force_login(citizen)
        response = client.post(reverse('api_create_report'), self.payload())
        assert response.status_code == 400
        assert not Report.objects.exists()

    def test_validates_required_fields(self, client, citizen):
        client.force_login(citizen)
        response = client.post(reverse('api_create_report'), {'title': 'x'})
        assert response.status_code == 400


@pytest.mark.django_db
class TestUrgencyVote:
    def vote(self, client, report, lat, lng):
        return client.post(
            reverse('api_vote_urgency', args=[report.id]),
            data=json.dumps({'lat': lat, 'lng': lng}),
            content_type='application/json',
        )

    def test_vote_near_report(self, client, other_citizen, report):
        client.force_login(other_citizen)
        response = self.vote(client, report, report.lat, report.lng)
        assert response.status_code == 201
        assert response.json()['urgency_votes_count'] == 1

    def test_vote_too_far(self, client, other_citizen, report):
        client.force_login(other_citizen)
        response = self.vote(client, report, report.lat + 1, report.lng)
        assert response.status_code == 403

    def test_cannot_vote_twice(self, client, other_citizen, report):
        ReportUrgencyVote.objects.create(report=report, user=other_citizen)
        client.force_login(other_citizen)
        response = self.vote(client, report, report.lat, report.lng)
        assert response.status_code == 409

    def test_cannot_vote_own_report(self, client, citizen, report):
        client.force_login(citizen)
        response = self.vote(client, report, report.lat, report.lng)
        assert response.status_code == 400


@pytest.mark.django_db
class TestUpdateStatus:
    def update(self, client, report, status):
        return client.post(
            reverse('api_update_report', args=[report.id]),
            data=json.dumps({'status': status, 'comment': 'ok'}),
            content_type='application/json',
        )

    def test_agency_updates_status(self, client, agency, report):
        client.force_login(agency)
        response = self.update(client, report, 'em_execucao')
        assert response.status_code == 200
        report.refresh_from_db()
        assert report.status == 'em_andamento'

    def test_citizen_cannot_update(self, client, citizen, report):
        client.force_login(citizen)
        assert self.update(client, report, 'resolvido').status_code == 403

    def test_invalid_status(self, client, agency, report):
        client.force_login(agency)
        assert self.update(client, report, 'xpto').status_code == 400

    def test_legacy_status_is_rejected(self, client, agency, report):
        client.force_login(agency)
        assert self.update(client, report, 'concluido').status_code == 400

    def test_resolving_records_completion_time(self, client, agency, report):
        client.force_login(agency)
        self.update(client, report, 'resolvido')
        report.refresh_from_db()
        assert report.completed_at is not None

        self.update(client, report, 'em_andamento')
        report.refresh_from_db()
        assert report.completed_at is None


@pytest.mark.django_db
def test_stats_counts_by_category(client, report):
    data = client.get(reverse('api_stats')).json()['data']
    assert data['total'] == 1
    assert data['by_category']['iluminacao'] == 1
    assert data['by_category']['via_publica'] == 0


@pytest.mark.django_db
def test_report_detail_marks_viewed_for_agency(client, agency, report):
    client.force_login(agency)
    assert client.get(reverse('report_detail', args=[report.id])).status_code == 200
    report.refresh_from_db()
    assert report.viewed_at is not None


@pytest.mark.django_db
def test_citizen_from_other_city_cannot_see_report(client, other_citizen, report):
    other_citizen.municipio_origem_id = 1
    other_citizen.save()
    client.force_login(other_citizen)
    response = client.get(reverse('report_detail', args=[report.id]))
    assert response.status_code == 302


@pytest.mark.django_db
def test_report_list_requires_login(client, report):
    assert client.get(reverse('api_get_reports')).status_code == 302


@pytest.mark.django_db
def test_report_list_hides_author_email(client, agency, report):
    client.force_login(agency)
    data = client.get(reverse('api_get_reports')).json()['data']
    assert data[0]['id'] == report.id
    assert 'user_email' not in data[0]


@pytest.mark.django_db
def test_update_status_with_non_string_returns_400(client, agency, report):
    client.force_login(agency)
    response = client.post(reverse('api_update_report', args=[report.id]),
                           data=json.dumps({'status': ['resolvido']}), content_type='application/json')
    assert response.status_code == 400


@pytest.mark.django_db
class TestOtherCityAccess:
    @pytest.fixture
    def other_agency(self, agency):
        agency.pk = None
        agency.email = 'outra@example.com'
        agency.cnpj = '00000000000191'
        agency.municipio_ibge_id = 1
        agency.save()
        return agency

    @pytest.fixture
    def outsider(self, other_citizen):
        other_citizen.municipio_origem_id = 1
        other_citizen.save()
        return other_citizen

    def post(self, client, name, report, data):
        return client.post(reverse(name, args=[report.id]), data=json.dumps(data), content_type='application/json')

    def test_agency_cannot_change_or_comment(self, client, report, other_agency):
        client.force_login(other_agency)
        assert self.post(client, 'api_update_report', report, {'status': 'resolvido'}).status_code == 404
        assert self.post(client, 'api_add_comment', report, {'comment': 'x'}).status_code == 404
        report.refresh_from_db()
        assert report.status == 'aberto'
        assert not ReportHistory.objects.filter(report=report).exists()

    def test_agency_page_does_not_mark_viewed(self, client, report, other_agency):
        client.force_login(other_agency)
        assert client.get(reverse('report_detail', args=[report.id])).status_code == 302
        report.refresh_from_db()
        assert report.viewed_at is None

    @pytest.mark.parametrize('user_fixture', ['outsider', 'other_agency'])
    def test_cannot_read(self, client, report, user_fixture, request):
        client.force_login(request.getfixturevalue(user_fixture))
        assert client.get(reverse('api_get_report', args=[report.id])).status_code == 404
        assert client.get(reverse('api_report_history', args=[report.id])).status_code == 404
        assert client.get(reverse('api_get_reports')).json()['data'] == []

    def test_author_keeps_access_after_moving(self, client, report, citizen):
        citizen.municipio_origem_id = 1
        citizen.save()
        client.force_login(citizen)
        assert client.get(reverse('api_get_report', args=[report.id])).status_code == 200
