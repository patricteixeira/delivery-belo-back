import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import (
    ModoFrete,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

PAPEIS_GESTAO_UNIDADE = frozenset(
    {
        PapelUsuarioUnidade.ADMIN_GERAL,
        PapelUsuarioUnidade.GERENTE_UNIDADE,
    }
)
PAPEIS_OPERACIONAIS_UNIDADE = PAPEIS_GESTAO_UNIDADE | {PapelUsuarioUnidade.ATENDENTE}
PAPEIS_MARKETING_UNIDADE = PAPEIS_GESTAO_UNIDADE | {PapelUsuarioUnidade.MARKETING}


class EstadoCardapio(StrEnum):
    ABERTO = "aberto"
    FECHADO = "fechado"
    PAUSADO = "pausado"


def papeis_estorno_integral_unidade(slug_unidade):
    if slug_unidade == "bh":
        return frozenset({PapelUsuarioUnidade.ADMIN_GERAL})
    return PAPEIS_GESTAO_UNIDADE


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


class PerfilPublicoInvalido(ValueError):
    def __init__(self, campo: str, mensagem: str) -> None:
        self.campo = campo
        super().__init__(mensagem)


PADRAO_HORA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
CAMPOS_OBRIGATORIOS_ENDERECO_UNIDADE = (
    "cep",
    "logradouro",
    "numero",
    "bairro",
    "cidade",
)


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
        "faixas_distancia": unidade.faixas_distancia,
        "frete_gratis_distancia": unidade.frete_gratis_distancia,
        "frete_gratis_condicionado": unidade.frete_gratis_condicionado,
        "tempo_estimado_retirada_min": unidade.tempo_estimado_retirada_min,
        "tempo_estimado_entrega_min": unidade.tempo_estimado_entrega_min,
    }
    valores.update(alteracoes)
    valores["faixas_frete"] = _normalizar_faixas_frete(valores["faixas_frete"])
    valores["faixas_distancia"] = _normalizar_faixas_distancia(
        valores["faixas_distancia"]
    )
    valores["frete_gratis_condicionado"] = _normalizar_frete_gratis_condicionado(
        valores["frete_gratis_condicionado"]
    )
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

    if modo == ModoFrete.POR_DISTANCIA:
        if not valores["faixas_distancia"]:
            raise ConfiguracaoEntregaInvalida(
                "faixas_distancia", "Cadastre ao menos uma faixa de distância."
            )
        if valor != 0:
            raise ConfiguracaoEntregaInvalida(
                "valor_frete", "O frete por distância não usa valor fixo."
            )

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


def _normalizar_frete_gratis_condicionado(regra):
    if regra is None:
        return None
    try:
        limite = Decimal(str(regra["ate_km"]))
        subtotal = Decimal(str(regra["acima_subtotal"]))
        if not (
            Decimal("0.01") <= limite <= Decimal("999.99")
            and 0 <= subtotal <= Decimal("999999.99")
        ):
            raise ValueError
    except (InvalidOperation, KeyError, TypeError, ValueError) as erro:
        raise ConfiguracaoEntregaInvalida(
            "frete_gratis_condicionado",
            "Informe a distância limite e o subtotal para o frete grátis.",
        ) from erro
    return {"ate_km": f"{limite:.2f}", "acima_subtotal": f"{subtotal:.2f}"}


def _normalizar_faixas_distancia(faixas):
    normalizadas = []
    try:
        for faixa in faixas:
            limite, taxa = (Decimal(str(faixa[campo])) for campo in ("ate_km", "valor"))
            tempo = faixa["tempo_minutos"]
            if not (
                limite.is_finite()
                and Decimal("0.01") <= limite <= Decimal("999.99")
                and taxa.is_finite()
                and 0 <= taxa <= Decimal("999999.99")
                and type(tempo) is int
                and 1 <= tempo <= 1440
            ):
                raise ValueError
            normalizadas.append(
                {
                    "ate_km": f"{limite:.2f}",
                    "valor": f"{taxa:.2f}",
                    "tempo_minutos": tempo,
                }
            )
    except (InvalidOperation, KeyError, TypeError, ValueError) as erro:
        raise ConfiguracaoEntregaInvalida(
            "faixas_distancia", "Informe a distância, a taxa e o prazo de cada faixa."
        ) from erro
    normalizadas.sort(key=lambda faixa: Decimal(faixa["ate_km"]))
    if len({faixa["ate_km"] for faixa in normalizadas}) != len(normalizadas):
        raise ConfiguracaoEntregaInvalida(
            "faixas_distancia", "Cada limite de distância deve ser único."
        )
    return normalizadas


