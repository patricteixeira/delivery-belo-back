from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from mensagens.textos import (
    LinhaResumo,
    descrever_reabertura,
    formatar_hora,
    formatar_valor,
    saudacao_do_horario,
    texto_aviso_fechado,
    texto_codigo_invalido,
    texto_pagamento_confirmado,
    texto_pronto_retirada,
    texto_resumo_pedido,
    texto_saiu_para_entrega,
    texto_saudacao_aberta,
    texto_saudacao_fechada,
    texto_vinculo_pendente,
)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def _local(dia: int, hora: int, minuto: int = 0) -> datetime:
    # 25/09/2026 é uma sexta-feira.
    return datetime(2026, 9, dia, hora, minuto, tzinfo=SAO_PAULO)


SEX_23H = _local(25, 23)
SAB_2H = _local(26, 2)
SAB_8H = _local(26, 8)


def test_saudacao_aberta():
    assert texto_saudacao_aberta("Boa tarde", "https://x/bh/identificar#cliente=A") == (
        "Boa tarde. Que bom ter você por aqui.\n\n"
        "O cardápio da Belô Savassi está aberto para pedir sem pressa:\n"
        "https://x/bh/identificar#cliente=A\n\n"
        "O link é só seu e já reconhece este número.\n"
        "— equipe Belô BH."
    )


def test_saudacao_fechada_depois_do_expediente():
    assert texto_saudacao_fechada("Boa noite", SEX_23H, SAB_8H, "L") == (
        "Boa noite. Que bom ter você por aqui.\n\n"
        "A casa da Savassi já fechou por hoje e volta a receber pedidos "
        "amanhã às 8h.\n"
        "O cardápio fica aberto para olhar com calma:\n"
        "L\n\n"
        "— equipe Belô BH."
    )


def test_saudacao_fechada_de_madrugada():
    texto = texto_saudacao_fechada("Bom dia", SAB_2H, SAB_8H, "L")

    assert texto.split("\n\n")[1].split("\n")[0] == "A casa da Savassi abre hoje às 8h."


def test_saudacao_fechada_sem_expediente():
    texto = texto_saudacao_fechada("Boa noite", SEX_23H, None, "L")

    assert texto.split("\n\n")[1].split("\n")[0] == (
        "A casa da Savassi está fechada no momento."
    )


def test_aviso_fechado():
    assert texto_aviso_fechado(SEX_23H, SAB_8H) == (
        "A casa está fechada agora. A equipe responde a partir de amanhã às 8h.\n"
        "— equipe Belô BH."
    )
    assert texto_aviso_fechado(SEX_23H, None) == (
        "A casa está fechada agora. A equipe responde assim que a casa abrir.\n"
        "— equipe Belô BH."
    )


def test_pagamento_confirmado_na_homologacao():
    assert texto_pagamento_confirmado(
        Decimal("140.00"), _local(25, 11, 52), "pix-123", True
    ) == (
        "*Pagamento confirmado.*\n"
        "R$ 140,00 · Pix · 11h52\n"
        "comprovante pix-123\n"
        "_ambiente de testes · nenhum valor foi cobrado_"
    )


def test_pagamento_confirmado_fora_da_homologacao_nao_tem_aviso_de_teste():
    assert texto_pagamento_confirmado(
        Decimal("140.00"), _local(25, 11, 52), "pix-123", False
    ) == ("*Pagamento confirmado.*\nR$ 140,00 · Pix · 11h52\ncomprovante pix-123")


