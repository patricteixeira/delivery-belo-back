import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from unidades.escopo import ModeloComEscopoDeUnidade


def gerar_codigo_publico() -> str:
    """Gera um identificador opaco que não revela a sequência interna do pedido."""
    return secrets.token_urlsafe(18)


class EstadoPedido(models.TextChoices):
    CRIADO = "criado", "Criado"
    CONFIRMADO = "confirmado", "Confirmado"
    EM_PREPARO = "em_preparo", "Em preparo"
    PRONTO = "pronto", "Pronto"
    SAIU_PARA_ENTREGA = "saiu_para_entrega", "Saiu para entrega"
    CONCLUIDO = "concluido", "Concluído"
    CANCELADO = "cancelado", "Cancelado"


class EstacaoImpressao(ModeloComEscopoDeUnidade):
    identificador = models.UUIDField()
    vence_em = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade"], name="estacao_impressao_por_unidade"
            )
        ]


class ComandaImpressao(ModeloComEscopoDeUnidade):
    revisao = models.PositiveIntegerField(default=1)
    pedido = models.OneToOneField(
        "Pedido", on_delete=models.PROTECT, related_name="comanda_automatica"
    )
    reserva = models.UUIDField(null=True)
    estacao = models.UUIDField(null=True)
    reservada_ate = models.DateTimeField(null=True)
    enviada_em = models.DateTimeField(null=True)
    disparada_em = models.DateTimeField(null=True)


class TipoEntrega(models.TextChoices):
    RETIRADA = "retirada", "Retirada"
    ENTREGA = "entrega", "Entrega"


class Pedido(ModeloComEscopoDeUnidade):
    numero = models.CharField(max_length=32)
    data_operacional = models.DateField()
    codigo_publico = models.CharField(
        max_length=64,
        unique=True,
        default=gerar_codigo_publico,
        editable=False,
    )
    estado = models.CharField(
        max_length=20,
        choices=EstadoPedido.choices,
        default=EstadoPedido.CRIADO,
    )
    chave_checkout = models.UUIDField(null=True, blank=True, editable=False)
    aceito_em = models.DateTimeField(null=True, blank=True, editable=False)
    assinatura_checkout = models.CharField(
        max_length=64, blank=True, default="", editable=False
    )
    tipo_entrega = models.CharField(max_length=16, choices=TipoEntrega.choices)
    cliente_nome = models.CharField(max_length=160)
    cliente_telefone = models.CharField(max_length=16)
    # Nulo somente para pedidos anteriores ao registro desta preferência.
    lembrar_cliente = models.BooleanField(null=True, default=None)
    endereco = models.JSONField(default=dict, blank=True)
    observacoes = models.TextField(blank=True, default="")
    subtotal = models.DecimalField(max_digits=8, decimal_places=2)
    desconto = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    taxa_entrega = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    total = models.DecimalField(max_digits=8, decimal_places=2)
    cupom_codigo_snapshot = models.CharField(max_length=80, blank=True, default="")
    desconto_primeira_compra = models.BooleanField(default=False, db_default=False)
    tempo_estimado_min = models.PositiveSmallIntegerField()
    # Número de WhatsApp verificado que recebe os avisos deste pedido, quando houver.
    contato_whatsapp = models.ForeignKey(
        "mensagens.Contato",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pedidos",
    )

    class Meta:
        ordering = ["-criado_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "chave_checkout"],
                name="pedido_chave_checkout_por_unidade",
            ),
            models.UniqueConstraint(
                fields=["unidade", "data_operacional", "numero"],
                name="pedido_numero_unico_por_unidade_e_dia",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=Decimal("0.00")),
                name="pedido_subtotal_nao_negativo",
            ),
            models.CheckConstraint(
                condition=Q(desconto__gte=Decimal("0.00")),
                name="pedido_desconto_nao_negativo",
            ),
            models.CheckConstraint(
                condition=Q(taxa_entrega__gte=Decimal("0.00")),
                name="pedido_taxa_entrega_nao_negativa",
            ),
            models.CheckConstraint(
                condition=Q(desconto__lte=F("subtotal")),
                name="pedido_desconto_limitado_ao_subtotal",
            ),
            models.CheckConstraint(
                condition=Q(total=F("subtotal") - F("desconto") + F("taxa_entrega")),
                name="pedido_total_coerente",
            ),
            models.CheckConstraint(
                condition=Q(estado__in=EstadoPedido.values),
                name="pedido_estado_valido",
            ),
            models.CheckConstraint(
                condition=Q(tipo_entrega__in=TipoEntrega.values),
                name="pedido_tipo_entrega_valido",
            ),
        ]
        indexes = [
            models.Index(
                fields=["unidade", "estado", "criado_em"],
                name="pedido_unidade_estado_idx",
            ),
            models.Index(
                fields=["unidade", "data_operacional", "numero"],
                name="pedido_unidade_numero_idx",
            ),
        ]
        verbose_name = "pedido"
        verbose_name_plural = "pedidos"

    def __str__(self) -> str:
        return self.numero


