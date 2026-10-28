import re


def normalizar_numero_whatsapp(numero: str) -> str:
    """Devolve o número em E.164 (`+5531990971329`), o formato dos pedidos.

    Com "+", o número já vem com o código do país e só perde a pontuação. Sem ele,
    10 ou 11 dígitos são um telefone brasileiro digitado sem o 55. O WhatsApp pode
    entregar o celular brasileiro sem o nono dígito; ele é recolocado para que o
    mesmo cliente seja reconhecido nos pedidos.
    """
    digitos = re.sub(r"\D", "", numero)
    if numero.strip().startswith("+"):
        return f"+{digitos}"
    if len(digitos) in (10, 11):
        digitos = f"55{digitos}"
    if len(digitos) == 12 and digitos.startswith("55") and digitos[4] in "6789":
        digitos = f"{digitos[:4]}9{digitos[4:]}"
    return f"+{digitos}"
