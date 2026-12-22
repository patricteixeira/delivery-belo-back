from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("mensagens", "0004_tipo_mensagem_pedido_concluido"),
    ]

    operations = [
        migrations.AlterField(
            model_name="mensagemenviada",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("preferencia", "Preferência de ofertas"),
                    ("saudacao", "Saudação"),
                    ("saudacao_fechada", "Saudação com a casa fechada"),
                    ("aviso_fechado", "Aviso de casa fechada"),
                    ("pagamento_confirmado", "Pagamento confirmado"),
                    ("resumo_pedido", "Resumo do pedido"),
                    ("pronto_retirada", "Pronto para retirada"),
                    ("saiu_para_entrega", "Saiu para entrega"),
                    ("pedido_concluido", "Pedido concluído"),
                    ("vinculo_pendente", "Vínculo aguardando pagamento"),
                    ("codigo_invalido", "Código de vínculo inválido"),
                ],
                max_length=32,
            ),
        ),
    ]
