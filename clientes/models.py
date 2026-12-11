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


class PerfilCliente(ModeloComEscopoDeUnidade):
    acesso = models.OneToOneField(
        AcessoCliente, null=True, on_delete=models.CASCADE, related_name="+"
    )
    contato = models.OneToOneField(
        "mensagens.Contato", null=True, on_delete=models.CASCADE, related_name="+"
    )
    pedido = models.ForeignKey(
        "pedidos.Pedido", on_delete=models.CASCADE, related_name="+"
    )
    pedidos_lembrados = models.ManyToManyField(
        "pedidos.Pedido", related_name="perfis_de_recompra", blank=True
    )
    enderecos = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(acesso__isnull=False, contato__isnull=True)
                | models.Q(acesso__isnull=True, contato__isnull=False),
                name="perfil_cliente_um_titular",
            )
        ]
