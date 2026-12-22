import smtplib
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from unidades.models import Unidade

from .models import Campanha, Envio, Inscricao
from .servicos import email_pronto, enfileirar, link, publico


def entregar(inscricao, assunto, texto):
    carta = EmailMessage(
        assunto, texto, settings.MARKETING_REMETENTE, [inscricao.destino]
    )
    try:
        return "enviado" if carta.send() else "falha"
    except (OSError, smtplib.SMTPException, ValueError):
        return "falha"


def confirmar_endereco(inscricao):
    fila = Inscricao.objetos.por_unidade(inscricao.unidade).filter(
        pk=inscricao.pk, versao=inscricao.versao
    )
    if not fila.filter(confirmacao="pendente", revogada_em=None).update(
        confirmacao="enviando"
    ):
        return
    texto = (
        f"Você pediu para receber ofertas de {inscricao.unidade.nome}.\n\n"
        f"Confirme seu cadastro em até 24 horas\n{link(inscricao, 'confirmar')}\n\n"
        "Se você não pediu o cadastro, ignore esta mensagem."
    )
    estado = entregar(inscricao, "Belô Café | Confirme seu e-mail", texto)
    fila.update(confirmacao=estado)


def texto_campanha(envio):
    campanha = envio.campanha
    beneficio = ""
    if campanha.frete_gratis or campanha.percentual:
        oferta = (
            "frete grátis"
            if campanha.frete_gratis
            else f"{campanha.percentual}% de desconto nos produtos"
        )
        beneficio = (
            f"\n\nSeu cupom para {oferta} é {envio.codigo}. "
            "Use uma vez com o telefone cadastrado enquanto a campanha estiver ativa. "
            "Descontos percentuais não se somam."
        )
    return (
        f"{campanha.mensagem}{beneficio}\n\n"
        "Ver o cardápio\n"
        f"{settings.ORIGEM_SITE_PUBLICO.rstrip('/')}/{envio.unidade.slug}\n\n"
        f"Você autorizou ofertas de {envio.unidade.nome}.\n"
        f"Cancelar inscrição\n{link(envio.inscricao, 'sair')}"
    )


def enviar_campanha(envio):
    unidade = envio.unidade
    registro = Envio.objetos.por_unidade(unidade).filter(pk=envio.pk)
    # Reservar antes do SMTP evita repetir a mensagem se o worker for interrompido.
    if not registro.filter(estado="pendente").update(
        estado="enviando", atualizado_em=timezone.now()
    ):
        return
    autorizado = (
        publico(unidade, envio.campanha.segmento)
        .filter(pk=envio.inscricao_id, versao=envio.versao)
        .exists()
    )
    if (
        not autorizado
        or not Campanha.objetos.por_unidade(unidade)
        .filter(pk=envio.campanha_id, ativa=True)
        .exists()
    ):
        registro.update(estado="cancelado")
        return
    estado = entregar(envio.inscricao, envio.campanha.assunto, texto_campanha(envio))
    registro.update(
        estado=estado, enviado_em=timezone.now() if estado == "enviado" else None
    )


def processar_unidade(unidade):
    inscricoes = Inscricao.objetos.por_unidade(unidade)
    historico = Envio.objetos.por_unidade(unidade).values("inscricao_id")
    inscricoes.exclude(pk__in=historico).filter(
        canal="email",
        confirmada_em=None,
        solicitada_em__lt=timezone.now() - timedelta(days=1),
    ).delete()
    for inscricao in inscricoes.filter(
        confirmacao="pendente",
        confirmada_em=None,
        solicitada_em__gte=timezone.now() - timedelta(days=1),
    ).order_by("id")[:1]:
        confirmar_endereco(inscricao)
        return
    with transaction.atomic():
        campanhas = Campanha.objetos.por_unidade(unidade).select_for_update()
        for campanha in campanhas.filter(ativa=True, segmento="aniversario"):
            enfileirar(campanha)
    fila = Envio.objetos.por_unidade(unidade)
    fila.filter(
        estado="enviando", atualizado_em__lt=timezone.now() - timedelta(minutes=10)
    ).update(estado="incerto")
    for envio in (
        fila.filter(estado="pendente")
        .select_related("campanha", "inscricao", "unidade")
        .order_by("id")[:1]
    ):
        enviar_campanha(envio)


@shared_task(ignore_result=True)
def processar_marketing():
    if email_pronto():
        for unidade in Unidade.objects.filter(ativo=True):
            processar_unidade(unidade)
