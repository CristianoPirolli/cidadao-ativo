"""O limite de tentativas vale por pessoa, mesmo com o Nginx na frente."""
import importlib

import pytest
from django.core.cache import cache
from django.urls import reverse

NGINX = '172.18.0.5'  # o Django só enxerga este endereço de conexão


@pytest.fixture(autouse=True)
def production_ip_settings(settings, monkeypatch):
    """Usa a mesma regra de identificação de IP que vale em produção."""
    monkeypatch.setenv('DJANGO_SECRET_KEY', 'chave-somente-para-teste')
    production = importlib.import_module('config.settings.production')
    settings.RATELIMIT_IP_META_KEY = getattr(production, 'RATELIMIT_IP_META_KEY', None)
    cache.clear()
    yield
    cache.clear()


def attempt_login(client, **meta):
    data = {'login_id': 'ninguem@example.com', 'password': 'errada'}
    return client.post(reverse('login'), data, **meta).status_code


@pytest.mark.django_db
class TestLimitPerPerson:
    def test_one_person_does_not_lock_out_the_others(self, client):
        for _ in range(11):
            attempt_login(client, REMOTE_ADDR=NGINX, HTTP_X_REAL_IP='203.0.113.10')

        assert attempt_login(client, REMOTE_ADDR=NGINX, HTTP_X_REAL_IP='203.0.113.99') == 200

    def test_the_same_person_is_still_limited(self, client):
        statuses = [
            attempt_login(client, REMOTE_ADDR=NGINX, HTTP_X_REAL_IP='203.0.113.10')
            for _ in range(11)
        ]

        assert statuses == [200] * 10 + [429]

    def test_without_nginx_the_connection_address_is_used(self, client):
        for _ in range(11):
            attempt_login(client, REMOTE_ADDR='198.51.100.1')

        assert attempt_login(client, REMOTE_ADDR='198.51.100.1') == 429
        assert attempt_login(client, REMOTE_ADDR='198.51.100.2') == 200
