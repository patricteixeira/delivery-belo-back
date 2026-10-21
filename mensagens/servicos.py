from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from pedidos.models import Pedido
from unidades.models import Unidade

from .canal import obter_canal
from .models import Contato, EstadoEnvio, MensagemEnviada
from .telefones import normalizar_numero_whatsapp

# A Meta só aceita texto livre até 24 h depois da última mensagem do cliente.
JANELA_ATENDIMENTO = timedelta(hours=24)


def obter_ou_criar_contato(
    *, unidade: Unidade, numero: str, momento: datetime
) -> Contato:
    contato, _ = Contato.objetos.por_unidade(unidade).get_or_create(
        unidade=unidade,
        numero_e164=normalizar_numero_whatsapp(numero),
        defaults={"primeiro_contato_em": momento},
    )
    return contato


@transaction.atomic
def enviar_mensagem(
    *,
    contato: Contato,
    tipo: str,
    texto: str,
    chave: str,
    pedido: Pedido | None = None,
    momento: datetime | None = None,
) -> MensagemEnviada:
    """Envia uma vez por chave; fora da janela registra e não envia.

    O contato fica bloqueado durante o envio para que duas tarefas com a mesma
    chave (um retry do Celery, por exemplo) não mandem a mensagem duas vezes.
    """
    momento = momento or timezone.now()
    contato = (
        Contato.objetos.por_unidade(contato.unidade_id)
        .select_for_update()
        .get(pk=contato.pk)
    )
    mensagens = MensagemEnviada.objetos.por_unidade(contato.unidade_id)
    existente = mensagens.filter(chave=chave).first()
    if existente is not None:
        return existente

    registro = {
        "unidade_id": contato.unidade_id,
        "contato": contato,
        "pedido": pedido,
        "tipo": tipo,
        "texto": texto,
        "chave": chave,
    }
    janela_aberta = (
        contato.ultima_mensagem_cliente_em is not None
        and momento - contato.ultima_mensagem_cliente_em < JANELA_ATENDIMENTO
    )
    if not janela_aberta:
        return mensagens.create(**registro, estado=EstadoEnvio.FORA_DA_JANELA)

    identificador = obter_canal().enviar_texto(contato.numero_e164, texto)
    contato.ultima_atividade_em = momento
    contato.save(update_fields=["ultima_atividade_em", "atualizado_em"])
    return mensagens.create(
        **registro,
        estado=EstadoEnvio.ENVIADA,
        identificador_externo=identificador,
    )
