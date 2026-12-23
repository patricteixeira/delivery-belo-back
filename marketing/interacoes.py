"""Eventos do cardápio. A identidade e o nome do produto vêm do servidor."""

from uuid import UUID

from rest_framework.exceptions import NotFound, ValidationError

from cardapio.servicos import nomes_de_produtos_publicos

from .models import VisitaProduto

VERSAO = "interacoes-v2"
CLIQUES = {
    "abrir_produto": "Ver ou montar produto",
    "ampliar_foto": "Ampliar foto",
    "fechar_foto": "Fechar foto",
    "adicional": "Marcar ou desmarcar adicional",
    "quantidade": "Escolher quantidade",
    "incluir": "Adicionar à sacola",
    "abrir_sacola": "Abrir sacola",
    "aumentar": "Aumentar quantidade",
    "diminuir": "Diminuir quantidade",
    "remover": "Remover da sacola",
    "editar": "Editar item",
    "salvar": "Salvar alterações",
    "cancelar_edicao": "Cancelar edição",
    "sugestao": "Adicionar sugestão",
    "voltar": "Voltar ao cardápio",
    "finalizar": "Finalizar pedido",
    "ofertas": "Receber ofertas",
    "repetir": "Repetir pedido",
}
SEM_PRODUTO = {"abrir_sacola", "voltar", "finalizar", "ofertas", "repetir"}
MOVIMENTOS = {"adicionar", "retirar"}


def inteiro(valor, minimo, maximo):
    if type(valor) is not int or not minimo <= valor <= maximo:
        raise ValidationError("Número inválido.")


def validar(evento):
    if not isinstance(evento, dict) or not isinstance(evento.get("tipo"), str):
        raise ValidationError("Evento inválido.")
    tipo = evento["tipo"]
    campos = {"tipo", "codigo"}
    if tipo not in SEM_PRODUTO:
        campos.add("produto_id")
        inteiro(evento.get("produto_id"), 1, 2**63 - 1)
    if tipo in MOVIMENTOS:
        campos.add("quantidade")
        inteiro(evento.get("quantidade"), 1, 32767)
    elif tipo == "visita":
        if "tempo_ms" in evento:
            campos.add("tempo_ms")
            inteiro(evento["tempo_ms"], 0, 86400000)
    elif tipo not in CLIQUES:
        raise ValidationError("Ação desconhecida.")
    if set(evento) != campos or not isinstance(evento.get("codigo"), str):
        raise ValidationError("Campos inválidos.")
    try:
        codigo = UUID(evento["codigo"])
    except ValueError as erro:
        raise ValidationError("Código inválido.") from erro
    if codigo.version != 4:
        raise ValidationError("Código inválido.")
    return {**evento, "codigo": codigo}


def registrar_lote(unidade, permissao, telefone, eventos):
    if not isinstance(eventos, list) or not 1 <= len(eventos) <= 20:
        raise ValidationError("Envie de 1 a 20 eventos.")
    lote = [validar(evento) for evento in eventos]
    lista = VisitaProduto.objetos.por_unidade(unidade).filter(permissao=permissao)
    # A permissão está bloqueada até o fim da transação. O mesmo fechamento
    # pode chegar pelo pagehide e pela troca de página em qualquer ordem.
    existentes = {
        item.codigo: item
        for item in lista.filter(codigo__in=[e["codigo"] for e in lote])
    }
    novos = {}
    for evento in lote:
        codigo = evento["codigo"]
        anterior = existentes.get(codigo) or novos.get(codigo)
        if anterior:
            atualizar_tempo(anterior, evento)
        else:
            novos[codigo] = VisitaProduto(
                unidade=unidade, permissao=permissao, telefone=telefone, **evento
            )
    produtos = {item.produto_id for item in novos.values() if item.produto_id}
    nomes = nomes_de_produtos_publicos(unidade, produtos) if produtos else {}
    for item in novos.values():
        if item.produto_id and item.produto_id not in nomes:
            raise NotFound()
        item.nome_produto = nomes.get(item.produto_id, "")
    if novos:
        lista.bulk_create(list(novos.values()))


def atualizar_tempo(anterior, evento):
    if anterior.tipo != evento["tipo"] or anterior.produto_id != evento.get(
        "produto_id"
    ):
        raise ValidationError("Código já utilizado.")
    if anterior.tipo == "visita" and evento.get("tempo_ms", -1) > (
        anterior.tempo_ms if anterior.tempo_ms is not None else -1
    ):
        anterior.tempo_ms = evento["tempo_ms"]
        if anterior.pk:
            anterior.save(update_fields=["tempo_ms"])
