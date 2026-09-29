from config.excecoes import tratar_excecao_api
from pedidos.visoes_impressao import ConflitoImpressao


def test_conflito_de_impressao_preserva_codigo_e_orientacao():
    mensagem = "Outra estação da cozinha está recebendo as comandas."
    resposta = tratar_excecao_api(ConflitoImpressao(mensagem), {})

    assert resposta.status_code == 409
    assert resposta.data == {
        "erro": {"codigo": "IMPRESSAO_INDISPONIVEL", "mensagem": mensagem}
    }
