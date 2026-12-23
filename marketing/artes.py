from uuid import uuid4

from django.core.files.base import ContentFile
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from rest_framework.exceptions import ValidationError

from cardapio.fotos import armazenamento_fotos, arte_jpeg, normalizar_foto
from unidades.models import Unidade


def caminho(unidade, arte):
    return f"marketing/{unidade.pk}/{arte}.jpg"


def guardar_arte(unidade, arquivo):
    if not arquivo:
        raise ValidationError({"arquivo": "Escolha uma imagem."})
    try:
        imagem = normalizar_foto(arquivo)
    except ValueError as erro:
        raise ValidationError({"arquivo": str(erro)}) from erro
    # E-mail precisa de um formato compatível também com leitores antigos.
    arte = uuid4()
    armazenamento_fotos().save(caminho(unidade, arte), ContentFile(arte_jpeg(imagem)))
    return str(arte)


@require_GET
def arte_publica(request, slug_unidade, arte):
    unidade = get_object_or_404(Unidade, slug=slug_unidade, ativo=True)
    try:
        arquivo = armazenamento_fotos().open(caminho(unidade, arte), "rb")
    except FileNotFoundError as erro:
        raise Http404 from erro
    resposta = FileResponse(arquivo, content_type="image/jpeg")
    resposta["Cache-Control"] = "public, max-age=86400"
    resposta["X-Content-Type-Options"] = "nosniff"
    return resposta
