import pytest
from django.contrib import admin
from django.test import RequestFactory

from pagamentos.models import Pagamento
from tests.test_pagamentos import criar_pagamento, criar_pedido_simples, criar_unidade


@pytest.mark.django_db
def test_admin_consulta_pagamentos_sem_editar_historico_financeiro():
    unidade = criar_unidade("admin-pag")
    pagamento = criar_pagamento(unidade, criar_pedido_simples(unidade))
    administrador = admin.site._registry[Pagamento]
    requisicao = RequestFactory().get("/admin/pagamentos/pagamento/")

    assert list(administrador.get_queryset(requisicao)) == [pagamento]
    assert administrador.has_add_permission(requisicao) is False
    assert administrador.has_change_permission(requisicao, pagamento) is False
    assert administrador.has_delete_permission(requisicao, pagamento) is False
