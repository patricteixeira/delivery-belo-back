import hashlib
import re
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from pagamentos.models import EstadoPagamento, Pagamento
from pedidos.models import EstadoPedido, Pedido, TipoEntrega
from unidades.models import Unidade
from unidades.servicos import (
    RecursoPublicoNaoEncontrado,
    calcular_aberto_agora,
    calcular_proxima_abertura,
)

from . import textos
from .agendamento import agendar_mensagens_pagamento
from .canal import MensagemEntrada, obter_canal
from .models import (
    CodigoVinculo,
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
# Código do botão "Receber no WhatsApp": curto para caber na mensagem pronta, sem
# letras que se confundem (I, O, 0, 1).
ALFABETO_CODIGO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # pragma: allowlist secret
TAMANHO_CODIGO = 8
DURACAO_CODIGO_VINCULO = timedelta(hours=24)
PADRAO_CODIGO = re.compile(r"c[óo]digo\s+([A-Za-z0-9]{8})\b", re.IGNORECASE)


class PedidoJaVinculado(Exception):
    pass


class VinculoForaDoAparelho(PermissionError):
    pass


def contato_recebe_avisos(pedido: Pedido, momento: datetime | None = None) -> bool:
    """Diz se um aviso deste pedido sairia agora: há número e a janela está aberta."""
    contato = pedido.contato_whatsapp
    if contato is None or contato.ultima_mensagem_cliente_em is None:
        return False
    return (momento or timezone.now()) - contato.ultima_mensagem_cliente_em < (
        JANELA_ATENDIMENTO
    )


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
    texto_registrado: str | None = None,
) -> MensagemEnviada:
    """Envia uma vez por chave; fora da janela registra e não envia.

    `texto_registrado` é o que fica no banco quando o texto enviado carrega um
    segredo (o código do link pessoal, que o banco só guarda como hash).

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
        "texto": texto if texto_registrado is None else texto_registrado,
        "chave": chave,
    }
    janela_aberta = (
        contato.ultima_mensagem_cliente_em is not None
        and timezone.now() - contato.ultima_mensagem_cliente_em < JANELA_ATENDIMENTO
    )
    if not janela_aberta:
        return mensagens.create(**registro, estado=EstadoEnvio.FORA_DA_JANELA)

    destinatario = contato.identificador_destinatario or contato.numero_e164
    identificador = obter_canal().enviar_texto(destinatario, texto)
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
    if entrada.identificador_destinatario:
        contato.identificador_destinatario = entrada.identificador_destinatario
    if not entrada.eco:
        contato.ultima_mensagem_cliente_em = momento
    contato.save(
        update_fields=[
            "ultima_atividade_em",
            "identificador_destinatario",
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


def _resumo_codigo(codigo: str) -> str:
    return hashlib.sha256(codigo.upper().encode()).hexdigest()


def _tratar_codigo_de_vinculo(
    unidade: Unidade, contato: Contato, entrada: MensagemEntrada
) -> bool:
    """Liga o pedido ao número que mandou o código do botão "Receber no WhatsApp".

    Quem manda o código acompanha um pedido: responde com uma mensagem só, sem
    saudação nem aviso de casa fechada.
    """
    achado = PADRAO_CODIGO.search(entrada.texto)
    if achado is None:
        return False
    momento = entrada.recebida_em
    vinculo = (
        CodigoVinculo.objetos.por_unidade(unidade)
        .select_for_update(of=("self",))
        .select_related("pedido")
        .filter(
            resumo_codigo=_resumo_codigo(achado.group(1)),
            usado_em__isnull=True,
            expira_em__gt=momento,
        )
        .first()
    )
    if vinculo is None or vinculo.pedido.contato_whatsapp_id is not None:
        enviar_mensagem(
            contato=contato,
            tipo=TipoMensagem.CODIGO_INVALIDO,
            texto=textos.texto_codigo_invalido(),
            chave=f"codigo_invalido:{entrada.identificador}",
            momento=momento,
        )
        return True
    vinculo.usado_em = momento
    vinculo.save(update_fields=["usado_em", "atualizado_em"])
    pedido = vinculo.pedido
    pedido.contato_whatsapp = contato
    pedido.save(update_fields=["contato_whatsapp", "atualizado_em"])
    if _pagamento_aprovado(pedido) is not None:
        # Fora desta transação: uma falha no canal não desfaz o vínculo, e a nova
        # tentativa da tarefa não repete o que já saiu.
        transaction.on_commit(
            partial(agendar_mensagens_pagamento, pedido.id), robust=True
        )
    else:
        enviar_mensagem(
            contato=contato,
            tipo=TipoMensagem.VINCULO_PENDENTE,
            texto=textos.texto_vinculo_pendente(pedido.numero),
            chave=f"vinculo:{entrada.identificador}",
            pedido=pedido,
            momento=momento,
        )
    return True


def _horario_local(unidade: Unidade, momento: datetime) -> datetime:
    return momento.astimezone(ZoneInfo(unidade.fuso_horario))


def _saudar(unidade: Unidade, contato: Contato, entrada: MensagemEntrada) -> None:
    from clientes.servicos import emitir_link_bot

    momento = entrada.recebida_em
    local = _horario_local(unidade, momento)
    saudacao = textos.saudacao_do_horario(local)
    caminho = emitir_link_bot(contato=contato)
    link = settings.ORIGEM_SITE_PUBLICO + caminho
    # O código do link só existe no texto enviado; o banco guarda o hash dele.
    link_mascarado = f"{settings.ORIGEM_SITE_PUBLICO}{caminho.split('#')[0]}#cliente=…"
    if calcular_aberto_agora(unidade, momento):
        tipo = TipoMensagem.SAUDACAO

        def escrever(endereco: str) -> str:
            return textos.texto_saudacao_aberta(saudacao, endereco)
    else:
        tipo = TipoMensagem.SAUDACAO_FECHADA
        abertura = calcular_proxima_abertura(unidade, momento)
        abertura_local = _horario_local(unidade, abertura) if abertura else None

        def escrever(endereco: str) -> str:
            return textos.texto_saudacao_fechada(
                saudacao, local, abertura_local, endereco
            )

    enviar_mensagem(
        contato=contato,
        tipo=tipo,
        texto=escrever(link),
        texto_registrado=escrever(link_mascarado),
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


def _pedido_com_contato(pedido_id: int) -> Pedido | None:
    # A tarefa só recebe o id; a unidade sai do próprio pedido, e daí em diante
    # tudo é consultado no escopo dela.
    pedido = (
        Pedido.objetos.sem_escopo()
        .select_related("unidade", "contato_whatsapp")
        .filter(pk=pedido_id)
        .first()
    )
    if pedido is None or pedido.contato_whatsapp is None:
        return None
    return pedido


def _pagamento_aprovado(pedido: Pedido) -> Pagamento | None:
    return (
        Pagamento.objetos.por_unidade(pedido.unidade)
        .filter(pedido=pedido, estado=EstadoPagamento.APROVADO)
        .order_by("-aprovado_em", "-id")
        .first()
    )


def calcular_previsao(pedido: Pedido) -> datetime:
    """Hora da aprovação do pagamento + tempo estimado, para cima em 5 minutos."""
    pagamento = _pagamento_aprovado(pedido)
    base = pagamento.aprovado_em if pagamento else timezone.now()
    previsto = base + timedelta(minutes=pedido.tempo_estimado_min)
    bloco = previsto.replace(
        minute=previsto.minute - previsto.minute % 5, second=0, microsecond=0
    )
    return previsto if bloco == previsto else bloco + timedelta(minutes=5)


def _linhas_do_resumo(pedido: Pedido) -> list[textos.LinhaResumo]:
    linhas = []
    for item in pedido.itens.prefetch_related("adicionais").order_by("id"):
        adicionais = list(item.adicionais.order_by("id"))
        unitario = item.preco_unitario_snapshot + sum(
            (adicional.acrescimo_preco_snapshot for adicional in adicionais),
            start=Decimal("0"),
        )
        linhas.append(
            textos.LinhaResumo(
                item.quantidade,
                item.nome_snapshot,
                unitario * item.quantidade,
                tuple(adicional.nome_snapshot for adicional in adicionais),
            )
        )
    return linhas


def enviar_mensagens_pagamento(pedido_id: int) -> None:
    pedido = _pedido_com_contato(pedido_id)
    pagamento = _pagamento_aprovado(pedido) if pedido else None
    if pedido is None or pagamento is None:
        return
    unidade = pedido.unidade
    enviar_mensagem(
        contato=pedido.contato_whatsapp,
        tipo=TipoMensagem.PAGAMENTO_CONFIRMADO,
        texto=textos.texto_pagamento_confirmado(
            pagamento.valor,
            _horario_local(unidade, pagamento.aprovado_em),
            pagamento.identificador_gateway,
            settings.AMBIENTE_HOMOLOGACAO,
        ),
        chave=f"pagamento:{pedido.id}",
        pedido=pedido,
    )
    enviar_mensagem(
        contato=pedido.contato_whatsapp,
        tipo=TipoMensagem.RESUMO_PEDIDO,
        texto=textos.texto_resumo_pedido(
            pedido.numero,
            _linhas_do_resumo(pedido),
            pedido.tipo_entrega,
            pedido.taxa_entrega,
            _horario_local(unidade, calcular_previsao(pedido)),
            f"{settings.ORIGEM_SITE_PUBLICO}/bh/pedido/{pedido.codigo_publico}",
        ),
        chave=f"resumo:{pedido.id}",
        pedido=pedido,
    )


def enviar_aviso_estado(pedido_id: int, evento_id: int) -> None:
    """Avisa pronto (retirada) ou saída, se a transição ainda vale.

    Roda depois do prazo de desfazer: transição desfeita ou superada não avisa.
    """
    pedido = _pedido_com_contato(pedido_id)
    if pedido is None:
        return
    ultimo = pedido.eventos.filter(tipo="estado_alterado").order_by("-id").first()
    if ultimo is None or ultimo.id != evento_id or pedido.estado != ultimo.para_estado:
        return
    unidade = pedido.unidade
    if (
        pedido.estado == EstadoPedido.PRONTO
        and pedido.tipo_entrega == TipoEntrega.RETIRADA
    ):
        tipo = TipoMensagem.PRONTO_RETIRADA
        texto = textos.texto_pronto_retirada(pedido.numero, unidade.endereco)
    elif pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA:
        previsao = calcular_previsao(pedido)
        tipo = TipoMensagem.SAIU_PARA_ENTREGA
        texto = textos.texto_saiu_para_entrega(
            pedido.numero,
            _horario_local(unidade, previsao) if previsao > timezone.now() else None,
        )
    else:
        return
    enviar_mensagem(
        contato=pedido.contato_whatsapp,
        tipo=tipo,
        texto=texto,
        chave=f"estado:{evento_id}",
        pedido=pedido,
    )


@transaction.atomic
def gerar_codigo_vinculo(
    *, slug_unidade: str, codigo_publico: str, pedidos_do_aparelho: list[str]
) -> dict:
    """Código de uso único para o cliente que veio direto pelo site.

    Nada é enviado ao telefone digitado: o cliente manda o código do próprio
    WhatsApp, e é essa mensagem que prova o número e abre a janela de 24 h. Só o
    aparelho da compra pede o código, e cada código novo revoga o anterior.
    """
    if slug_unidade != "bh":
        raise RecursoPublicoNaoEncontrado("Pedido não encontrado.")
    if codigo_publico not in pedidos_do_aparelho:
        raise VinculoForaDoAparelho(
            "Peça o código no aparelho em que o pedido foi feito."
        )
    # Exceção explícita ao escopo, como no acompanhamento: o código público
    # resolve a unidade no servidor.
    pedido = (
        Pedido.objetos.sem_escopo()
        .select_for_update(of=("self",))
        .select_related("unidade")
        .filter(unidade__slug=slug_unidade, codigo_publico=codigo_publico)
        .first()
    )
    if pedido is None:
        raise RecursoPublicoNaoEncontrado("Pedido não encontrado.")
    if pedido.contato_whatsapp_id is not None or pedido.estado in (
        EstadoPedido.CONCLUIDO,
        EstadoPedido.CANCELADO,
    ):
        raise PedidoJaVinculado("Este pedido já não recebe um novo vínculo.")
    codigo = "".join(secrets.choice(ALFABETO_CODIGO) for _ in range(TAMANHO_CODIGO))
    codigos = CodigoVinculo.objetos.por_unidade(pedido.unidade)
    codigos.filter(pedido=pedido, usado_em__isnull=True).delete()
    codigos.create(
        unidade=pedido.unidade,
        pedido=pedido,
        resumo_codigo=_resumo_codigo(codigo),
        expira_em=timezone.now() + DURACAO_CODIGO_VINCULO,
    )
    if settings.CANAL_WHATSAPP == "falso":
        # Sem número vinculado à Meta, o botão abre o simulador da homologação.
        return {
            "url": f"/administracao/{slug_unidade}/simulador-whatsapp"
            f"#codigo={codigo}&pedido={quote(pedido.numero)}"
        }
    numero = re.sub(r"\D", "", pedido.unidade.numero_whatsapp)
    texto = f"Quero acompanhar o pedido {pedido.numero} · código {codigo}"
    return {"url": f"https://wa.me/{numero}?text={quote(texto)}"}


def simular_mensagem_cliente(*, unidade: Unidade, numero: str, texto: str) -> None:
    """Mensagem de um cliente fictício, pelo mesmo caminho do webhook."""
    registrar_mensagem_recebida(
        unidade=unidade,
        entrada=MensagemEntrada(
            identificador=f"simulado-{secrets.token_hex(16)}",
            numero_cliente=normalizar_numero_whatsapp(numero),
            texto=texto,
            recebida_em=timezone.now(),
        ),
    )


def consultar_conversa_simulada(*, unidade: Unidade, numero: str) -> list[dict]:
    from .canal import obter_texto_enviado_falso

    contato = (
        Contato.objetos.por_unidade(unidade)
        .filter(numero_e164=normalizar_numero_whatsapp(numero))
        .first()
    )
    if contato is None:
        return []
    mensagens = [
        (recebida.recebida_em, 0, recebida.id, "cliente", recebida.texto, None)
        for recebida in MensagemRecebida.objetos.por_unidade(unidade).filter(
            contato=contato
        )
    ] + [
        (
            enviada.criado_em,
            1,
            enviada.id,
            "bot",
            obter_texto_enviado_falso(enviada.identificador_externo) or enviada.texto,
            enviada.estado,
        )
        for enviada in MensagemEnviada.objetos.por_unidade(unidade).filter(
            contato=contato
        )
    ]
    return [
        {
            "direcao": direcao,
            "texto": texto,
            "momento": momento.isoformat(),
            "estado": estado,
        }
        for momento, _ordem, _id, direcao, texto, estado in sorted(mensagens)
    ]
