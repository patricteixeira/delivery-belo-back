from decimal import Decimal

from django.conf import settings
from django.db import models

from .escopo import ModeloComEscopoDeUnidade

PERCENTUAL_CUPOM_PRIMEIRA_COMPRA = 10


class ModoFrete(models.TextChoices):
    FIXO = "fixo", "Fixo"
    POR_FAIXA = "por_faixa", "Por faixa"
    POR_DISTANCIA = "por_distancia", "Por distância do trajeto"
    GRATIS = "gratis", "Grátis"


class PapelUsuarioUnidade(models.TextChoices):
    ADMIN_GERAL = "admin_geral", "Administrador geral"
    GERENTE_UNIDADE = "gerente_unidade", "Gerente da unidade"
    ATENDENTE = "atendente", "Atendente"
    MARKETING = "marketing", "Marketing"


class Unidade(models.Model):
    nome = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80, unique=True)
    ativo = models.BooleanField(default=True)
    fuso_horario = models.CharField(
        max_length=64,
        default="America/Sao_Paulo",
    )
    identificador_whatsapp = models.CharField(
        max_length=120,
        blank=True,
        default="",
    )
    # Número do bot de pedidos em E.164, usado no botão "Receber no WhatsApp".
    numero_whatsapp = models.CharField(max_length=20, blank=True, default="")
    aceita_retirada = models.BooleanField(default=True)
    aceita_entrega = models.BooleanField(default=True)
    cardapio_pausado = models.BooleanField(default=False, db_default=False)
    aceite_automatico = models.BooleanField(default=True)
    impressao_automatica = models.BooleanField(default=True)
    modo_frete = models.CharField(
        max_length=20,
        choices=ModoFrete.choices,
        default=ModoFrete.FIXO,
    )
    valor_frete = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    faixas_frete = models.JSONField(default=list, blank=True)
    faixas_distancia = models.JSONField(default=list, blank=True)
    frete_gratis_distancia = models.BooleanField(default=False)
    frete_gratis_condicionado = models.JSONField(default=None, null=True, blank=True)
    codigo_cupom_primeira_compra = models.CharField(
        max_length=40, blank=True, default=""
    )
    desconto_primeira_compra_automatico = models.BooleanField(
        default=False, db_default=False
    )
    # Um intervalo por dia da semana, no formato
    # {"dia_semana": 0..6, "abre": "HH:MM", "fecha": "HH:MM"}, com 0 na segunda.
    # Dia ausente significa fechado; lista vazia significa que a unidade não
    # aceita pedidos até alguém definir o expediente.
    horarios_funcionamento = models.JSONField(default=list, blank=True)
    horarios_especiais = models.JSONField(default=list, blank=True, db_default=[])
    # Mesma forma de Pedido.endereco, para não criar segunda convenção no domínio.
    endereco = models.JSONField(default=dict, blank=True)
    tempo_estimado_retirada_min = models.PositiveSmallIntegerField(default=20)
    tempo_estimado_entrega_min = models.PositiveSmallIntegerField(default=40)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nome"]
        verbose_name = "unidade"
        verbose_name_plural = "unidades"

    def __str__(self) -> str:
        return self.nome


class CupomPromocional(ModeloComEscopoDeUnidade):
    codigo = models.CharField(max_length=40)
    percentual = models.PositiveSmallIntegerField(null=True, blank=True)
    frete_gratis = models.BooleanField(default=False)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["codigo"]
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "codigo"], name="cupom_promocional_codigo_na_unidade"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(frete_gratis=True, percentual__isnull=True)
                    | models.Q(
                        frete_gratis=False,
                        percentual__isnull=False,
                        percentual__gte=1,
                        percentual__lte=99,
                    )
                ),
                name="cupom_beneficio_valido",
            ),
        ]


class VinculoUsuarioUnidade(models.Model):
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="vinculos_unidades",
    )
    unidade = models.ForeignKey(
        Unidade,
        on_delete=models.CASCADE,
        related_name="vinculos_usuarios",
    )
    papel = models.CharField(
        max_length=24,
        choices=PapelUsuarioUnidade.choices,
    )
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "unidade"],
                name="vinculo_usuario_unidade_unico",
            )
        ]
        verbose_name = "vínculo entre usuário e unidade"
        verbose_name_plural = "vínculos entre usuários e unidades"

    def __str__(self) -> str:
        return f"{self.usuario} — {self.unidade} ({self.get_papel_display()})"
