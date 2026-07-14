import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory

from cardapio.models import Adicional, Categoria, GrupoAdicional, Produto
from unidades.models import Unidade, VinculoUsuarioUnidade


@pytest.mark.django_db
def test_admin_registra_todo_o_cardapio_com_consulta_global_explicita() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Admin", slug="admin")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Cafés",
    )

    for modelo in (Categoria, Produto, GrupoAdicional, Adicional):
        assert modelo in admin.site._registry

    administrador_categoria = admin.site._registry[Categoria]
    requisicao = RequestFactory().get("/admin/cardapio/categoria/")

    assert list(administrador_categoria.get_queryset(requisicao)) == [categoria]


def test_admin_disponibiliza_acesso_a_contas_e_unidades() -> None:
    assert get_user_model() in admin.site._registry
    assert Unidade in admin.site._registry
    assert VinculoUsuarioUnidade in admin.site._registry

    resposta = Client().get("/admin/login/")

    assert resposta.status_code == 200
