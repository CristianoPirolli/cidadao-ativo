"""Endereço de quem fez a requisição quando há um Nginx na frente."""


def client_ip(request) -> str:
    """
    IP usado no limite de tentativas.

    Em produção o ``REMOTE_ADDR`` é o do Nginx, igual para todo mundo. O Nginx
    sempre sobrescreve ``X-Real-IP`` com o endereço de quem se conectou a ele,
    então o valor enviado pelo navegador nunca chega até aqui.
    """
    return request.META.get('HTTP_X_REAL_IP') or request.META['REMOTE_ADDR']
