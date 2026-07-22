from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import (
    ModoFrete,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

PAPEIS_OPERACIONAIS_UNIDADE = frozenset(PapelUsuarioUnidade.values)
PAPEIS_GESTAO_UNIDADE = frozenset(
    {
        PapelUsuarioUnidade.ADMIN_GERAL,
        PapelUsuarioUnidade.GERENTE_UNIDADE,
    }
)


class RecursoPublicoNaoEncontrado(LookupError):
    pass


class UnidadeAdministrativaNaoEncontrada(LookupError):
    pass


class PermissaoUnidadeNegada(PermissionError):
    pass


class ConfiguracaoEntregaInvalida(ValueError):
    def __init__(self, campo: str, mensagem: str) -> None:
        self.campo = campo
        super().__init__(mensagem)


def obter_unidade_publica(slug_unidade: str) -> Unidade:
    try:
        return Unidade.objects.get(slug=slug_unidade, ativo=True)
    except Unidade.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado from erro


def obter_unidade_administrativa(
    *,
    slug_unidade: str,
    ator,
    papeis_permitidos: frozenset[str] = PAPEIS_OPERACIONAIS_UNIDADE,
) -> Unidade:
    """Resolve uma unidade ativa e revalida o papel do usuário a cada requisição."""
    try:
        unidade = obter_unidade_publica(slug_unidade)
    except RecursoPublicoNaoEncontrado as erro:
        raise UnidadeAdministrativaNaoEncontrada from erro

    possui_vinculo = VinculoUsuarioUnidade.objects.filter(
        usuario_id=ator.pk,
        usuario__is_active=True,
        unidade=unidade,
        ativo=True,
        papel__in=papeis_permitidos,
    ).exists()
    if not possui_vinculo:
        raise PermissaoUnidadeNegada
    return unidade


@transaction.atomic
def alterar_configuracao_entrega(
    *,
    unidade: Unidade,
    alteracoes: dict,
) -> Unidade:
    """Valida e persiste a configuração viva usada no cálculo de pedidos."""
    valores = {
        "aceita_retirada": unidade.aceita_retirada,
        "aceita_entrega": unidade.aceita_entrega,
        "modo_frete": unidade.modo_frete,
        "valor_frete": unidade.valor_frete,
        "faixas_frete": unidade.faixas_frete,
        "tempo_estimado_retirada_min": unidade.tempo_estimado_retirada_min,
        "tempo_estimado_entrega_min": unidade.tempo_estimado_entrega_min,
    }
    valores.update(alteracoes)
    valores["faixas_frete"] = _normalizar_faixas_frete(valores["faixas_frete"])
    _validar_coerencia_frete(valores)

    for campo, valor in valores.items():
        setattr(unidade, campo, valor)
    unidade.save(update_fields=(*valores.keys(), "atualizado_em"))
    return unidade


def _normalizar_faixas_frete(faixas: list[dict]) -> list[dict[str, str]]:
    normalizadas = []
    try:
        for faixa in faixas:
            limite = Decimal(str(faixa["ate_subtotal"]))
            valor = Decimal(str(faixa["valor"]))
            if (
                not limite.is_finite()
                or not valor.is_finite()
                or limite < Decimal("0.00")
                or valor < Decimal("0.00")
            ):
                raise ConfiguracaoEntregaInvalida(
                    "faixas_frete",
                    "Limites e valores das faixas não podem ser negativos.",
                )
            normalizadas.append(
                {
                    "ate_subtotal": f"{limite:.2f}",
                    "valor": f"{valor:.2f}",
                }
            )
    except (InvalidOperation, KeyError, TypeError) as erro:
        raise ConfiguracaoEntregaInvalida(
            "faixas_frete",
            "As faixas de frete são inválidas.",
        ) from erro

    normalizadas.sort(key=lambda faixa: Decimal(faixa["ate_subtotal"]))
    limites = [faixa["ate_subtotal"] for faixa in normalizadas]
    if len(limites) != len(set(limites)):
        raise ConfiguracaoEntregaInvalida(
            "faixas_frete",
            "Cada limite de subtotal deve ser único.",
        )
    return normalizadas


def _validar_coerencia_frete(valores: dict) -> None:
    modo = valores["modo_frete"]
    valor = valores["valor_frete"]
    faixas = valores["faixas_frete"]

    if modo == ModoFrete.POR_FAIXA:
        if valor != Decimal("0.00"):
            raise ConfiguracaoEntregaInvalida(
                "valor_frete",
                "O frete por faixa não usa um valor fixo.",
            )
        if not faixas:
            raise ConfiguracaoEntregaInvalida(
                "faixas_frete",
                "Informe ao menos uma faixa de frete.",
            )
        return

    if faixas:
        raise ConfiguracaoEntregaInvalida(
            "faixas_frete",
            "Faixas só podem ser usadas no modo por faixa.",
        )
    if modo == ModoFrete.GRATIS and valor != Decimal("0.00"):
        raise ConfiguracaoEntregaInvalida(
            "valor_frete",
            "O frete grátis deve ter valor zero.",
        )
