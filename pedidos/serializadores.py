from functools import cached_property

from django.utils import timezone
from rest_framework import serializers

from pagamentos.models import DevolucaoPix
from unidades.models import Unidade

from .models import (
    AdicionalItemPedido,
    AjusteItemPedido,
    EstadoPedido,
    EventoPedido,
    ItemPedido,
    Pedido,
)
from .servicos import (
    JANELA_DESFAZER,
    PAPEIS_QUE_CANCELAM,
    PermissaoOperacionalNegada,
    _validar_permissao_operacional,
    obter_transicao_desfazivel,
)

ESTADOS_ACEITOS_NO_FILTRO_DA_FILA = (
    EstadoPedido.CRIADO,
    EstadoPedido.CONFIRMADO,
    EstadoPedido.EM_PREPARO,
    EstadoPedido.PRONTO,
    EstadoPedido.SAIU_PARA_ENTREGA,
)


class UnidadeAdministrativaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unidade
        fields = ("id", "nome", "slug")


class ClientePedidoSerializer(serializers.Serializer):
    nome = serializers.CharField(source="cliente_nome", read_only=True)
    telefone = serializers.CharField(source="cliente_telefone", read_only=True)


class ValoresPedidoSerializer(serializers.Serializer):
    subtotal = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    desconto = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    taxa_entrega = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    total = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )


