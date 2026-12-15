from uuid import uuid4

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.response import Response

from config.excecoes import TransicaoPedidoInvalidaApi

from . import servicos_ifood
from .ifood_sob_demanda import (
    EntregaIfoodIndisponivel,
    SolicitacaoIfoodSemConfirmacao,
)
from .models import EntregaIfood, EventoPedido
from .servicos import (
    PAPEIS_QUE_CANCELAM,
    PermissaoOperacionalNegada,
    _validar_permissao_operacional,
)
from .visoes import BaseAdministrativaPedidoView


class AcaoEntregaSerializer(serializers.Serializer):
    acao = serializers.ChoiceField(
        choices=("aceitar_endereco", "recusar_endereco", "cancelar", "validar_coleta")
    )
    evento = serializers.UUIDField(required=False)
    motivo = serializers.IntegerField(required=False, min_value=0)
    codigo = serializers.RegexField(r"^[0-9]{4,8}$", required=False, write_only=True)

    def validate(self, dados):
        campo = {"cancelar": "motivo", "validar_coleta": "codigo"}.get(
            dados["acao"], "evento"
        )
        if campo not in dados:
            raise serializers.ValidationError({campo: "Campo obrigatório."})
        return dados


def _obter_entrega(request, pedido_id, *, gerencia=True):
    unidade = request.unidade_administrativa
    if unidade.slug != servicos_ifood._unidade_ifood():
        raise NotFound
    if gerencia:
        try:
            _validar_permissao_operacional(request.user, unidade, PAPEIS_QUE_CANCELAM)
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
    try:
        return EntregaIfood.objects.get(
            pedido__unidade=unidade, pedido_id=pedido_id, identificador__isnull=False
        )
    except EntregaIfood.DoesNotExist as erro:
        raise NotFound from erro


def _validar_acao(entrega, dados):
    if entrega.operacao_pendente or entrega.estado not in ("solicitada", "em_transito"):
        raise TransicaoPedidoInvalidaApi
    if dados["acao"] == "validar_coleta":
        if entrega.estado != "solicitada" or entrega.coleta != "pendente":
            raise TransicaoPedidoInvalidaApi
    elif dados["acao"] != "cancelar":
        if (
            entrega.mudanca_id != dados["evento"]
            or not entrega.mudanca_vence_em
            or entrega.mudanca_vence_em <= timezone.now()
        ):
            raise TransicaoPedidoInvalidaApi
        if dados["acao"] == "aceitar_endereco" and not all(
            entrega.destino_proposto.get(campo)
            for campo in ("logradouro", "numero", "cidade")
        ):
            raise ValidationError({"evento": "Endereço incompleto."})


@transaction.atomic
def _reservar(entrega, dados, ator):
    atual = EntregaIfood.objects.select_for_update().get(pk=entrega.pk)
    _validar_acao(atual, dados)
    atual.operacao_id = uuid4()
    atual.operacao_pendente = dados["acao"]
    atual.ocorrencia = ""
    atual.save(
        update_fields=[
            "operacao_id",
            "operacao_pendente",
            "ocorrencia",
            "atualizado_em",
        ]
    )
    EventoPedido.objects.create(
        pedido_id=atual.pedido_id,
        ator=ator,
        tipo="operacao_ifood",
        detalhes={
            "acao": dados["acao"],
            "operacao": str(atual.operacao_id),
            "motivo": dados.get("motivo"),
        },
    )
    return atual.operacao_id


def _validar_coleta(cliente, pedido, codigo, pendente):
    valido = cliente.validar_coleta(pedido, codigo)
    atualizada = pendente.update(
        operacao_id=None,
        operacao_pendente="",
        coleta="conferida" if valido else "pendente",
    )
    if not atualizada:
        raise TransicaoPedidoInvalidaApi
    if not valido:
        raise ValidationError({"codigo": "O código não confere com o pedido."})
    return Response({"mensagem": "Código conferido. Aguarde a saída pelo iFood."})


def _executar(entrega, dados, cliente, ator):
    acao = dados["acao"]
    _validar_acao(entrega, dados)
    pedido = entrega.identificador
    if acao == "cancelar":
        motivos = cliente.motivos_cancelamento(pedido)
        motivo = next(
            (opcao for opcao in motivos if opcao["codigo"] == dados["motivo"]), None
        )
        if not motivo:
            raise ValidationError(
                {"motivo": "Selecione um motivo disponível no iFood."}
            )
    if acao == "validar_coleta":
        chave = f"ifood:coleta:{entrega.id}"
        cache.add(chave, 0, timeout=300)
        if cache.incr(chave) > 5:
            raise Throttled(wait=300)
    operacao = _reservar(entrega, dados, ator)
    pendente = EntregaIfood.objects.filter(pk=entrega.pk, operacao_id=operacao)
    try:
        if acao == "validar_coleta":
            return _validar_coleta(cliente, pedido, dados["codigo"], pendente)
        if acao == "cancelar":
            cliente.cancelar(pedido, motivo, operacao)
        else:
            cliente.responder_endereco(pedido, acao == "aceitar_endereco", operacao)
    except EntregaIfoodIndisponivel:
        pendente.update(operacao_id=None, operacao_pendente="")
        raise
    except SolicitacaoIfoodSemConfirmacao:
        mensagem = "Sem confirmação. Confira no iFood antes de prosseguir."
        pendente.update(ocorrencia=mensagem)
        return Response({"mensagem": mensagem}, status=202)
    return Response(
        {"mensagem": "Solicitação enviada. Aguardando confirmação do iFood."},
        status=202,
    )


def _indisponivel():
    return Response(
        {
            "erro": {
                "codigo": "IFOOD_INDISPONIVEL",
                "mensagem": "O iFood não confirmou a operação. Confira a corrida.",
            }
        },
        status=503,
    )


@method_decorator(never_cache, name="dispatch")
class EntregaIfoodView(BaseAdministrativaPedidoView):
    def get(self, request, pedido_id, **kwargs):
        entrega = _obter_entrega(request, pedido_id)
        _validar_acao(entrega, {"acao": "cancelar"})
        try:
            motivos = servicos_ifood._cliente_ifood().motivos_cancelamento(
                entrega.identificador
            )
        except EntregaIfoodIndisponivel:
            return _indisponivel()
        return Response({"motivos": motivos})

    def post(self, request, pedido_id, **kwargs):
        entrada = AcaoEntregaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        entrega = _obter_entrega(
            request, pedido_id, gerencia=dados["acao"] != "validar_coleta"
        )
        try:
            return _executar(
                entrega, dados, servicos_ifood._cliente_ifood(), request.user
            )
        except EntregaIfoodIndisponivel:
            return _indisponivel()
