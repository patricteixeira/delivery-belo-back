from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone

from unidades.models import Unidade

from .models import Campanha, Envio, Inscricao, Remetente
from .remetentes import configuracao, email_pronto, enviar_mensagem, processar_teste
from .servicos import enfileirar, link, publico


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
    carta = EmailMessage(
        "Belô Café | Confirme seu e-mail", texto, to=[inscricao.destino]
    )
    estado = enviar_mensagem(configuracao(inscricao.unidade), carta)
    fila.update(confirmacao=estado)


def montar_carta(unidade, dados, destino, envio=None):
    origem = settings.ORIGEM_SITE_PUBLICO.rstrip("/")
    cardapio = f"{origem}/{unidade.slug}"
    url = dados.get("link_destino") or cardapio
    botao = dados.get("botao") or (
        "Ver oferta" if dados.get("link_destino") else "Ver o cardápio"
    )
    arte = dados.get("arte")
    imagem = (
        f"{origem}/api/unidades/{unidade.slug}/marketing/artes/{arte}/" if arte else ""
    )
    oferta = ""
    if dados.get("frete_gratis") or dados.get("percentual"):
        vantagem = (
            "frete grátis"
            if dados.get("frete_gratis")
            else f"{dados['percentual']}% de desconto nos produtos"
        )
        codigo = envio.codigo if envio else "EXEMPLO (sem valor)"
        oferta = (
            f"Seu cupom para {vantagem}\n{codigo}\n"
            "Use uma vez com o telefone cadastrado enquanto a campanha "
            "estiver ativa. Descontos percentuais não se somam."
        )
    sair = link(envio.inscricao, "sair") if envio else ""
    partes = [dados["mensagem"], oferta]
    if url != cardapio:
        partes.append(f"{botao}\n{url}")
    partes.append(f"Ver o cardápio\n{cardapio}")
    partes.append(
        f"Você autorizou ofertas de {unidade.nome}.\nCancelar inscrição\n{sair}"
        if sair
        else "Prévia da equipe. Nenhum cliente recebeu esta mensagem."
    )
    carta = EmailMultiAlternatives(
        ("" if envio else "[TESTE] ") + dados["assunto"],
        "\n\n".join(filter(None, partes)),
        to=[destino],
    )
    carta.attach_alternative(
        render_to_string(
            "marketing/campanha.html",
            {
                "assunto": dados["assunto"],
                "mensagem": dados["mensagem"],
                "imagem": imagem,
                "oferta": oferta,
                "destino": url,
                "botao": botao,
                "sair": sair,
                "cardapio": cardapio,
                "loja": unidade.nome,
                "teste": not envio,
            },
        ),
        "text/html",
    )
    return carta


def processar_previa(unidade):
    fila = Remetente.objetos.por_unidade(unidade)
    registro = fila.filter(estado_previa="pendente").first()
    if not registro:
        return
    tentativa = fila.filter(pk=registro.pk, previa_em=registro.previa_em)
    if not tentativa.filter(estado_previa="pendente").update(estado_previa="enviando"):
        return
    config = configuracao(unidade)
    estado = "falha"
    if config:
        carta = montar_carta(unidade, registro.previa, config["email"])
        estado = enviar_mensagem(config, carta)
    tentativa.filter(estado_previa="enviando").update(estado_previa=estado, previa={})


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
    carta = montar_carta(unidade, vars(envio.campanha), envio.inscricao.destino, envio)
    estado = enviar_mensagem(configuracao(unidade), carta)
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
        fila.filter(
            Q(campanha__agendada_para__isnull=True)
            | Q(campanha__agendada_para__lte=timezone.now()),
            estado="pendente",
        )
        .select_related("campanha", "inscricao", "unidade")
        .order_by("id")[:1]
    ):
        enviar_campanha(envio)


@shared_task(ignore_result=True)
def expirar_visitas():
    from .visitas import PRAZO, PermissaoVisitas

    for unidade in Unidade.objects.all():
        PermissaoVisitas.objetos.por_unidade(unidade).filter(
            criado_em__lte=timezone.now() - PRAZO
        ).delete()


@shared_task(ignore_result=True)
def processar_marketing():
    if settings.MARKETING_SOMENTE_META:
        return
    for unidade in Unidade.objects.filter(ativo=True):
        processar_teste(unidade)
        if email_pronto(unidade):
            processar_previa(unidade)
            processar_unidade(unidade)
