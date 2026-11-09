from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from unidades.escopo import ModeloComEscopoDeUnidade


class EstadoPagamento(models.TextChoices):
    PENDENTE = "pendente", "Pendente"
    APROVADO = "aprovado", "Aprovado"
    EXPIRADO = "expirado", "Expirado"
    RECUSADO = "recusado", "Recusado"
    ESTORNADO = "estornado", "Estornado"


class MetodoPagamento(models.TextChoices):
    PIX = "pix", "Pix"
    CARTAO_CREDITO = "cartao_credito", "Cartão de crédito"


class Pagamento(ModeloComEscopoDeUnidade):
    """Tentativa de pagamento de um pedido.

    Herda o escopo de unidade, que o ERD não pedia, porque o financeiro por casa
    precisa filtrar pagamento pelo manager e não atravessando `pedido__unidade` —
    sem isso o caminho com escopo deixaria de ser o único (ADR-001).
    """

    pedido = models.ForeignKey(
        "pedidos.Pedido",
        on_delete=models.PROTECT,
        related_name="pagamentos",
    )
    estado = models.CharField(
        max_length=16,
        choices=EstadoPagamento.choices,
        default=EstadoPagamento.PENDENTE,
    )
    metodo = models.CharField(
        max_length=16,
        choices=MetodoPagamento.choices,
        default=MetodoPagamento.PIX,
    )
    ambiente_pagbank = models.CharField(
        max_length=8,
        blank=True,
        default="",
        editable=False,
    )
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    valor_devolvido = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    identificador_gateway = models.CharField(max_length=120, unique=True)
    codigo_copia_e_cola = models.TextField(blank=True, default="")
    expira_em = models.DateTimeField()
    cobranca_cartao_iniciada = models.BooleanField(default=False, editable=False)
    # A data que o faturamento usa. `atualizado_em` é mutável e passaria a mentir no
    # primeiro estorno.
    aprovado_em = models.DateTimeField(null=True, blank=True)
    estornado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(valor__gte=Decimal("0.00")),
                name="pagamento_valor_nao_negativo",
            ),
            models.CheckConstraint(
                condition=Q(valor_devolvido__gte=0)
                & Q(valor_devolvido__lte=F("valor")),
                name="pagamento_devolucao_limitada",
            ),
        ]
        indexes = [
            models.Index(
                fields=["unidade", "pedido", "estado"],
                name="pagamento_conciliacao_idx",
            ),
            models.Index(
                fields=["unidade", "estado", "aprovado_em"],
                name="pagamento_faturamento_idx",
            ),
        ]
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"

    def __str__(self) -> str:
        return f"{self.pedido.numero}: {self.get_estado_display()}"

    @property
    def dados_simulados(self):
        return self.ambiente_pagbank != "producao"

    def clean(self) -> None:
        super().clean()
        se_outra_unidade = (
            self.unidade_id
            and self.pedido_id
            and self.pedido.unidade_id != self.unidade_id
        )
        if se_outra_unidade:
            raise ValidationError({"pedido": "O pedido pertence a outra unidade."})


class DevolucaoPix(ModeloComEscopoDeUnidade):
    pedido = models.ForeignKey(
        "pedidos.Pedido", on_delete=models.PROTECT, related_name="devolucoes_pix"
    )
    pagamento = models.ForeignKey(
        Pagamento, on_delete=models.PROTECT, related_name="devolucoes_pix"
    )
    ajuste = models.OneToOneField(
        "pedidos.AjusteItemPedido",
        on_delete=models.PROTECT,
        related_name="devolucao_pix",
    )
    chave = models.UUIDField(default=uuid4, unique=True, editable=False)
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    estado = models.CharField(
        max_length=16,
        default="pendente",
        choices=[("pendente", "Pendente"), ("concluida", "Concluída")],
    )
    referencia_gateway = models.CharField(max_length=160, blank=True)
    concluida_em = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(valor__gt=0), name="devolucao_pix_valor_positivo"
            )
        ]


class CobrancaFalsa(models.Model):
    """Estado das cobranças do gateway falso.

    Existe porque o falso precisa responder `consultar()` a partir de outro processo
    — a view do webhook e o worker do Celery não compartilham memória. Some junto com
    `GatewayPixFalso` no dia em que houver provedor real.
    """

    identificador_gateway = models.CharField(max_length=120, unique=True)
    estado = models.CharField(max_length=16, default="pendente")
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    referencia = models.CharField(max_length=64)
    expira_em = models.DateTimeField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cobrança falsa"
        verbose_name_plural = "cobranças falsas"

    def __str__(self) -> str:
        return f"{self.identificador_gateway}: {self.estado}"
