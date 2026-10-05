import pytest
from rest_framework.exceptions import ValidationError

from cardapio.serializadores import DisponibilidadeProdutoSerializer


@pytest.mark.parametrize("entrada", [[{"disponivel": False}], [], "disponivel"])
def test_disponibilidade_rejeita_corpo_que_nao_e_objeto(entrada):
    with pytest.raises(ValidationError):
        DisponibilidadeProdutoSerializer(data=entrada).is_valid(raise_exception=True)
