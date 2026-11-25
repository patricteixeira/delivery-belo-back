"""O que o bot diz, na voz da casa.

Frases curtas e calmas, sem emoji nem exclamação, assinadas pela equipe — a mesma
voz do site institucional. Funções puras: horários chegam já no fuso da unidade e
valores vêm dos snapshots do pedido. Só BH tem bot nesta etapa (D-028).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

ASSINATURA = "— equipe Belô BH."
ASSINATURA_SAUDACAO = "— Equipe Belô BH."
DIAS_DA_SEMANA = (
    "na segunda-feira",
    "na terça-feira",
    "na quarta-feira",
    "na quinta-feira",
    "na sexta-feira",
    "no sábado",
    "no domingo",
)


@dataclass(frozen=True)
class LinhaResumo:
    quantidade: int
    nome: str
    valor: Decimal
    adicionais: tuple[str, ...] = ()


def saudacao_do_horario(momento_local: datetime) -> str:
    if momento_local.hour < 12:
        return "Bom dia" if momento_local.hour >= 5 else "Boa noite"
    if momento_local.hour < 18:
        return "Boa tarde"
    return "Boa noite"


def formatar_hora(momento_local: datetime) -> str:
    if momento_local.minute == 0:
        return f"{momento_local.hour}h"
    return f"{momento_local.hour}h{momento_local.minute:02d}"


def formatar_valor(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def descrever_reabertura(agora_local: datetime, abertura_local: datetime) -> str:
    hora = formatar_hora(abertura_local)
    if abertura_local.date() == agora_local.date():
        return f"hoje às {hora}"
    if abertura_local.date() == agora_local.date() + timedelta(days=1):
        return f"amanhã às {hora}"
    return f"{DIAS_DA_SEMANA[abertura_local.weekday()]} às {hora}"


def texto_saudacao_aberta(saudacao: str, link: str) -> str:
    return (
        f"{saudacao}! Que bom ter você por aqui.\n\n"
        "Nosso cardápio está aqui, pra você escolher com calma o que mais gostar:\n"
        f"{link}\n\n"
        f"{ASSINATURA_SAUDACAO}"
    )


def texto_saudacao_fechada(
    saudacao: str,
    agora_local: datetime,
    abertura_local: datetime | None,
    link: str,
) -> str:
    if abertura_local is None:
        situacao = "A casa da Savassi está fechada no momento."
    elif abertura_local.date() == agora_local.date():
        situacao = f"A casa da Savassi abre hoje às {formatar_hora(abertura_local)}."
    else:
        situacao = (
            "A casa da Savassi já fechou por hoje e volta a receber pedidos "
            f"{descrever_reabertura(agora_local, abertura_local)}."
        )
    return (
        f"{saudacao}! Que bom ter você por aqui.\n\n"
        f"{situacao}\n"
        "O cardápio fica aberto para olhar com calma:\n"
        f"{link}\n\n"
        f"{ASSINATURA_SAUDACAO}"
    )


def texto_aviso_fechado(agora_local: datetime, abertura_local: datetime | None) -> str:
    if abertura_local is None:
        quando = "assim que a casa abrir"
    else:
        quando = f"a partir de {descrever_reabertura(agora_local, abertura_local)}"
    return f"A casa está fechada agora. A equipe responde {quando}.\n{ASSINATURA}"


def texto_pagamento_confirmado(
    valor: Decimal,
    aprovado_local: datetime,
    comprovante: str,
    homologacao: bool,
    *,
    rotulo_metodo: str,
) -> str:
    texto = (
        "*Pagamento confirmado.*\n"
        f"R$ {formatar_valor(valor)} · {rotulo_metodo} · "
        f"{formatar_hora(aprovado_local)}\n"
        f"comprovante {comprovante}"
    )
    if homologacao:
        texto += "\n_ambiente de testes · nenhum valor foi cobrado_"
    return texto


def texto_resumo_pedido(
    numero: str,
    linhas: list[LinhaResumo],
    tipo_entrega: str,
    taxa_entrega: Decimal,
    previsao_local: datetime,
    link_acompanhamento: str,
) -> str:
    partes = [f"*Seu pedido {numero}*"]
    for linha in linhas:
        partes.append(
            f"{linha.quantidade}× {linha.nome} · {formatar_valor(linha.valor)}"  # noqa: RUF001
        )
        partes.extend(f"   + {adicional}" for adicional in linha.adicionais)
    if tipo_entrega == "entrega":
        frete = formatar_valor(taxa_entrega) if taxa_entrega else "sem custo"
        partes.append(f"entrega · {frete}")
    hora = formatar_hora(previsao_local)
    previsao = (
        f"Chega por volta de *{hora}*."
        if tipo_entrega == "entrega"
        else f"Fica pronto por volta de *{hora}*."
    )
    return (
        "\n".join(partes)
        + f"\n\n{previsao}\nAcompanhe por aqui: {link_acompanhamento}\n{ASSINATURA}"
    )


def texto_pronto_retirada(numero: str, endereco: dict) -> str:
    return (
        f"*Seu pedido {numero} está pronto.*\n"
        f"Pode vir buscar na {endereco['logradouro']}, {endereco['numero']}.\n"
        f"{ASSINATURA}"
    )


def texto_saiu_para_entrega(numero: str, previsao_local: datetime | None) -> str:
    if previsao_local is None:
        caminho = f"O {numero} está a caminho."
    else:
        caminho = (
            f"O {numero} está a caminho e chega por volta de "
            f"{formatar_hora(previsao_local)}."
        )
    return f"*Saiu para entrega.*\n{caminho}\n{ASSINATURA}"


def texto_pedido_concluido(numero: str, *, retirada: bool) -> str:
    if retirada:
        confirmacao = f"*Pedido {numero} retirado.*"
        despedida = "Que bom receber você aqui na Savassi. Até a próxima."
    else:
        confirmacao = f"*Pedido {numero} entregue.*"
        despedida = "A gente agradece por escolher o Belô. Bom apetite."
    return f"{confirmacao}\n\n{despedida}\n{ASSINATURA}"


def texto_vinculo_pendente(numero: str) -> str:
    return (
        f"Pedido {numero} ligado a este número.\n"
        "Assim que o pagamento for confirmado, aviso por aqui.\n"
        f"{ASSINATURA}"
    )


def texto_codigo_invalido() -> str:
    return (
        "Este código já não vale. Abra o pedido no site e toque de novo em "
        f'"Receber no WhatsApp".\n{ASSINATURA}'
    )
