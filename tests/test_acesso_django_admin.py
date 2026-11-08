import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client
from rest_framework.settings import api_settings

ROTA_LOGIN = "/admin/login/"
SENHA_TESTE = "senha-exclusiva-dos-testes-do-admin"


@pytest.fixture(autouse=True)
def cache_vazio():
    cache.clear()
    yield
    cache.clear()


def tentar_login(cliente, nome, ip, **cabecalhos):
    return cliente.post(
        ROTA_LOGIN,
        {
            "username": nome,
            "password": SENHA_TESTE,
            "csrfmiddlewaretoken": cliente.cookies["csrftoken"].value,
        },
        REMOTE_ADDR=ip,
        **cabecalhos,
    )


@pytest.mark.django_db
def test_login_administrativo_exige_superusuario_ativo():
    usuarios = get_user_model().objects
    staff = usuarios.create_user(username="staff", password=SENHA_TESTE, is_staff=True)
    usuarios.create_superuser(username="root-admin", password=SENHA_TESTE)
    cliente = Client(enforce_csrf_checks=True)
    cliente.get(ROTA_LOGIN)

    resposta = tentar_login(cliente, staff.username, "192.0.2.1")
    assert resposta.status_code == 200
    assert cliente.get("/admin/").status_code == 302
    cliente.force_login(staff)
    assert cliente.get("/admin/").status_code == 302

    resposta = tentar_login(cliente, "root-admin", "192.0.2.2")
    assert resposta.status_code == 302
    assert cliente.get("/admin/").status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("proxies_confiaveis", [0, 1])
def test_admin_limita_tentativas_sem_aceitar_prefixo_forjado(
    monkeypatch, proxies_confiaveis
):
    monkeypatch.setattr(api_settings, "NUM_PROXIES", proxies_confiaveis)
    cliente = Client(enforce_csrf_checks=True)
    cliente.get(ROTA_LOGIN)

    for tentativa in range(5):
        resposta = tentar_login(
            cliente,
            f"ausente-{tentativa}",
            "192.0.2.2",
            HTTP_X_FORWARDED_FOR=f"203.0.113.{tentativa + 1}, 198.51.100.10",
        )
        assert resposta.status_code == 200

    resposta = tentar_login(
        cliente,
        "outro",
        "192.0.2.2",
        HTTP_X_FORWARDED_FOR="203.0.113.99, 198.51.100.10",
    )
    assert resposta.status_code == 429
    assert 1 <= int(resposta["Retry-After"]) <= 60
    assert "no-store" in resposta["Cache-Control"]
    assert cliente.get(ROTA_LOGIN).status_code == 200
    assert (
        tentar_login(
            cliente, "outro", "192.0.2.3", HTTP_X_FORWARDED_FOR="198.51.100.11"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_admin_recusa_post_sem_csrf_antes_de_contabilizar_tentativas():
    cliente = Client(enforce_csrf_checks=True)
    cliente.get(ROTA_LOGIN)
    for _ in range(6):
        resposta = cliente.post(ROTA_LOGIN, REMOTE_ADDR="192.0.2.1")
        assert resposta.status_code == 403
    assert tentar_login(cliente, "ausente", "192.0.2.1").status_code == 200
