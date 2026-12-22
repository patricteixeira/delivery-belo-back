import re
from datetime import datetime
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from cardapio.fotos import armazenamento_fotos
from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade, VinculoUsuarioUnidade
from unidades.permissoes import AcessoUnidadeAdministrativa
from unidades.servicos import PAPEIS_GESTAO_UNIDADE, PAPEIS_MARKETING_UNIDADE

from .artes import caminho, guardar_arte
from .models import Campanha, Envio, Rascunho
from .remetentes import PROVEDORES, configurar, email_pronto, pedir_previa, resumo
from .servicos import (
    ACEITE_WHATSAPP,
    DIAS,
    ativas,
    criar,
    inscrever,
    preferencia,
    publico,
)


class Cadastro(serializers.Serializer):
    nome = serializers.CharField(max_length=100)
    telefone = serializers.CharField(max_length=24)
    email = serializers.EmailField(max_length=254)
    aniversario = serializers.RegexField(
        r"^\d\d/\d\d$", required=False, allow_blank=True
    )
    consentimento = serializers.BooleanField()

    def validate_consentimento(self, valor):
        if not valor:
            raise serializers.ValidationError("Autorize o recebimento de ofertas.")
        return valor

    def validate_telefone(self, valor):
        digitos = re.sub(r"[+()\s-]", "", valor)
        if len(digitos) in (10, 11):
            digitos = "55" + digitos
        if not re.fullmatch(r"55[1-9][0-9]{9,10}", digitos):
            raise serializers.ValidationError("Informe o DDD e o telefone.")
        return "+" + digitos

    def validate_aniversario(self, valor):
        try:
            if valor:
                datetime.strptime(valor + "/2000", "%d/%m/%Y")
        except ValueError as erro:
            raise serializers.ValidationError("Confira o dia e o mês.") from erro
        return valor


SEGMENTOS = ["todos", "recentes", "novos", *DIAS, "aniversario"]


class Publicacao(serializers.Serializer):
    link_destino = serializers.URLField(
        max_length=500, required=False, allow_blank=True
    )
    arte = serializers.UUIDField(required=False, allow_null=True)
    assunto = serializers.RegexField(r"^[^\r\n]+$", max_length=120)
    mensagem = serializers.CharField(max_length=1600)

    def validate(self, dados):
        if dados.get("arte") and not armazenamento_fotos().exists(
            caminho(self.context["unidade"], dados["arte"])
        ):
            raise serializers.ValidationError({"arte": "Imagem inválida."})
        if dados.get("link_destino"):
            url = urlsplit(dados["link_destino"])
            if url.scheme != "https" or url.username is not None:
                raise serializers.ValidationError(
                    {"link_destino": "Use um endereço HTTPS."}
                )
        return dados


class Conteudo(Publicacao):
    segmento = serializers.ChoiceField(choices=SEGMENTOS)
    botao = serializers.CharField(max_length=55, required=False, allow_blank=True)
    percentual = serializers.IntegerField(min_value=1, max_value=99, required=False)
    frete_gratis = serializers.BooleanField(default=False)

    def validate(self, dados):
        super().validate(dados)
        if not self.partial and dados.get("botao") and not dados.get("link_destino"):
            raise serializers.ValidationError(
                {"link_destino": "Informe o endereço do botão."}
            )
        if dados.get("frete_gratis") and dados.get("percentual"):
            raise serializers.ValidationError("Escolha apenas um benefício.")
        return dados


class ConteudoMeta(Publicacao):
    canal_meta = serializers.ChoiceField(
        choices=["instagram", "facebook", "ambos", "whatsapp"]
    )
    fase = serializers.ChoiceField(choices=["rascunho", "pronta"])
    mensagem = serializers.CharField(max_length=1600, required=False, allow_blank=True)

    def validate(self, dados):
        if dados["fase"] == "pronta" and not dados.get("mensagem"):
            raise serializers.ValidationError(
                {"mensagem": "Escreva o texto da campanha."}
            )
        return super().validate(dados)


def rascunhos(unidade):
    lista = Rascunho.objetos.por_unidade(unidade)
    return (
        lista.filter(conteudo__has_key="canal_meta")
        if settings.MARKETING_SOMENTE_META
        else lista.exclude(conteudo__has_key="canal_meta")
    )


class NovaCampanha(Conteudo):
    chave = serializers.UUIDField()
    total_revisado = serializers.IntegerField(min_value=0)
    agendada_para = serializers.DateTimeField(required=False, allow_null=True)


