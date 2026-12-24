"""Limite de chamados por cidadão, contra envio em massa."""
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.reports import api
from apps.reports.models import Report
from conftest import MUNICIPIO


@pytest.fixture(autouse=True)
def geocoding(monkeypatch):
    result = {'valid': True, 'municipio': MUNICIPIO['nome'], 'uf': MUNICIPIO['uf'],
              'municipio_ibge_id': MUNICIPIO['id']}
    monkeypatch.setattr('apps.reports.api.get_city_from_location', lambda lat, lng: result)


def send(client, **extra):
    data = {'title': 'Buraco', 'description': 'Na via', 'category': 'via_publica',
            'lat': '-27.59', 'lng': '-48.54'}
    data.update(extra)
    return client.post(reverse('api_create_report'), data)


def existing_report(user, *, minutes_ago=0):
    return Report.objects.create(
        user=user, title='Antigo', category='via_publica', description='Na via',
        lat=-27.59, lng=-48.54, created_at=timezone.now() - timedelta(minutes=minutes_ago),
    )


@pytest.fixture
def logged_in(client, citizen, agency, settings):
    settings.REPORT_LIMIT_PER_HOUR = 5
    client.force_login(citizen)
    return client


@pytest.mark.django_db
class TestCreationLimit:
    def test_sixth_report_within_an_hour_is_refused(self, logged_in):
        statuses = [send(logged_in).status_code for _ in range(5)]

        refused = send(logged_in)

        assert statuses == [201] * 5
        assert refused.status_code == 429
        assert '5 chamados por hora' in refused.json()['errors'][0]
        assert Report.objects.count() == 5

    def test_anonymous_reports_count_too(self, logged_in):
        for _ in range(5):
            send(logged_in, anonymous='on')

        assert send(logged_in, anonymous='on').status_code == 429

    def test_reports_older_than_an_hour_do_not_count(self, logged_in, citizen):
        for _ in range(5):
            existing_report(citizen, minutes_ago=61)

        assert send(logged_in).status_code == 201

    def test_invalid_attempts_do_not_count(self, logged_in):
        for _ in range(8):
            send(logged_in, category='inexistente')

        assert send(logged_in).status_code == 201

    def test_one_citizen_does_not_affect_another(self, logged_in, other_citizen):
        for _ in range(5):
            existing_report(other_citizen)

        assert send(logged_in).status_code == 201

    def test_zero_turns_the_limit_off(self, logged_in, citizen, settings):
        settings.REPORT_LIMIT_PER_HOUR = 0
        for _ in range(9):
            existing_report(citizen)

        assert send(logged_in).status_code == 201

    def test_simultaneous_requests_cannot_exceed_the_limit(self, logged_in, citizen, monkeypatch):
        """Outros envios terminam enquanto este ainda consulta o município."""
        for _ in range(4):
            existing_report(citizen)
        locate = api.get_city_from_location

        def slow_locate(lat, lng):
            existing_report(citizen)
            return locate(lat, lng)

        monkeypatch.setattr(api, 'get_city_from_location', slow_locate)

        assert send(logged_in).status_code == 429
        assert Report.objects.count() == 5
