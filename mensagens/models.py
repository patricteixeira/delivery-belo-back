from django.db import models

from unidades.escopo import ModeloComEscopoDeUnidade


class Contato(ModeloComEscopoDeUnidade):
    """Um número de WhatsApp que conversou com a casa.

    O número vem verificado pela Meta (ou pelo simulador); o cliente nunca o digita.
    """

    numero_e164 = models.CharField(max_length=20)
    # A API pode usar o celular brasileiro sem o nono dígito. A resposta usa
    # exatamente o destinatário confirmado pela Meta, sem alterar o wa_id.
    identificador_destinatario = models.CharField(max_length=20, blank=True, default="")
    primeiro_contato_em = models.DateTimeField()
    # Abre a janela de 24 h da Meta para mensagens livres.
    ultima_mensagem_cliente_em = models.DateTimeField(null=True, blank=True)
    # Última interação do cliente, bot ou equipe, mantida para consulta operacional.
    ultima_atividade_em = models.DateTimeField(null=True, blank=True)
    aviso_fechado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "numero_e164"], name="contato_unico_por_unidade"
            )
        ]

    def __str__(self) -> str:
        return self.numero_e164


class MensagemRecebida(ModeloComEscopoDeUnidade):
    contato = models.ForeignKey(
        Contato, on_delete=models.CASCADE, related_name="mensagens_recebidas"
    )
    # Deduplica as reentregas do webhook.
    identificador = models.CharField(max_length=128, unique=True)
    texto = models.TextField(blank=True, default="")
    eco = models.BooleanField(default=False)
    recebida_em = models.DateTimeField()


class TipoMensagem(models.TextChoices):
    PREFERENCIA = "preferencia", "Preferência de ofertas"
    SAUDACAO = "saudacao", "Saudação"
    SAUDACAO_FECHADA = "saudacao_fechada", "Saudação com a casa fechada"
    AVISO_FECHADO = "aviso_fechado", "Aviso de casa fechada"
    PAGAMENTO_CONFIRMADO = "pagamento_confirmado", "Pagamento confirmado"
    RESUMO_PEDIDO = "resumo_pedido", "Resumo do pedido"
    PRONTO_RETIRADA = "pronto_retirada", "Pronto para retirada"
    SAIU_PARA_ENTREGA = "saiu_para_entrega", "Saiu para entrega"
    PEDIDO_CONCLUIDO = "pedido_concluido", "Pedido concluído"
    VINCULO_PENDENTE = "vinculo_pendente", "Vínculo aguardando pagamento"
    CODIGO_INVALIDO = "codigo_invalido", "Código de vínculo inválido"


class EstadoEnvio(models.TextChoices):
    ENVIADA = "enviada", "Enviada"
    FORA_DA_JANELA = "fora_da_janela", "Fora da janela de 24 h"


class MensagemEnviada(ModeloComEscopoDeUnidade):
    contato = models.ForeignKey(
        Contato, on_delete=models.CASCADE, related_name="mensagens_enviadas"
    )
    pedido = models.ForeignKey(
        "pedidos.Pedido",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    tipo = models.CharField(max_length=32, choices=TipoMensagem.choices)
    texto = models.TextField()
    estado = models.CharField(max_length=20, choices=EstadoEnvio.choices)
    # Idempotência: a mesma chave nunca envia duas vezes, mesmo com retry.
    chave = models.CharField(max_length=160, unique=True)
    identificador_externo = models.CharField(max_length=128, blank=True, default="")


class CodigoVinculo(ModeloComEscopoDeUnidade):
    """Código curto do botão "Receber no WhatsApp"; o banco guarda só o hash."""

    pedido = models.ForeignKey(
        "pedidos.Pedido", on_delete=models.CASCADE, related_name="+"
    )
    resumo_codigo = models.CharField(max_length=64, unique=True)
    expira_em = models.DateTimeField()
    usado_em = models.DateTimeField(null=True, blank=True)