class RemetenteIndisponivel(APIException):
    status_code = 503
    default_detail = "O envio de e-mail ainda não foi configurado."


@method_decorator(csrf_protect, name="dispatch")
class NovidadesView(APIView):
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "cliente"

    def get(self, request, slug_unidade, acao=None):
        unidade = get_object_or_404(Unidade, slug=slug_unidade, ativo=True)
        return Response(
            {
                "nome": unidade.nome,
                "somente_meta": settings.MARKETING_SOMENTE_META,
                "email_pronto": email_pronto(unidade),
                "whatsapp": unidade.numero_whatsapp,
                "aceite": ACEITE_WHATSAPP,
            }
        )

    def post(self, request, slug_unidade, acao=None):
        unidade = get_object_or_404(Unidade, slug=slug_unidade, ativo=True)
        if acao:
            if not isinstance(request.data, dict):
                raise serializers.ValidationError("Informe o código.")
            token = serializers.CharField(max_length=300).run_validation(
                request.data.get("token")
            )
            preferencia(unidade, acao, token)
            return Response({"ok": True})
        if not email_pronto(unidade):
            raise RemetenteIndisponivel
        entrada = Cadastro(data=request.data)
        entrada.is_valid(raise_exception=True)
        inscrever(unidade, entrada.validated_data)
        return Response({"ok": True}, status=202)


def resultados(unidade):
    campanhas = (
        Campanha.objetos.por_unidade(unidade)
        .order_by("-id")
        .annotate(
            enviados=Count("envios", filter=Q(envios__estado="enviado")),
            falhas=Count("envios", filter=Q(envios__estado="falha")),
            incertos=Count("envios", filter=Q(envios__estado="incerto")),
            cancelados=Count("envios", filter=Q(envios__estado="cancelado")),
            pendentes=Count(
                "envios", filter=Q(envios__estado__in=["pendente", "enviando"])
            ),
        )
        .values(
            "id",
            "assunto",
            "mensagem",
            "arte",
            "botao",
            "link_destino",
            "agendada_para",
            "segmento",
            "ativa",
            "criado_em",
            "percentual",
            "frete_gratis",
            "enviados",
            "pendentes",
            "cancelados",
            "falhas",
            "incertos",
        )
    )
    codigos = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            estado=EstadoPedido.CONCLUIDO, cupom_codigo_snapshot__startswith="BELO-"
        )
        .values("cupom_codigo_snapshot")
    )
    usados = (
        Envio.objetos.por_unidade(unidade)
        .filter(codigo__in=codigos)
        .values("campanha_id")
        .annotate(total=Count("pk"))
    )
    contagem = {item["campanha_id"]: item["total"] for item in usados}
    return [{**item, "resgates": contagem.get(item["id"], 0)} for item in campanhas]


class DadosRemetente(serializers.Serializer):
    acao = serializers.ChoiceField(choices=["testar", "ativar", "desconectar"])
    provedor = serializers.ChoiceField(choices=list(PROVEDORES), required=False)
    email = serializers.EmailField(max_length=254, required=False)
    usuario = serializers.RegexField(r"^[!-~]+$", max_length=254, required=False)
    segredo = serializers.RegexField(
        r"^[!-~]+$",
        max_length=512,
        write_only=True,
        trim_whitespace=False,
        required=False,
    )
    codigo = serializers.RegexField(r"^[0-9]{8}$", required=False)

    def validate(self, dados):
        campos = {
            "ativar": {"codigo"},
            "desconectar": set(),
            "testar": {"provedor", "email", "segredo"},
        }[dados["acao"]]
        if dados["acao"] == "testar" and dados.get("provedor") != "sendgrid":
            campos.add("usuario")
        if set(self.initial_data) != campos | {"acao"} or not campos.issubset(dados):
            raise serializers.ValidationError("Confira os dados do remetente.")
        return dados


class AdministracaoMarketingView(APIView):
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_MARKETING_UNIDADE
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "marketing"


