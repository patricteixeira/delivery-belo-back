from io import BytesIO

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from PIL import Image, ImageOps, UnidentifiedImageError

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
        with Image.open(BytesIO(dados), formats=("JPEG", "PNG", "WEBP")) as origem:
            if origem.width * origem.height > LIMITE_PIXELS_FOTO:
                raise ValueError("A foto deve ter no máximo 16 megapixels.")
            if getattr(origem, "n_frames", 1) != 1:
                raise ValueError("Envie uma imagem estática, sem animação.")
            origem.load()
            with ImageOps.exif_transpose(origem) as orientada:
                orientada.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                with orientada.convert(
                    "RGBA" if "A" in orientada.getbands() else "RGB"
                ) as imagem:
                    imagem.info.clear()
                    saida = BytesIO()
                    imagem.save(saida, "WEBP", quality=85, method=4)
                    return saida.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as erro:
        raise ValueError("Envie uma foto JPEG, PNG ou WebP válida.") from erro
