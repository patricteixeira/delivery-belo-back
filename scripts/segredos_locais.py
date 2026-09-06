"""Validação sem dependências, compartilhada pelo provisionamento e pelo Django."""

VALORES_PUBLICOS = frozenset(
    {
        "belocafe",
        "defina-uma-senha-local",
        "defina-um-segredo-local",
        "troque-esta-chave-no-seu-ambiente",
        "chave_publica_exclusiva_do_desenvolvimento_local",
        "chave-insegura-exclusiva-do-desenvolvimento-local",
        "segredo-local-de-desenvolvimento",
    }
)


def validar_segredo(nome: str, valor: str) -> str:
    if len(valor.strip()) < 32 or valor.strip() in VALORES_PUBLICOS:
        raise ValueError(
            f"{nome} exige um segredo privado com pelo menos 32 caracteres. "
            "Execute scripts/preparar_ambiente_local.py; para migrar uma "
            "configuração antiga, use --rotacionar."
        )
    return valor