@method_decorator(sensitive_post_parameters("segredo", "codigo"), name="dispatch")
class RemetenteView(AdministracaoMarketingView):
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def post(self, request, **kwargs):
        if settings.MARKETING_SOMENTE_META:
            raise RemetenteIndisponivel
        entrada = DadosRemetente(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        status = 202 if dados["acao"] == "testar" else 200
        return Response(
            configurar(request.unidade_administrativa, dados), status=status
        )


class ArtesView(AdministracaoMarketingView):
    def post(self, request, **kwargs):
        arte = guardar_arte(
            request.unidade_administrativa, request.FILES.get("arquivo")
        )
        return Response({"arte": arte}, status=201)


class PreviaView(AdministracaoMarketingView):
    def post(self, request, **kwargs):
        unidade = request.unidade_administrativa
        if not email_pronto(unidade):
            raise RemetenteIndisponivel
        entrada = Conteudo(data=request.data, context={"unidade": unidade})
        entrada.is_valid(raise_exception=True)
        pedir_previa(unidade, dict(entrada.data))
        return Response({"estado": "pendente"}, status=202)


class RascunhosView(AdministracaoMarketingView):
    def post(self, request, chave=None, **kwargs):
        unidade = request.unidade_administrativa
        formato = ConteudoMeta if settings.MARKETING_SOMENTE_META else Conteudo
        entrada = formato(
            data=request.data,
            partial=not settings.MARKETING_SOMENTE_META,
            context={"unidade": unidade},
        )
        entrada.is_valid(raise_exception=True)
        conteudo = entrada.validated_data
        if conteudo.get("arte"):
            conteudo["arte"] = str(conteudo["arte"])
        if not (conteudo.get("assunto") or conteudo.get("mensagem")):
            raise serializers.ValidationError(
                {"assunto": "Escreva o assunto ou a mensagem."}
            )
        lista = rascunhos(unidade)
        item = (
            get_object_or_404(lista, pk=chave) if chave else Rascunho(unidade=unidade)
        )
        item.conteudo = conteudo
        item.save()
        return Response({"id": item.pk}, status=200 if chave else 201)

    def delete(self, request, chave=None, **kwargs):
        lista = rascunhos(request.unidade_administrativa)
        get_object_or_404(lista, pk=chave).delete()
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class PainelMarketingView(APIView):
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_MARKETING_UNIDADE

    def get(self, request, **_kwargs):
        unidade = request.unidade_administrativa
        pode_configurar = VinculoUsuarioUnidade.objects.filter(
            usuario=request.user,
            unidade=unidade,
            ativo=True,
            papel__in=PAPEIS_GESTAO_UNIDADE,
        ).exists()
        remetente = (
            {"ativo": "", "configuravel": False, "previa": ""}
            if settings.MARKETING_SOMENTE_META
            else resumo(unidade)
        )
        if not pode_configurar:
            remetente = {
                "configuravel": False,
                "ativo": remetente["ativo"],
                "previa": remetente["previa"],
            }
        contatos = (
            ativas(unidade)
            .order_by("-confirmada_em")
            .values("nome", "canal", "destino", "confirmada_em")
        )
        return Response(
            {
                "somente_meta": settings.MARKETING_SOMENTE_META,
                "contatos": [] if settings.MARKETING_SOMENTE_META else list(contatos),
                "remetente": remetente,
                "rascunhos": [
                    {
                        **item.conteudo,
                        "id": item.pk,
                        "atualizado_em": item.atualizado_em,
                    }
                    for item in rascunhos(unidade).order_by("-atualizado_em")
                ],
                "email_pronto": email_pronto(unidade),
                "publicos": {}
                if settings.MARKETING_SOMENTE_META
                else {
                    segmento: publico(unidade, segmento).count()
                    for segmento in SEGMENTOS
                },
                "campanhas": []
                if settings.MARKETING_SOMENTE_META
                else resultados(unidade),
            }
        )

    def post(self, request, campanha_id=None, **_kwargs):
        unidade = request.unidade_administrativa
        if campanha_id is not None:
            campanha = get_object_or_404(
                Campanha.objetos.por_unidade(unidade), pk=campanha_id
            )
            campanha.ativa = False
            campanha.save(update_fields=["ativa"])
            Envio.objetos.por_unidade(unidade).filter(
                campanha=campanha, estado="pendente"
            ).update(estado="cancelado")
            return Response({"id": campanha.pk})
        if not email_pronto(unidade):
            raise RemetenteIndisponivel
        entrada = NovaCampanha(data=request.data, context={"unidade": unidade})
        entrada.is_valid(raise_exception=True)
        campanha, nova = criar(unidade, entrada.validated_data)
        return Response({"id": campanha.pk}, status=201 if nova else 200)
