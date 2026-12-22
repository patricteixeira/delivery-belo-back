import secrets
import uuid

from django.db import models

from unidades.escopo import ModeloComEscopoDeUnidade


def gerar_cupom():
    return "BELO-" + secrets.token_hex(6).upper()


class Inscricao(ModeloComEscopoDeUnidade):
    canal = models.CharField(
        max_length=10, choices=[("email", "E-mail"), ("whatsapp", "WhatsApp")]
    )
    destino = models.CharField(max_length=254)
    nome = models.CharField(max_length=100, blank=True)
    telefone = models.CharField(max_length=16, blank=True)
    aniversario = models.CharField(max_length=5, blank=True)
    versao = models.UUIDField(default=uuid.uuid4)
    consentimento = models.CharField(max_length=64)
    solicitada_em = models.DateTimeField()
    confirmacao = models.CharField(max_length=16, blank=True)
    confirmada_em = models.DateTimeField(null=True)
    revogada_em = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "canal", "destino"], name="marketing_destino_unico"
            )
        ]


class Campanha(ModeloComEscopoDeUnidade):
    chave = models.UUIDField()
    assunto = models.CharField(max_length=120)
    mensagem = models.TextField(max_length=1600)
    segmento = models.CharField(max_length=16)
    percentual = models.PositiveSmallIntegerField(null=True)
    frete_gratis = models.BooleanField(default=False)
    ativa = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "chave"], name="marketing_campanha_unica"
            ),
            models.UniqueConstraint(
                fields=["unidade"],
                condition=models.Q(ativa=True, segmento="aniversario"),
                name="marketing_um_aniversario",
            ),
        ]


class Envio(ModeloComEscopoDeUnidade):
    campanha = models.ForeignKey(
        Campanha, on_delete=models.PROTECT, related_name="envios"
    )
    inscricao = models.ForeignKey(Inscricao, on_delete=models.PROTECT, related_name="+")
    versao = models.UUIDField()
    titular = models.CharField(max_length=64)
    ano = models.PositiveSmallIntegerField()
    estado = models.CharField(max_length=16, default="pendente")
    codigo = models.CharField(max_length=40, unique=True, default=gerar_cupom)
    enviado_em = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["campanha", "inscricao", "ano"],
                name="marketing_um_envio_por_ano",
            )
        ]
        indexes = [
            models.Index(fields=["unidade", "estado", "id"], name="marketing_fila")
        ]