class AdicionalItemPedidoSerializer(serializers.ModelSerializer):
    nome = serializers.CharField(source="nome_snapshot", read_only=True)
    acrescimo_preco = serializers.DecimalField(
        source="acrescimo_preco_snapshot",
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = AdicionalItemPedido
        fields = ("id", "nome", "acrescimo_preco")


class ItemPedidoAdministrativoSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        dados = super().to_representation(instance)
        ajustes = getattr(instance, "ajustes_da_unidade", None)
        if ajustes is None:
            ajuste = (
                AjusteItemPedido.objetos.por_unidade(instance.pedido.unidade_id)
                .filter(item=instance)
                .order_by("id")
                .last()
            )
        else:
            ajuste = next(iter(ajustes), None)
        if ajuste:
            dados.update(ajuste.substituto_snapshot)
            devolucoes = getattr(instance.pedido, "devolucoes_da_fila", None)
            if devolucoes is None:
                devolucao = (
                    DevolucaoPix.objetos.por_unidade(ajuste.unidade_id)
                    .select_related("pagamento")
                    .filter(ajuste=ajuste)
                    .first()
                )
            else:
                devolucao = next(
                    (item for item in devolucoes if item.ajuste_id == ajuste.pk), None
                )
            dados["ajuste"] = {
                "tipo": ajuste.tipo,
                "nome_original": instance.nome_snapshot,
                "motivo": ajuste.motivo,
                "devolucao_estado": devolucao.estado if devolucao else None,
                "valor_devolucao": str(devolucao.valor) if devolucao else "0.00",
                "dados_simulados": devolucao.pagamento.dados_simulados
                if devolucao
                else False,
            }
        return dados

    nome = serializers.CharField(source="nome_snapshot", read_only=True)
    preco_unitario = serializers.DecimalField(
        source="preco_unitario_snapshot",
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    adicionais = AdicionalItemPedidoSerializer(many=True, read_only=True)

    class Meta:
        model = ItemPedido
        fields = (
            "id",
            "nome",
            "preco_unitario",
            "quantidade",
            "observacao",
            "adicionais",
        )


class PedidoAdministrativoSerializer(serializers.ModelSerializer):
    revisao_comanda = serializers.SerializerMethodField()
    impressao_pendente = serializers.SerializerMethodField()
    devolucoes = serializers.SerializerMethodField()
    transicao_desfazivel = serializers.SerializerMethodField()

    def get_transicao_desfazivel(self, pedido):
        evento = obter_transicao_desfazivel(pedido)
        if evento is None:
            return None
        from mensagens.servicos import contato_recebe_avisos

        return {
            "evento_id": evento.id,
            "expira_em": serializers.DateTimeField().to_representation(
                evento.criado_em + JANELA_DESFAZER
            ),
            # Sem WhatsApp ligado ou fora da janela, o desfazer só corrige o toque:
            # a tela não pode prometer um aviso que não vai sair.
            "avisa_cliente": contato_recebe_avisos(pedido),
        }

    entrega_ifood = serializers.SerializerMethodField()

    @cached_property
    def _unidade_gerenciada_id(self):
        requisicao = self.context.get("request")
        unidade = getattr(requisicao, "unidade_administrativa", None)
        if unidade is None:
            return None
        try:
            _validar_permissao_operacional(
                requisicao.user, unidade, PAPEIS_QUE_CANCELAM
            )
        except PermissaoOperacionalNegada:
            return None
        return unidade.pk

    def get_entrega_ifood(self, pedido):
        entrega = getattr(pedido, "entrega_ifood", None)
        if entrega is None:
            return None
        mudanca = None
        if (
            entrega.mudanca_id
            and entrega.mudanca_vence_em
            and entrega.mudanca_vence_em > timezone.now()
            and self._unidade_gerenciada_id == pedido.unidade_id
        ):
            mudanca = {
                "evento": str(entrega.mudanca_id),
                "vence_em": entrega.mudanca_vence_em.isoformat(),
                "endereco": entrega.destino_proposto,
            }
        return {
            "estado": entrega.estado,
            "ocorrencia": entrega.ocorrencia,
            "coleta": entrega.coleta,
            "mudanca": mudanca,
            "operacao_pendente": entrega.operacao_pendente,
        }

    def get_revisao_comanda(self, pedido):
        return getattr(getattr(pedido, "comanda_automatica", None), "revisao", 1)

    def get_impressao_pendente(self, pedido):
        comanda = getattr(pedido, "comanda_automatica", None)
        return bool(comanda and comanda.disparada_em is None)

    def get_devolucoes(self, pedido):
        devolucoes = getattr(pedido, "devolucoes_da_fila", None)
        if devolucoes is None:
            devolucoes = (
                DevolucaoPix.objetos.por_unidade(pedido.unidade_id)
                .select_related("pagamento")
                .filter(pedido=pedido)
                .order_by("id")
            )
        return [
            {
                "id": devolucao.id,
                "valor": str(devolucao.valor),
                "estado": devolucao.estado,
                "dados_simulados": devolucao.pagamento.dados_simulados,
            }
            for devolucao in devolucoes
        ]

    cliente = ClientePedidoSerializer(source="*", read_only=True)
    valores = ValoresPedidoSerializer(source="*", read_only=True)
    itens = ItemPedidoAdministrativoSerializer(many=True, read_only=True)

    class Meta:
        model = Pedido
        fields = (
            "id",
            "numero",
            "estado",
            "aceito_em",
            "revisao_comanda",
            "impressao_pendente",
            "entrega_ifood",
            "devolucoes",
            "transicao_desfazivel",
            "tipo_entrega",
            "cliente",
            "endereco",
            "observacoes",
            "valores",
            "tempo_estimado_min",
            "itens",
            "criado_em",
            "atualizado_em",
        )


class FiltroFilaPedidosSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(
        choices=tuple(
            (estado, estado.label) for estado in ESTADOS_ACEITOS_NO_FILTRO_DA_FILA
        ),
        required=False,
    )


class FiltroHistoricoPedidosSerializer(serializers.Serializer):
    inicio = serializers.DateField()
    fim = serializers.DateField()
    estado = serializers.ChoiceField(choices=EstadoPedido.choices, required=False)
    numero = serializers.CharField(
        max_length=32, required=False, allow_blank=True, default=""
    )
    pagina = serializers.IntegerField(min_value=1, max_value=100000, default=1)


class ResumoPedidoHistoricoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Pedido
        fields = (
            "id",
            "numero",
            "estado",
            "tipo_entrega",
            "cliente_nome",
            "total",
            "criado_em",
        )


class EventoPedidoHistoricoSerializer(serializers.ModelSerializer):
    motivo = serializers.CharField(source="detalhes.motivo", default="", read_only=True)

    class Meta:
        model = EventoPedido
        fields = ("id", "tipo", "de_estado", "para_estado", "motivo", "criado_em")


class PedidoHistoricoSerializer(PedidoAdministrativoSerializer):
    eventos = EventoPedidoHistoricoSerializer(many=True, read_only=True)

    class Meta(PedidoAdministrativoSerializer.Meta):
        fields = (*PedidoAdministrativoSerializer.Meta.fields, "eventos")


class AlteracaoEstadoPedidoSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=EstadoPedido.choices)
    motivo = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )


class DesfazerTransicaoSerializer(serializers.Serializer):
    evento_id = serializers.IntegerField(min_value=1)


class AjusteItemPedidoSerializer(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=("troca", "devolucao"))
    chave = serializers.UUIDField()
    motivo = serializers.CharField(max_length=2000)
    contato_confirmado = serializers.BooleanField()
    produto_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    adicionais_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), default=list, max_length=100
    )