class ItemPedido(models.Model):
    pedido = models.ForeignKey(
        Pedido,
        on_delete=models.CASCADE,
        related_name="itens",
    )
    produto = models.ForeignKey(
        "cardapio.Produto",
        on_delete=models.SET_NULL,
        related_name="itens_de_pedido",
        null=True,
        blank=True,
    )
    nome_snapshot = models.CharField(max_length=140)
    categoria_nome_snapshot = models.CharField(max_length=100, blank=True, default="")
    preco_unitario_snapshot = models.DecimalField(max_digits=8, decimal_places=2)
    quantidade = models.PositiveSmallIntegerField()
    observacao = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(preco_unitario_snapshot__gte=Decimal("0.00")),
                name="item_pedido_preco_nao_negativo",
            ),
            models.CheckConstraint(
                condition=Q(quantidade__gte=1),
                name="item_pedido_quantidade_positiva",
            ),
        ]
        verbose_name = "item do pedido"
        verbose_name_plural = "itens do pedido"

    def __str__(self) -> str:
        return f"{self.quantidade} x {self.nome_snapshot}"


class AdicionalItemPedido(models.Model):
    item = models.ForeignKey(
        ItemPedido,
        on_delete=models.CASCADE,
        related_name="adicionais",
    )
    adicional = models.ForeignKey(
        "cardapio.Adicional",
        on_delete=models.SET_NULL,
        related_name="itens_de_pedido",
        null=True,
        blank=True,
    )
    nome_snapshot = models.CharField(max_length=100)
    acrescimo_preco_snapshot = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(acrescimo_preco_snapshot__gte=Decimal("0.00")),
                name="adicional_item_preco_nao_negativo",
            )
        ]
        verbose_name = "adicional do item"
        verbose_name_plural = "adicionais do item"

    def __str__(self) -> str:
        return self.nome_snapshot


class AjusteItemPedido(ModeloComEscopoDeUnidade):
    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, related_name="ajustes_itens"
    )
    item = models.ForeignKey(
        ItemPedido, on_delete=models.PROTECT, related_name="ajustes"
    )
    ator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    chave = models.UUIDField()
    tipo = models.CharField(
        max_length=16, choices=[("troca", "Troca"), ("devolucao", "Devolução")]
    )
    motivo = models.TextField()
    entrada = models.JSONField()
    substituto_snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "chave"], name="ajuste_chave_por_unidade"
            )
        ]


class EventoPedido(models.Model):
    pedido = models.ForeignKey(
        Pedido,
        on_delete=models.CASCADE,
        related_name="eventos",
    )
    tipo = models.CharField(max_length=80)
    de_estado = models.CharField(max_length=20, blank=True, default="")
    para_estado = models.CharField(max_length=20, blank=True, default="")
    ator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="eventos_de_pedido",
        null=True,
        blank=True,
    )
    detalhes = models.JSONField(default=dict, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["criado_em", "id"]
        verbose_name = "evento do pedido"
        verbose_name_plural = "eventos do pedido"

    def __str__(self) -> str:
        return f"{self.pedido.numero}: {self.tipo}"


class SequenciaPedido(models.Model):
    unidade = models.ForeignKey(
        "unidades.Unidade",
        on_delete=models.PROTECT,
        related_name="sequencias_de_pedido",
    )
    data = models.DateField()
    ultimo_numero = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "data"],
                name="sequencia_pedido_unica_por_unidade_e_dia",
            )
        ]
        verbose_name = "sequência de pedidos"
        verbose_name_plural = "sequências de pedidos"

    def __str__(self) -> str:
        return f"{self.unidade.slug.upper()} em {self.data}: {self.ultimo_numero}"


class ConsultasGeocodificacao(models.Model):
    """Contador compartilhado pelos workers, sem endereço ou coordenadas."""

    data = models.DateField(primary_key=True)
    quantidade = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.data}: {self.quantidade} consultas"


class EstadoEntregaIfood(models.TextChoices):
    PENDENTE = "pendente", "Aguardando solicitação"
    ENVIANDO = "enviando", "Enviando ao iFood"
    SOLICITADA = "solicitada", "Solicitada ao iFood"
    EM_TRANSITO = "em_transito", "Saiu para entrega"
    CONCLUIDA = "concluida", "Entregue pelo iFood"
    CANCELADA = "cancelada", "Corrida cancelada pelo iFood"
    FALHOU = "falhou", "Entrega indisponível"
    INCERTO = "incerto", "Aguardando conferência"


class EntregaIfood(models.Model):
    coleta = models.CharField(max_length=20, default="aguardando")
    mudanca_id = models.UUIDField(null=True)
    mudanca_vence_em = models.DateTimeField(null=True)
    destino_proposto = models.JSONField(default=dict, blank=True)
    operacao_pendente = models.CharField(max_length=24, blank=True)
    operacao_id = models.UUIDField(null=True)
    ultima_mudanca_em = models.DateTimeField(null=True)
    pedido = models.OneToOneField(
        Pedido, on_delete=models.PROTECT, related_name="entrega_ifood"
    )
    estado = models.CharField(
        max_length=16,
        choices=EstadoEntregaIfood.choices,
        db_index=True,
        default=EstadoEntregaIfood.PENDENTE,
    )
    identificador = models.UUIDField(null=True, unique=True)
    valor_cotado = models.DecimalField(max_digits=8, decimal_places=2, null=True)
    link_rastreio = models.URLField(max_length=500, blank=True)
    ocorrencia = models.CharField(max_length=200, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Entrega iFood do pedido {self.pedido_id}"


class EventoEntregaIfood(models.Model):
    identificador = models.UUIDField(primary_key=True)
    entrega = models.ForeignKey(EntregaIfood, on_delete=models.CASCADE)
    tipo = models.CharField(max_length=100)
    ocorrido_em = models.DateTimeField()
    processado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.tipo} · {self.identificador}"
