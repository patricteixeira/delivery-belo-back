from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from pedidos.models import Pedido
from unidades.models import Unidade
from unidades.servicos import calcular_aberto_agora, calcular_proxima_abertura

from . import textos
from .canal import MensagemEntrada, obter_canal
from .models import (
    Contato,
    EstadoEnvio,
    MensagemEnviada,
    MensagemRecebida,
    TipoMensagem,
)
from .telefones import normalizar_numero_whatsapp

# A Meta só aceita texto livre até 24 h depois da última mensagem do cliente.
JANELA_ATENDIMENTO = timedelta(hours=24)
# Sem nenhuma mensagem — do cliente, do bot ou da equipe — por este tempo, a próxima
# mensagem abre uma conversa nova e recebe saudação.
INTERVALO_CONVERSA_NOVA = timedelta(hours=6)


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


@transaction.atomic
def registrar_mensagem_recebida(*, unidade: Unidade, entrada: MensagemEntrada) -> None:
    """Registra a mensagem e decide se o bot fala.

    O bot fala pouco de propósito: saúda conversas novas e avisa quando a casa está
    fechada. Todo o resto fica para a equipe, no mesmo chat.
    """
    momento = entrada.recebida_em
    contato = obter_ou_criar_contato(
        unidade=unidade, numero=entrada.numero_cliente, momento=momento
    )
    contato = (
        Contato.objetos.por_unidade(unidade).select_for_update().get(pk=contato.pk)
    )
    if not _registrar_uma_vez(unidade, contato, entrada):
        return

    conversa_nova = (
        contato.ultima_atividade_em is None
        or momento - contato.ultima_atividade_em >= INTERVALO_CONVERSA_NOVA
    )
    contato.ultima_atividade_em = momento
    if not entrada.eco:
        contato.ultima_mensagem_cliente_em = momento
    contato.save(
        update_fields=[
            "ultima_atividade_em",
            "ultima_mensagem_cliente_em",
            "atualizado_em",
        ]
    )
    if entrada.eco:
        return

    if _tratar_codigo_de_vinculo(unidade, contato, entrada):
        return
    if conversa_nova:
        _saudar(unidade, contato, entrada)
        return
    if not calcular_aberto_agora(unidade, momento):
        _avisar_casa_fechada(unidade, contato, momento)


def _registrar_uma_vez(
    unidade: Unidade, contato: Contato, entrada: MensagemEntrada
) -> bool:
    # A Meta reentrega o mesmo evento; só a primeira entrega conta.
    try:
        with transaction.atomic():
            MensagemRecebida.objetos.por_unidade(unidade).create(
                unidade=unidade,
                contato=contato,
                identificador=entrada.identificador,
                texto=entrada.texto,
                eco=entrada.eco,
                recebida_em=entrada.recebida_em,
            )
    except IntegrityError:
        return False
    return True


def _tratar_codigo_de_vinculo(
    unidade: Unidade, contato: Contato, entrada: MensagemEntrada
) -> bool:
    return False


def _horario_local(unidade: Unidade, momento: datetime) -> datetime:
    return momento.astimezone(ZoneInfo(unidade.fuso_horario))


def _saudar(unidade: Unidade, contato: Contato, entrada: MensagemEntrada) -> None:
    from clientes.servicos import emitir_link_bot

    momento = entrada.recebida_em
    local = _horario_local(unidade, momento)
    saudacao = textos.saudacao_do_horario(local)
    link = settings.ORIGEM_SITE_PUBLICO + emitir_link_bot(contato=contato)
    if calcular_aberto_agora(unidade, momento):
        tipo = TipoMensagem.SAUDACAO
        texto = textos.texto_saudacao_aberta(saudacao, link)
    else:
        tipo = TipoMensagem.SAUDACAO_FECHADA
        abertura = calcular_proxima_abertura(unidade, momento)
        texto = textos.texto_saudacao_fechada(
            saudacao,
            local,
            _horario_local(unidade, abertura) if abertura else None,
            link,
        )
    enviar_mensagem(
        contato=contato,
        tipo=tipo,
        texto=texto,
        chave=f"saudacao:{entrada.identificador}",
        momento=momento,
    )


def _avisar_casa_fechada(unidade: Unidade, contato: Contato, momento: datetime) -> None:
    # Uma vez por período fechado: só volta a avisar depois de a casa ter aberto.
    if contato.aviso_fechado_em is not None:
        abertura_seguinte = calcular_proxima_abertura(unidade, contato.aviso_fechado_em)
        if abertura_seguinte is None or abertura_seguinte > momento:
            return
    abertura = calcular_proxima_abertura(unidade, momento)
    enviar_mensagem(
        contato=contato,
        tipo=TipoMensagem.AVISO_FECHADO,
        texto=textos.texto_aviso_fechado(
            _horario_local(unidade, momento),
            _horario_local(unidade, abertura) if abertura else None,
        ),
        chave=f"aviso_fechado:{contato.pk}:{momento.isoformat()}",
        momento=momento,
    )
    contato.aviso_fechado_em = momento
    contato.save(update_fields=["aviso_fechado_em", "atualizado_em"])