@transaction.atomic
def alterar_perfil_publico(*, unidade: Unidade, alteracoes: dict) -> Unidade:
    """Valida e persiste o que o público vê sobre a casa: endereço e expediente."""
    valores = {
        "endereco": unidade.endereco,
        "horarios_funcionamento": unidade.horarios_funcionamento,
    }
    valores.update(alteracoes)
    if "horarios_especiais" in alteracoes:
        valores["horarios_especiais"] = normalizar_especiais(
            alteracoes["horarios_especiais"]
        )
    valores["endereco"] = _normalizar_endereco_unidade(valores["endereco"])
    valores["horarios_funcionamento"] = normalizar_horarios_semanais(
        valores["horarios_funcionamento"]
    )

    for campo, valor in valores.items():
        setattr(unidade, campo, valor)
    unidade.save(update_fields=(*valores.keys(), "atualizado_em"))
    return unidade


def normalizar_horarios_semanais(horarios) -> list[dict]:
    if not isinstance(horarios, list):
        raise PerfilPublicoInvalido(
            "horarios_funcionamento",
            "O expediente deve ser uma lista de intervalos.",
        )

    normalizados = []
    for horario in horarios:
        if not isinstance(horario, dict):
            raise PerfilPublicoInvalido(
                "horarios_funcionamento",
                "Cada intervalo deve informar dia, abertura e fechamento.",
            )

        dia = horario.get("dia_semana")
        abre = horario.get("abre")
        fecha = horario.get("fecha")

        if isinstance(dia, bool) or not isinstance(dia, int) or not 0 <= dia <= 6:
            raise PerfilPublicoInvalido(
                "horarios_funcionamento",
                "O dia da semana deve ser um número inteiro de 0 a 6.",
            )
        for rotulo, valor in (("abertura", abre), ("fechamento", fecha)):
            if not isinstance(valor, str) or not PADRAO_HORA.match(valor):
                raise PerfilPublicoInvalido(
                    "horarios_funcionamento",
                    f"O horário de {rotulo} deve usar o formato HH:MM.",
                )
        # Comparação textual é exata porque o padrão exige HH:MM com zero à esquerda.
        if abre >= fecha:
            raise PerfilPublicoInvalido(
                "horarios_funcionamento",
                "O fechamento deve ser posterior à abertura no mesmo dia.",
            )

        normalizados.append({"dia_semana": dia, "abre": abre, "fecha": fecha})

    dias = [horario["dia_semana"] for horario in normalizados]
    if len(dias) != len(set(dias)):
        raise PerfilPublicoInvalido(
            "horarios_funcionamento",
            "Cada dia da semana aceita apenas um intervalo.",
        )

    normalizados.sort(key=lambda horario: horario["dia_semana"])
    return normalizados


def _normalizar_endereco_unidade(endereco) -> dict[str, str]:
    if not isinstance(endereco, dict):
        raise PerfilPublicoInvalido("endereco", "O endereço deve ser um objeto.")
    if not endereco:
        return {}

    normalizado = {}
    for campo in CAMPOS_OBRIGATORIOS_ENDERECO_UNIDADE:
        valor = endereco.get(campo)
        if not isinstance(valor, str) or not valor.strip():
            raise PerfilPublicoInvalido(
                "endereco",
                f"O campo {campo} é obrigatório quando o endereço é informado.",
            )
        normalizado[campo] = valor.strip()

    complemento = endereco.get("complemento", "")
    if not isinstance(complemento, str):
        raise PerfilPublicoInvalido("endereco", "O complemento deve ser um texto.")
    normalizado["complemento"] = complemento.strip()

    return normalizado


def normalizar_especiais(datas):
    campo = "horarios_especiais"
    if not isinstance(datas, list) or len(datas) > 100:
        raise PerfilPublicoInvalido(campo, "Informe até 100 datas especiais.")
    agenda = {}
    for item in datas:
        if not isinstance(item, dict) or set(item) not in (
            {"data"},
            {"data", "abre", "fecha"},
        ):
            raise PerfilPublicoInvalido(
                campo, "Informe a data e os dois horários ou marque fechado."
            )
        try:
            dia = date.fromisoformat(item["data"])
        except (TypeError, ValueError) as erro:
            raise PerfilPublicoInvalido(campo, "Informe uma data válida.") from erro
        if dia.isoformat() != item["data"] or dia in agenda:
            raise PerfilPublicoInvalido(
                campo, "Informe cada data uma vez, no formato AAAA-MM-DD."
            )
        if "abre" in item:
            try:
                normalizar_horarios_semanais([{**item, "dia_semana": dia.weekday()}])
            except PerfilPublicoInvalido as erro:
                raise PerfilPublicoInvalido(
                    campo, "Confira os horários dessa data."
                ) from erro
        agenda[dia] = item
    return [agenda[dia] for dia in sorted(agenda)]


