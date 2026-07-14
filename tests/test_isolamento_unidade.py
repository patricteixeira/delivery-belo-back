import pytest

from cardapio.models import Categoria
from unidades.escopo import ConsultaSemEscopoDeUnidade
from unidades.models import Unidade


@pytest.mark.django_db
def test_cardapio_de_uma_unidade_nao_expoe_dados_de_outra() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    categoria_bh = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Cafés de Minas",
    )
    Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Cafés de São Paulo",
    )

    categorias_bh = list(Categoria.objetos.por_unidade(unidade_bh))

    assert categorias_bh == [categoria_bh]


@pytest.mark.django_db
def test_consulta_operacional_sem_unidade_e_proibida() -> None:
    with pytest.raises(
        ConsultaSemEscopoDeUnidade,
        match=r"Use \.por_unidade",
    ):
        Categoria.objetos.all()
