import re
from datetime import datetime

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade
from unidades.permissoes import AcessoUnidadeAdministrativa
from unidades.servicos import PAPEIS_MARKETING_UNIDADE

from .models import Campanha, Envio
from .servicos import (
    ACEITE_WHATSAPP,
    DIAS,
    ativas,
    criar,
    email_pronto,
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


class NovaCampanha(serializers.Serializer):
    chave = serializers.UUIDField()
    total_revisado = serializers.IntegerField(min_value=0)
    segmento = serializers.ChoiceField(choices=["todos", *DIAS, "aniversario"])
    assunto = serializers.RegexField(r"^[^\r\n]+$", max_length=120)
    mensagem = serializers.CharField(max_length=1600)
    percentual = serializers.IntegerField(min_value=1, max_value=99, required=False)
    frete_gratis = serializers.BooleanField(default=False)

    def validate(self, dados):
        if dados["frete_gratis"] and dados.get("percentual"):
            raise serializers.ValidationError("Escolha apenas um benefício.")
        return dados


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
                "email_pronto": email_pronto(),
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
        if not email_pronto():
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


class PainelMarketingView(APIView):
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_MARKETING_UNIDADE

    def get(self, request, **_kwargs):
        unidade = request.unidade_administrativa
        contatos = (
            ativas(unidade)
            .order_by("-confirmada_em")
            .values("nome", "canal", "destino", "confirmada_em")
        )
        return Response(
            {
                "contatos": list(contatos),
                "email_pronto": email_pronto(),
                "publicos": {
                    segmento: publico(unidade, segmento).count()
                    for segmento in ("todos", *DIAS, "aniversario")
                },
                "campanhas": resultados(unidade),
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
        if not email_pronto():
            raise RemetenteIndisponivel
        entrada = NovaCampanha(data=request.data)
        entrada.is_valid(raise_exception=True)
        campanha, nova = criar(unidade, entrada.validated_data)
        return Response({"id": campanha.pk}, status=201 if nova else 200)