def test_resumo_de_entrega():
    linhas = [
        LinhaResumo(1, "Uai Sô!", Decimal("69.00")),
        LinhaResumo(2, "Pão de Queijo", Decimal("14.00")),
        LinhaResumo(1, "Bowl", Decimal("38.00"), ("Ovo", "Bacon")),
    ]

    assert texto_resumo_pedido(
        "BH-042", linhas, "entrega", Decimal("8.00"), _local(25, 12, 35), "L"
    ) == (
        "*Seu pedido BH-042*\n"
        "1× Uai Sô! · 69,00\n"  # noqa: RUF001
        "2× Pão de Queijo · 14,00\n"  # noqa: RUF001
        "1× Bowl · 38,00\n"  # noqa: RUF001
        "   + Ovo\n"
        "   + Bacon\n"
        "entrega · 8,00\n\n"
        "Chega por volta de *12h35*.\n"
        "Acompanhe por aqui: L\n"
        "— equipe Belô BH."
    )


def test_resumo_de_retirada():
    linhas = [LinhaResumo(1, "Espresso", Decimal("10.00"))]

    assert texto_resumo_pedido(
        "BH-007", linhas, "retirada", Decimal("0.00"), _local(25, 12, 15), "L"
    ) == (
        "*Seu pedido BH-007*\n"
        "1× Espresso · 10,00\n\n"  # noqa: RUF001
        "Fica pronto por volta de *12h15*.\n"
        "Acompanhe por aqui: L\n"
        "— equipe Belô BH."
    )


def test_resumo_com_entrega_gratis():
    linhas = [LinhaResumo(1, "Espresso", Decimal("10.00"))]

    texto = texto_resumo_pedido(
        "BH-007", linhas, "entrega", Decimal("0.00"), _local(25, 12, 15), "L"
    )

    assert "entrega · sem custo\n" in texto


def test_pronto_retirada():
    assert texto_pronto_retirada(
        "BH-042", {"logradouro": "Rua Sergipe", "numero": "1329"}
    ) == (
        "*Seu pedido BH-042 está pronto.*\n"
        "Pode vir buscar na Rua Sergipe, 1329.\n"
        "— equipe Belô BH."
    )


def test_saiu_com_e_sem_previsao():
    assert texto_saiu_para_entrega("BH-042", _local(25, 12, 35)) == (
        "*Saiu para entrega.*\n"
        "O BH-042 está a caminho e chega por volta de 12h35.\n"
        "— equipe Belô BH."
    )
    assert texto_saiu_para_entrega("BH-042", None) == (
        "*Saiu para entrega.*\nO BH-042 está a caminho.\n— equipe Belô BH."
    )


def test_vinculo_pendente_e_codigo_invalido():
    assert texto_vinculo_pendente("BH-042") == (
        "Pedido BH-042 ligado a este número.\n"
        "Assim que o pagamento for confirmado, aviso por aqui.\n"
        "— equipe Belô BH."
    )
    assert texto_codigo_invalido() == (
        "Este código já não vale. Abra o pedido no site e toque de novo em "
        '"Receber no WhatsApp".\n'
        "— equipe Belô BH."
    )


def test_descrever_reabertura():
    assert descrever_reabertura(SAB_2H, SAB_8H) == "hoje às 8h"
    assert descrever_reabertura(SEX_23H, SAB_8H) == "amanhã às 8h"
    assert descrever_reabertura(SEX_23H, _local(28, 8)) == "na segunda-feira às 8h"
    assert descrever_reabertura(_local(24, 23), _local(26, 8, 30)) == (
        "no sábado às 8h30"
    )


def test_saudacao_por_horario():
    assert saudacao_do_horario(_local(25, 11, 59)) == "Bom dia"
    assert saudacao_do_horario(_local(25, 12)) == "Boa tarde"
    assert saudacao_do_horario(_local(25, 17, 59)) == "Boa tarde"
    assert saudacao_do_horario(_local(25, 18)) == "Boa noite"
    assert saudacao_do_horario(_local(25, 0, 30)) == "Boa noite"


def test_formatacao_de_hora_e_valor():
    assert formatar_hora(_local(25, 8)) == "8h"
    assert formatar_hora(_local(25, 8, 5)) == "8h05"
    assert formatar_hora(_local(25, 11, 52)) == "11h52"
    assert formatar_valor(Decimal("69")) == "69,00"
    assert formatar_valor(Decimal("1234.5")) == "1.234,50"
