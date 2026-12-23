import pyvips
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage

pyvips.cache_set_max(0)

LIMITE_BYTES_FOTO = 5 * 1024 * 1024
LIMITE_PIXELS_FOTO = 16_000_000


def armazenamento_fotos():
    return FileSystemStorage(location=settings.DIRETORIO_FOTOS)


def normalizar_foto(arquivo) -> bytes:
    if arquivo.size > LIMITE_BYTES_FOTO:
        raise ValueError("Envie uma foto de até 5 MB.")
    dados = arquivo.read(LIMITE_BYTES_FOTO + 1)
    if len(dados) > LIMITE_BYTES_FOTO:
        raise ValueError("Envie uma foto de até 5 MB.")
    try:
        origem = _ler_imagem(dados)
        if origem.width * origem.height > LIMITE_PIXELS_FOTO:
            raise ValueError("A foto deve ter no máximo 16 megapixels.")
        if origem.get_typeof("n-pages") and origem.get("n-pages") != 1:
            raise ValueError("Envie uma imagem estática, sem animação.")
        imagem = origem.autorot().colourspace("srgb")
        return _reduzir(imagem, 2048).webpsave_buffer(Q=85, effort=4, keep=0)
    except pyvips.Error as erro:
        raise ValueError("Envie uma foto JPEG, PNG ou WebP válida.") from erro


def _ler_imagem(dados):
    # Seleção explícita evita que o leitor tente interpretar SVG, PDF ou TIFF.
    if dados.startswith(b"\xff\xd8"):
        return pyvips.Image.jpegload_buffer(dados, fail_on="error")
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        if b"acTL" in dados:
            raise ValueError("Envie uma imagem estática, sem animação.")
        return pyvips.Image.pngload_buffer(dados, fail_on="error")
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return pyvips.Image.webpload_buffer(dados, fail_on="error")
    raise ValueError("Envie uma foto JPEG, PNG ou WebP válida.")


def _reduzir(imagem, limite):
    fator = limite / max(imagem.width, imagem.height)
    return imagem.resize(fator) if fator < 1 else imagem


def arte_jpeg(dados):
    imagem = pyvips.Image.webpload_buffer(dados)
    fator = min(1200 / imagem.width, 1500 / imagem.height)
    if fator < 1:
        imagem = imagem.resize(fator)
    if imagem.hasalpha():
        imagem = imagem.flatten(background=[255, 255, 255])
    return imagem.jpegsave_buffer(Q=86, optimize_coding=True, keep=0)


def criar_miniatura(armazenamento, chave, dados):
    destino = "miniaturas/" + chave
    if armazenamento.exists(destino):
        return
    original = pyvips.Image.webpload_buffer(dados)
    miniatura = _reduzir(original, 480).webpsave_buffer(Q=76, keep=0)
    armazenamento.save(destino, ContentFile(miniatura))
