from django.db import models

from unidades.escopo import ModeloComEscopoDeUnidade


class AcessoCliente(ModeloComEscopoDeUnidade):
    resumo_token = models.CharField(max_length=64, unique=True)
    finalidade = models.CharField(
        max_length=12, choices=[("navegador", "Navegador"), ("link", "Link pessoal")]
    )
    pedido = models.ForeignKey(
        "pedidos.Pedido", on_delete=models.CASCADE, related_name="+"
    )
    pedido_endereco = models.ForeignKey(
        "pedidos.Pedido", null=True, on_delete=models.CASCADE, related_name="+"
    )
    expira_em = models.DateTimeField()
    usado_em = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["unidade", "expira_em"], name="cliente_acesso_expiracao"
            )
        ]
