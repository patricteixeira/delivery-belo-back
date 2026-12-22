from io import BytesIO
from uuid import uuid4

from django.core.files.base import ContentFile
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from PIL import Image
from rest_framework.exceptions import ValidationError

from cardapio.fotos import armazenamento_fotos, normalizar_foto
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
    with Image.open(BytesIO(imagem)) as foto:
        foto.thumbnail((1200, 1500))
        fundo = Image.new("RGB", foto.size, "white")
        fundo.paste(foto, mask=foto.getchannel("A") if "A" in foto.getbands() else None)
        saida = BytesIO()
        fundo.save(saida, "JPEG", quality=86, optimize=True)
    arte = uuid4()
    armazenamento_fotos().save(caminho(unidade, arte), ContentFile(saida.getvalue()))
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
