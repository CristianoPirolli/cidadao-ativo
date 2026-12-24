"""Com o redirecionamento para HTTPS ligado, o Docker ainda consegue checar o app."""
import importlib

import pytest


@pytest.fixture(autouse=True)
def https_redirect_on(settings, monkeypatch):
    """Liga o redirecionamento, com as exceções que valem em produção."""
    monkeypatch.setenv('DJANGO_SECRET_KEY', 'chave-somente-para-teste')
    production = importlib.import_module('config.settings.production')
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = getattr(production, 'SECURE_REDIRECT_EXEMPT', [])


@pytest.mark.django_db
def test_healthcheck_answers_over_plain_http(client):
    """O healthcheck do container chama http://127.0.0.1:8000/health."""
    assert client.get('/health').status_code == 200


def test_pages_are_still_redirected_to_https(client):
    response = client.get('/login')

    assert response.status_code == 301
    assert response.url.startswith('https://')
