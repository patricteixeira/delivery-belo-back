import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder

from cardapio.models import Adicional, Categoria, GrupoAdicional, Produto
from pedidos.models import Pedido

from .models import EventoAuditoria

MODELOS = {
    "categorias": Categoria,
    "produtos": Produto,
    "grupos-adicionais": GrupoAdicional,
    "adicionais": Adicional,
    "pedidos": Pedido,
}
SEGREDOS = {"codigo_publico", "chave_checkout", "assinatura_checkout"}


def _dados(registro):
    return json.loads(
        json.dumps(
            {
                campo.name: getattr(registro, campo.attname)
                for campo in registro._meta.concrete_fields
                if campo.name not in SEGREDOS
            },
            cls=DjangoJSONEncoder,
        )
    )


def fotografar_recurso(unidade, recurso, recurso_id):
    if recurso == "pausa-cardapio":
        unidade.refresh_from_db(fields=["cardapio_pausado"])
        return {"cardapio_pausado": unidade.cardapio_pausado}
    if recurso in ("configuracao-entrega", "perfil-publico", "configuracao-producao"):
        unidade.refresh_from_db()
        return _dados(unidade)
    modelo = MODELOS.get(recurso)
    if modelo is None or recurso_id is None:
        return None
    registro = modelo.objetos.por_unidade(unidade).filter(pk=recurso_id).first()
    if registro is None:
        return None
    dados = _dados(registro)
    if modelo is Pedido:
        from pedidos.serializadores import ItemPedidoAdministrativoSerializer

        dados["itens"] = ItemPedidoAdministrativoSerializer(
            registro.itens.order_by("id"), many=True
        ).data
    if modelo is Produto:
        dados["grupos_adicionais"] = [
            fotografar_recurso(unidade, "grupos-adicionais", codigo)
            for codigo in GrupoAdicional.objetos.por_unidade(unidade)
            .filter(produto=registro)
            .order_by("id")
            .values_list("id", flat=True)
        ]
    if modelo is GrupoAdicional:
        dados["adicionais"] = [
            _dados(item)
            for item in Adicional.objetos.por_unidade(unidade)
            .filter(grupo=registro)
            .order_by("id")
        ]
    return dados


def registrar_evento(
    *, unidade, usuario, acao, recurso, recurso_id, caminho, antes, depois
):
    return EventoAuditoria.objetos.por_unidade(unidade).create(
        unidade=unidade,
        usuario=usuario,
        ator=usuario.username,
        acao=acao,
        recurso=recurso,
        recurso_id=recurso_id,
        caminho=caminho,
        antes=antes,
        depois=depois,
    )


def consultar_eventos(*, unidade, pagina=1, ator="", acao="", inicio=None, fim=None):
    registros = EventoAuditoria.objetos.por_unidade(unidade)
    if ator:
        registros = registros.filter(ator=ator)
    if acao:
        registros = registros.filter(acao=acao)
    fuso = ZoneInfo(unidade.fuso_horario)
    if inicio:
        registros = registros.filter(
            criado_em__gte=datetime.combine(inicio, time.min, tzinfo=fuso)
        )
    if fim:
        registros = registros.filter(
            criado_em__lt=datetime.combine(
                fim + timedelta(days=1), time.min, tzinfo=fuso
            )
        )
    return Paginator(registros, 25).page(pagina)
