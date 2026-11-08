"""Acesso ao Django Admin, separado do painel operacional."""

from hashlib import sha256
from time import time

from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.cache import cache
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from rest_framework.throttling import BaseThrottle

LIMITE_TENTATIVAS = 5
JANELA_SEGUNDOS = 60


class AutenticacaoAdmin(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_superuser:
            raise self.get_invalid_login_error()


class AdminBelo(AdminSite):
    login_form = AutenticacaoAdmin

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser

    @method_decorator(never_cache)
    @method_decorator(csrf_protect)
    def login(self, request, extra_context=None):
        if request.method == "POST":
            espera = _limitar_tentativas(request)
            if espera:
                return HttpResponse(
                    "Limite de tentativas excedido. Tente novamente em instantes.",
                    status=429,
                    content_type="text/plain; charset=utf-8",
                    headers={"Retry-After": str(espera)},
                )
        return super().login(request, extra_context)


def _limitar_tentativas(request):
    # A borda sobrescreve X-Forwarded-For. NUM_PROXIES=0 usa somente o par TCP.
    ip = BaseThrottle().get_ident(request) or ""
    resumo = sha256(ip.encode()).hexdigest()
    janela, segundo = divmod(int(time()), JANELA_SEGUNDOS)
    chave = f"django-admin:login:{janela}:{resumo}"
    # O cache compartilhado usa add/incr atômicos. A chave vive além da janela
    # para evitar disputa com o vencimento entre add e incr.
    if cache.add(chave, 1, timeout=2 * JANELA_SEGUNDOS):
        return 0
    try:
        tentativas = cache.incr(chave)
    except ValueError:
        return JANELA_SEGUNDOS - segundo
    return JANELA_SEGUNDOS - segundo if tentativas > LIMITE_TENTATIVAS else 0
