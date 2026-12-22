import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.db import connection, transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import ValidationError

from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade

from .models import Campanha, Envio, Inscricao

DIAS = ("30", "60", "90")
ACEITE_WHATSAPP = "Quero receber ofertas da Belô pelo WhatsApp"


def hoje(unidade):
    return timezone.localdate(timezone=ZoneInfo(unidade.fuso_horario))


def ativas(unidade):
    return Inscricao.objetos.por_unidade(unidade).filter(
        confirmada_em__isnull=False, revogada_em__isnull=True
    )


def inscritos(unidade):
    compras = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            cliente_telefone=OuterRef("telefone"),
        )
        .exclude(estado__in=[EstadoPedido.CRIADO, EstadoPedido.CANCELADO])
        .order_by("-data_operacional")
    )
    return (
        ativas(unidade)
        .filter(canal="email")
        .annotate(ultima=Subquery(compras.values("data_operacional")[:1]))
    )


def publico(unidade, segmento):
    lista = inscritos(unidade)
    if segmento == "novos":
        return lista.filter(ultima__isnull=True)
    if segmento == "recentes":
        return lista.filter(ultima__gt=hoje(unidade) - timedelta(days=30))
    if segmento in DIAS:
        return lista.filter(ultima__lte=hoje(unidade) - timedelta(days=int(segmento)))
    if segmento == "aniversario":
        return lista.filter(aniversario=hoje(unidade).strftime("%d/%m"))
    return lista


@transaction.atomic
def inscrever(unidade, dados):
    agora = timezone.now()
    campos = {
        "nome": dados["nome"],
        "telefone": dados["telefone"],
        "aniversario": dados.get("aniversario", ""),
        "solicitada_em": agora,
        "confirmacao": "pendente",
        "consentimento": "ofertas-email-v1",
    }
    inscricao, nova = (
        Inscricao.objetos.por_unidade(unidade)
        .select_for_update()
        .get_or_create(
            unidade=unidade,
            canal="email",
            destino=dados["email"].lower(),
            defaults=campos,
        )
    )
    if nova or (inscricao.confirmada_em and not inscricao.revogada_em):
        return
    if (
        inscricao.solicitada_em > agora - timedelta(minutes=10)
        and not inscricao.revogada_em
    ):
        return
    for campo, valor in campos.items():
        setattr(inscricao, campo, valor)
    inscricao.versao = uuid.uuid4()
    inscricao.confirmada_em = inscricao.revogada_em = None
    inscricao.save()


def link(inscricao, acao):
    token = signing.dumps(str(inscricao.versao), salt="marketing." + acao)
    origem = settings.ORIGEM_SITE_PUBLICO.rstrip("/")
    return f"{origem}/{inscricao.unidade.slug}/novidades#{acao}={token}"


@transaction.atomic
def preferencia(unidade, acao, token):
    try:
        versao = signing.loads(
            token,
            salt="marketing." + acao,
            max_age=86400 if acao == "confirmar" else None,
        )
    except signing.BadSignature:
        versao = None
    consulta = (
        Inscricao.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(versao=versao, canal="email")
    )
    agora = timezone.now()
    if acao == "confirmar":
        alteradas = consulta.filter(
            confirmada_em=None,
            revogada_em=None,
            solicitada_em__gte=agora - timedelta(days=1),
        ).update(confirmada_em=agora)
    else:
        alteradas = consulta.filter(confirmada_em__isnull=False).update(
            revogada_em=agora
        )
    if not alteradas:
        raise ValidationError({"token": "Link inválido ou expirado."})


def registrar_whatsapp(unidade, contato, entrada):
    texto = entrada.texto.strip().casefold()
    aceitar = texto == ACEITE_WHATSAPP.casefold()
    if not aceitar and texto not in {"sair", "parar", "sair das ofertas"}:
        return None
    lista = Inscricao.objetos.por_unidade(unidade)
    filtro = {"unidade": unidade, "canal": "whatsapp", "destino": contato.numero_e164}
    momento = entrada.recebida_em
    if aceitar:
        anterior = lista.filter(**filtro).first()
        if not anterior or not anterior.revogada_em or anterior.revogada_em < momento:
            lista.update_or_create(
                **filtro,
                defaults={
                    "nome": entrada.primeiro_nome_perfil[:100],
                    "consentimento": "ofertas-whatsapp-v1",
                    "solicitada_em": momento,
                    "confirmada_em": momento,
                    "revogada_em": None,
                },
            )
        return "Ofertas da Belô ativadas. Para cancelar, envie SAIR."
    lista.filter(**filtro, revogada_em=None).update(revogada_em=momento)
    return "Ofertas pelo WhatsApp canceladas. Os avisos dos seus pedidos continuam."


def titular(telefone):
    return salted_hmac("marketing.cupom", telefone, algorithm="sha256").hexdigest()


def enfileirar(campanha):
    unidade = campanha.unidade
    ano = hoje(unidade).year
    envios = Envio.objetos.por_unidade(unidade)
    destinatarios = publico(unidade, campanha.segmento).exclude(
        pk__in=envios.filter(campanha=campanha, ano=ano).values("inscricao_id")
    )
    return envios.bulk_create(
        [
            Envio(
                unidade=unidade,
                campanha=campanha,
                inscricao=pessoa,
                versao=pessoa.versao,
                titular=titular(pessoa.telefone),
                ano=ano,
            )
            for pessoa in destinatarios
        ],
        batch_size=300,
    )


@transaction.atomic
def criar(unidade, dados):
    Unidade.objects.select_for_update().get(pk=unidade.pk)
    campanhas = Campanha.objetos.por_unidade(unidade)
    anterior = campanhas.filter(chave=dados["chave"]).first()
    if anterior:
        return anterior, False
    aniversario = dados["segmento"] == "aniversario"
    if aniversario and campanhas.filter(ativa=True, segmento="aniversario").exists():
        raise ValidationError(
            {"segmento": "Encerre a campanha de aniversário atual primeiro."}
        )
    if dados.get("agendada_para") and (
        aniversario or dados["agendada_para"] <= timezone.now()
    ):
        raise ValidationError(
            {"agendada_para": "Escolha uma data futura para uma campanha avulsa."}
        )
    total = dados.pop("total_revisado")
    campanha = campanhas.create(unidade=unidade, **dados)
    envios = enfileirar(campanha)
    if len(envios) != total:
        raise ValidationError({"total_revisado": "O público mudou. Revise a campanha."})
    if not envios and not aniversario:
        raise ValidationError({"segmento": "Nenhum cliente nesse público."})
    return campanha, True


def beneficio(unidade, codigo, telefone):
    consulta = (
        Envio.objetos.por_unidade(unidade)
        .select_related("campanha")
        .filter(
            codigo=codigo,
            estado="enviado",
            campanha__ativa=True,
            titular=titular(telefone),
            inscricao__unidade=unidade,
            campanha__unidade=unidade,
        )
    )
    if connection.in_atomic_block:
        consulta = consulta.select_for_update(of=("self",))
    envio = consulta.first()
    if not envio or not (envio.campanha.percentual or envio.campanha.frete_gratis):
        return None
    if (
        Pedido.objetos.por_unidade(unidade)
        .filter(cupom_codigo_snapshot=codigo)
        .exclude(estado=EstadoPedido.CANCELADO)
        .exists()
    ):
        return None
    return envio.campanha
