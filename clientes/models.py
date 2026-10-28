from django.db import models

from unidades.escopo import ModeloComEscopoDeUnidade


class AcessoCliente(ModeloComEscopoDeUnidade):
    resumo_token = models.CharField(max_length=64, unique=True)
    finalidade = models.CharField(
        max_length=12,
        choices=[
            ("navegador", "Navegador"),
            ("link", "Link pessoal"),
            ("bot", "Link do WhatsApp"),
        ],
    )
    # O link do bot pode chegar a quem nunca comprou: não há pedido para lembrar.
    pedido = models.ForeignKey(
        "pedidos.Pedido", null=True, on_delete=models.CASCADE, related_name="+"
    )
    pedido_endereco = models.ForeignKey(
        "pedidos.Pedido", null=True, on_delete=models.CASCADE, related_name="+"
    )
    # Número verificado pelo WhatsApp e até quando os pedidos desta sessão o avisam.
    contato = models.ForeignKey(
        "mensagens.Contato", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    vincula_ate = models.DateTimeField(null=True)
    expira_em = models.DateTimeField()
    usado_em = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["unidade", "expira_em"], name="cliente_acesso_expiracao"
            )
        ]
