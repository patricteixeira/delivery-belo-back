import pytest

from mensagens.canal import CanalWhatsappFalso
from mensagens.models import EstadoEnvio, MensagemEnviada, TipoMensagem
from mensagens.servicos import enviar_mensagem, obter_ou_criar_contato

pytestmark = pytest.mark.django_db
pytest_plugins = ["tests.apoio_whatsapp"]


@pytest.fixture
def envios(monkeypatch) -> list[tuple[str, str]]:
    registrados: list[tuple[str, str]] = []
    original = CanalWhatsappFalso.enviar_texto

    def espiar(canal, numero_e164, texto):
        registrados.append((numero_e164, texto))
        return original(canal, numero_e164, texto)

    monkeypatch.setattr(CanalWhatsappFalso, "enviar_texto", espiar)
    return registrados


@pytest.fixture
def contato(bh_whatsapp, relogio):
    contato = obter_ou_criar_contato(
        unidade=bh_whatsapp, numero="+5531999990001", momento=relogio.agora
    )
    contato.ultima_mensagem_cliente_em = relogio.agora
    contato.save()
    return contato


def _enviar(contato, chave="saudacao:1"):
    return enviar_mensagem(
        contato=contato, tipo=TipoMensagem.SAUDACAO, texto="Boa tarde.", chave=chave
    )


def test_envia_dentro_da_janela(contato, envios):
    enviada = _enviar(contato)

    assert enviada.estado == EstadoEnvio.ENVIADA
    assert enviada.identificador_externo.startswith("falso-")
    assert envios == [("+5531999990001", "Boa tarde.")]


def test_nao_envia_fora_da_janela(contato, envios, relogio):
    relogio.avancar(hours=25)

    enviada = _enviar(contato)

    assert enviada.estado == EstadoEnvio.FORA_DA_JANELA
    assert enviada.identificador_externo == ""
    assert envios == []


def test_contato_que_nunca_escreveu_esta_fora_da_janela(bh_whatsapp, relogio, envios):
    contato = obter_ou_criar_contato(
        unidade=bh_whatsapp, numero="+5531999990002", momento=relogio.agora
    )

    assert _enviar(contato).estado == EstadoEnvio.FORA_DA_JANELA
    assert envios == []


def test_mesma_chave_nao_envia_duas_vezes(contato, envios):
    primeira = _enviar(contato, chave="pagamento:42")
    segunda = _enviar(contato, chave="pagamento:42")

    assert primeira.pk == segunda.pk
    assert len(envios) == 1
    assert MensagemEnviada.objetos.por_unidade(contato.unidade).count() == 1


def test_envio_atualiza_atividade_da_conversa(contato, relogio):
    relogio.avancar(minutes=3)

    _enviar(contato)

    contato.refresh_from_db()
    assert contato.ultima_atividade_em == relogio.agora


def test_contato_criado_com_numero_normalizado(bh_whatsapp, relogio):
    contato = obter_ou_criar_contato(
        unidade=bh_whatsapp, numero="553190971329", momento=relogio.agora
    )
    mesmo = obter_ou_criar_contato(
        unidade=bh_whatsapp, numero="+55 31 99097-1329", momento=relogio.agora
    )

    assert contato.numero_e164 == "+5531990971329"
    assert mesmo.pk == contato.pk
    assert contato.primeiro_contato_em == relogio.agora


def test_reentrega_antiga_nao_reabre_a_janela_real(contato, envios, relogio):
    momento_original = relogio.agora
    relogio.avancar(hours=25)

    enviada = enviar_mensagem(
        contato=contato,
        tipo=TipoMensagem.SAUDACAO,
        texto="Boa tarde.",
        chave="evento-antigo",
        momento=momento_original,
    )

    assert enviada.estado == EstadoEnvio.FORA_DA_JANELA
    assert envios == []