def expediente_do_dia(unidade, dia):
    for especial in unidade.horarios_especiais or []:
        if especial["data"] == dia.isoformat():
            return especial if "abre" in especial else None
    return next(
        (
            item
            for item in unidade.horarios_funcionamento or []
            if item.get("dia_semana") == dia.weekday()
        ),
        None,
    )


def calcular_aberto_agora(unidade: Unidade, momento: datetime | None = None) -> bool:
    """Diz se a unidade está dentro do expediente, no fuso dela.

    O cálculo pertence ao servidor porque o fuso é da unidade: o navegador de quem
    compra pode estar em qualquer lugar. Expediente vazio significa fechada, que é o
    padrão seguro para uma unidade recém-criada.
    """
    fuso = ZoneInfo(unidade.fuso_horario)
    agora = (momento or timezone.now()).astimezone(fuso)
    hora_corrente = agora.strftime("%H:%M")

    horario = expediente_do_dia(unidade, agora.date())
    return horario is not None and horario["abre"] <= hora_corrente < horario["fecha"]


def calcular_estado_cardapio(
    unidade: Unidade, momento: datetime | None = None
) -> EstadoCardapio:
    agora = momento or timezone.now()
    if not unidade.ativo or not calcular_aberto_agora(unidade, agora):
        return EstadoCardapio.FECHADO
    if unidade.slug == "bh" and settings.CARDAPIO_BH_MANUTENCAO:
        inicio, fim = settings.CARDAPIO_BH_MANUTENCAO
        if inicio <= agora < fim:
            return EstadoCardapio.FECHADO
    if unidade.cardapio_pausado:
        return EstadoCardapio.PAUSADO
    return EstadoCardapio.ABERTO


@transaction.atomic
def alterar_pausa_cardapio(*, unidade: Unidade, cardapio_pausado: bool) -> Unidade:
    unidade = Unidade.objects.select_for_update().get(pk=unidade.pk)
    if unidade.cardapio_pausado != cardapio_pausado:
        unidade.cardapio_pausado = cardapio_pausado
        unidade.save(update_fields=["cardapio_pausado", "atualizado_em"])
    return unidade


def calcular_proxima_abertura(
    unidade: Unidade, momento: datetime | None = None
) -> datetime | None:
    """Primeira abertura estritamente depois de `momento`, no fuso da unidade.

    Serve para dizer ao cliente quando a casa volta a receber pedidos. Expediente
    vazio não tem próxima abertura.
    """
    fuso = ZoneInfo(unidade.fuso_horario)
    agora = (momento or timezone.now()).astimezone(fuso)
    # Cada exceção pode suprimir uma semana inteira se a loja só abre um dia.
    for deslocamento in range(8 + 7 * len(unidade.horarios_especiais or [])):
        dia = agora.date() + timedelta(days=deslocamento)
        horario = expediente_do_dia(unidade, dia)
        if horario:
            hora, minuto = (int(parte) for parte in horario["abre"].split(":"))
            abertura = datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=fuso)
            if abertura > agora:
                return abertura
    return None


@transaction.atomic
def alterar_configuracao_producao(*, unidade, ator, alteracoes):
    papeis = (
        PAPEIS_GESTAO_UNIDADE
        if "aceite_automatico" in alteracoes
        else PAPEIS_OPERACIONAIS_UNIDADE
    )
    obter_unidade_administrativa(
        slug_unidade=unidade.slug, ator=ator, papeis_permitidos=papeis
    )
    unidade = Unidade.objects.select_for_update().get(pk=unidade.pk)
    for campo in ("aceite_automatico", "impressao_automatica"):
        if campo in alteracoes:
            setattr(unidade, campo, alteracoes[campo])
    unidade.save(
        update_fields=["aceite_automatico", "impressao_automatica", "atualizado_em"]
    )
    return unidade
