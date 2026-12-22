import json
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.exceptions import Throttled, ValidationError

from .models import Remetente

# A interface nunca escolhe um endereço de servidor ou uma porta.
PROVEDORES = {
    "brevo": ("Brevo", "smtp-relay.brevo.com"),
    "sendgrid": ("Twilio SendGrid", "smtp.sendgrid.net"),
    "ses_sp": ("Amazon SES · São Paulo", "email-smtp.sa-east-1.amazonaws.com"),
    "ses_virginia": ("Amazon SES · Virgínia", "email-smtp.us-east-1.amazonaws.com"),
}
VALIDADE = timedelta(minutes=15)


def cifra():
    if not settings.MARKETING_CHAVE:
        return None
    try:
        return Fernet(settings.MARKETING_CHAVE)
    except (TypeError, ValueError):
        return None


def abrir(unidade, pacote):
    chave = cifra()
    if not pacote or not chave:
        return None
    try:
        dados = json.loads(chave.decrypt(pacote.encode()))
        if dados["unidade"] == unidade.pk and dados["provedor"] in PROVEDORES:
            return dados
    except (InvalidToken, ValueError, KeyError, TypeError):
        return None
    return None


def fixo():
    return bool(
        settings.MARKETING_REMETENTE
        and (
            settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
            or (
                settings.EMAIL_HOST
                and settings.EMAIL_HOST_USER
                and settings.EMAIL_HOST_PASSWORD
            )
        )
    )


def consultar(unidade):
    return Remetente.objetos.por_unidade(unidade).first()


def configuracao(unidade):
    if settings.MARKETING_SOMENTE_META:
        return None
    registro = consultar(unidade)
    if registro and registro.ativo:
        return abrir(unidade, registro.ativo)
    if fixo():
        return {"email": settings.MARKETING_REMETENTE, "provedor": "servidor"}
    return None


def email_pronto(unidade):
    return bool(configuracao(unidade))


def resumo(unidade):
    registro = consultar(unidade)
    config = configuracao(unidade)
    teste = abrir(unidade, registro.pendente) if registro else None
    estado = registro.estado if registro else ""
    if teste and registro.solicitado_em + VALIDADE <= timezone.now():
        estado = "expirado"
    return {
        "configuravel": bool(cifra()) and not fixo(),
        "provedores": {chave: dados[0] for chave, dados in PROVEDORES.items()},
        "ativo": config["email"] if config else "",
        "provedor": config["provedor"] if config else "",
        "estado": estado,
        "pendente": teste["email"] if teste else "",
        "previa": registro.estado_previa if registro else "",
    }


def enviar_mensagem(config, carta):
    if not config:
        return "falha"
    carta.from_email = config["email"]
    if config["provedor"] != "servidor":
        carta.connection = EmailBackend(
            host=PROVEDORES[config["provedor"]][1],
            port=587,
            username=config["usuario"],
            password=config["segredo"],
            use_tls=True,
            use_ssl=False,
            timeout=8,
        )
    try:
        return "enviado" if carta.send() else "falha"
    except (OSError, ValueError, RuntimeError):
        # A resposta SMTP pode incluir dados da conexão.
        return "falha"


def assinatura(pacote, codigo):
    return salted_hmac(
        "marketing.remetente", pacote + codigo, algorithm="sha256"
    ).hexdigest()


def limitar(anterior, segundos):
    if anterior:
        restante = (
            anterior + timedelta(seconds=segundos) - timezone.now()
        ).total_seconds()
        if restante > 0:
            raise Throttled(wait=restante)


def confirmar(registro, codigo):
    if (
        registro.estado != "enviado"
        or not registro.pendente
        or registro.solicitado_em + VALIDADE <= timezone.now()
        or not registro.prova
        or not abrir(registro.unidade, registro.pendente)
    ):
        raise ValidationError({"codigo": "Solicite outro código."})
    correto = constant_time_compare(
        registro.prova, assinatura(registro.pendente, codigo)
    )
    if correto:
        registro.ativo = registro.pendente
        registro.estado = ""
        registro.previa = {}
        registro.estado_previa = ""
    else:
        registro.tentativas += 1
        if registro.tentativas >= 5:
            registro.estado = "expirado"
    if correto or registro.estado == "expirado":
        registro.pendente = registro.prova = ""
    registro.save()
    return {"confirmado": correto}


@transaction.atomic
def configurar(unidade, dados):
    chave = cifra()
    if not chave or fixo():
        raise ValidationError({"provedor": "Configuração indisponível."})
    registro, _ = (
        Remetente.objetos.por_unidade(unidade)
        .select_for_update()
        .get_or_create(unidade=unidade)
    )
    acao = dados.pop("acao")
    if acao == "ativar":
        return confirmar(registro, dados["codigo"])
    if acao == "testar":
        limitar(registro.solicitado_em, 60)
        if dados["provedor"] == "sendgrid":
            dados["usuario"] = "apikey"
        registro.pendente = chave.encrypt(
            json.dumps({"unidade": unidade.pk, **dados}).encode()
        ).decode()
        registro.solicitado_em = timezone.now()
        registro.tentativas = 0
        registro.prova = ""
        registro.estado = "pendente"
    else:
        registro.ativo = registro.pendente = registro.estado = registro.prova = ""
        registro.previa = {}
        registro.estado_previa = ""
    registro.save()
    return {"estado": registro.estado}


@transaction.atomic
def pedir_previa(unidade, dados):
    registro, _ = (
        Remetente.objetos.por_unidade(unidade)
        .select_for_update()
        .get_or_create(unidade=unidade)
    )
    limitar(registro.previa_em, 30)
    registro.previa = dados
    registro.previa_em = timezone.now()
    registro.estado_previa = "pendente"
    registro.save(
        update_fields=["previa", "previa_em", "estado_previa", "atualizado_em"]
    )


def processar_teste(unidade):
    lista = Remetente.objetos.por_unidade(unidade).exclude(pendente="")
    lista.filter(solicitado_em__lte=timezone.now() - VALIDADE).update(
        estado="expirado", pendente="", prova=""
    )
    registro = lista.filter(estado="pendente").first()
    if not registro:
        return
    tentativa = lista.filter(pk=registro.pk, pendente=registro.pendente)
    if not tentativa.filter(estado="pendente").update(estado="enviando"):
        return
    config = abrir(unidade, registro.pendente)
    codigo = f"{secrets.randbelow(100000000):08d}"
    estado = "falha"
    if config:
        carta = EmailMessage(
            "Belô Café | Confirme o remetente",
            f"Use o código {codigo} no painel de Marketing de {unidade.nome}.\n"
            "O código vale por 15 minutos. Se não pediu, ignore este e-mail.",
            to=[config["email"]],
        )
        estado = enviar_mensagem(config, carta)
    if estado == "enviado":
        tentativa.update(estado=estado, prova=assinatura(registro.pendente, codigo))
    else:
        tentativa.update(estado="falha", pendente="", prova="")
