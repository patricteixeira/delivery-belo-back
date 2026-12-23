import struct
import zlib
from pathlib import Path
from unittest.mock import patch

import pytest
import pyvips
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from cardapio.models import Categoria, Produto
from unidades.models import PapelUsuarioUnidade, Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db


def foto(formato="PNG"):
    dados = pyvips.Image.black(16, 12, bands=3).write_to_buffer(
        "." + formato.lower().replace("jpeg", "jpg")
    )
    return SimpleUploadedFile("foto.png", dados, "image/png")


def ler_webp(dados):
    assert dados[:4] == b"RIFF"
    assert dados[8:12] == b"WEBP"
    assert b"EXIF" not in dados
    return pyvips.Image.webpload_buffer(dados)


@pytest.fixture
def contexto(settings, tmp_path):
    settings.DIRETORIO_FOTOS = tmp_path
    unidade = Unidade.objects.create(nome="BH", slug="bh")
    categoria = Categoria.objetos.sem_escopo().create(unidade=unidade, nome="Cafés")
    produto = Produto.objetos.sem_escopo().create(
        unidade=unidade,
        categoria=categoria,
        nome="Café",
        preco="10.00",
        chave_foto="bh/cafe.webp",
    )
    usuario = get_user_model().objects.create_user(username="gestor-fotos")
    vinculo = VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    cliente.get("/api/autenticacao/csrf/")
    token = cliente.cookies[settings.CSRF_COOKIE_NAME].value
    return cliente, produto, vinculo, token, tmp_path


def rota(produto, slug="bh"):
    return f"/api/administracao/unidades/{slug}/produtos/{produto.id}/foto/"


def enviar(contexto, arquivo=None, anterior="bh/cafe.webp"):
    cliente, produto, _, token, _ = contexto
    return cliente.post(
        rota(produto),
        {"foto": arquivo or foto(), "chave_foto_atual": anterior},
        HTTP_X_CSRFTOKEN=token,
    )


@pytest.mark.parametrize("formato", ["PNG", "JPEG", "WEBP"])
def test_gestor_envia_imagem_e_cardapio_publico_recebe_webp(contexto, formato):
    cliente, produto, _, _, pasta = contexto
    resposta = enviar(contexto, foto(formato))
    assert resposta.status_code == 200
    chave = resposta.json()["chave_foto"]
    assert chave.startswith("envios/bh/")
    assert chave.endswith(".webp")
    produto.refresh_from_db()
    assert produto.chave_foto == chave
    arquivo = pasta / chave
    imagem = ler_webp(arquivo.read_bytes())
    assert (imagem.width, imagem.height) == (16, 12)
    assert (
        cliente.get(f"/api/unidades/bh/produtos/{produto.id}/").json()["chave_foto"]
        == chave
    )
    publica = Client().get(f"/api/unidades/bh/fotos/{arquivo.name}")
    assert publica.status_code == 200
    assert publica["Content-Type"] == "image/webp"
    assert publica["Cache-Control"] == "public, max-age=3600"
    assert b"".join(publica.streaming_content) == arquivo.read_bytes()


@pytest.mark.parametrize(
    "arquivo",
    [b"<svg onload='alert(1)'/>", b"arquivo-invalido", b"x" * (5 * 1024 * 1024 + 1)],
    ids=["svg", "corrompido", "grande"],
)
def test_arquivo_invalido_preserva_foto_anterior(contexto, arquivo):
    resposta = enviar(contexto, SimpleUploadedFile("foto.png", arquivo, "image/png"))
    assert resposta.status_code == 400
    contexto[1].refresh_from_db()
    assert contexto[1].chave_foto == "bh/cafe.webp"
    assert list(contexto[4].rglob("*.webp")) == []


def test_upload_exige_sessao_papel_e_csrf(contexto):
    cliente, produto, vinculo, _, _ = contexto
    assert Client().post(rota(produto), {"foto": foto()}).status_code == 401
    assert cliente.post(rota(produto), {"foto": foto()}).status_code == 403
    vinculo.papel = PapelUsuarioUnidade.ATENDENTE
    vinculo.save()
    assert enviar(contexto).status_code == 403


def test_upload_nao_altera_produto_de_outra_unidade(contexto):
    unidade = Unidade.objects.create(nome="Outra", slug="outra")
    categoria = Categoria.objetos.sem_escopo().create(unidade=unidade, nome="Cafés")
    outro = Produto.objetos.sem_escopo().create(
        unidade=unidade, categoria=categoria, nome="Outro", preco="10.00"
    )
    cliente, _, _, token, _ = contexto
    assert (
        cliente.post(
            rota(outro),
            {"foto": foto(), "chave_foto_atual": ""},
            HTTP_X_CSRFTOKEN=token,
        ).status_code
        == 404
    )


def test_foto_alterada_por_outro_operador_nao_e_sobrescrita(contexto):
    assert enviar(contexto, anterior="foto-desatualizada").status_code == 409
    assert list(contexto[4].rglob("*.webp")) == []


def test_falha_no_armazenamento_preserva_chave(contexto):
    with patch(
        "django.core.files.storage.FileSystemStorage.save",
        side_effect=OSError("disco indisponível"),
    ):
        resposta = enviar(contexto)
    assert resposta.status_code == 503
    contexto[1].refresh_from_db()
    assert contexto[1].chave_foto == "bh/cafe.webp"


def test_remocao_desvincula_foto_sem_apagar_acervo(contexto):
    chave = enviar(contexto).json()["chave_foto"]
    cliente, produto, _, token, pasta = contexto
    resposta = cliente.delete(
        rota(produto),
        {"chave_foto_atual": chave},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert resposta.status_code == 200
    assert resposta.json()["chave_foto"] == ""
    assert (pasta / chave).exists()
    assert (
        Client().get(f"/api/unidades/bh/fotos/{(pasta / chave).name}").status_code
        == 404
    )


def test_sp_permanece_sem_upload(contexto):
    cliente, produto, _vinculo, token, _ = contexto
    unidade = produto.unidade
    unidade.slug = "sp"
    unidade.save()
    assert (
        cliente.post(
            rota(produto, "sp"),
            {"foto": foto(), "chave_foto_atual": "bh/cafe.webp"},
            HTTP_X_CSRFTOKEN=token,
        ).status_code
        == 404
    )


def test_rejeita_dimensoes_excessivas_antes_de_decodificar(contexto):
    dados = foto().read()
    cabecalho = struct.pack(">II", 5000, 5000) + dados[24:29]
    dados = (
        dados[:16]
        + cabecalho
        + struct.pack(">I", zlib.crc32(b"IHDR" + cabecalho))
        + dados[33:]
    )
    resposta = enviar(contexto, SimpleUploadedFile("grande.png", dados, "image/png"))
    assert resposta.status_code == 400
    assert "16 megapixels" in str(resposta.json())


def test_foto_e_orientada_reduzida_e_sem_metadados(contexto):
    dados = Path(__file__).with_name("amostras").joinpath("orientacao.jpg").read_bytes()
    resposta = enviar(contexto, SimpleUploadedFile("foto.jpg", dados, "image/jpeg"))
    imagem = ler_webp((contexto[4] / resposta.json()["chave_foto"]).read_bytes())
    assert imagem.height == 2048
    assert imagem.width < imagem.height
    assert imagem.get_typeof("exif-data") == 0


def test_animacao_e_rejeitada(contexto):
    dados = Path(__file__).with_name("amostras").joinpath("animada.png").read_bytes()
    resposta = enviar(contexto, SimpleUploadedFile("foto.png", dados, "image/png"))
    assert resposta.status_code == 400


def test_falha_de_banco_descarta_novo_arquivo_e_preserva_anterior(contexto):
    with (
        patch.object(Produto, "save", side_effect=RuntimeError("falha simulada")),
        pytest.raises(RuntimeError, match="falha simulada"),
    ):
        enviar(contexto)
    contexto[1].refresh_from_db()
    assert contexto[1].chave_foto == "bh/cafe.webp"
    assert list(contexto[4].rglob("*.webp")) == []


def test_lista_usa_miniatura_sem_alterar_original_e_respeita_exclusao(contexto):
    dados = pyvips.Image.black(1200, 600, bands=3).pngsave_buffer()
    chave = enviar(contexto, SimpleUploadedFile("foto.png", dados, "image/png")).json()[
        "chave_foto"
    ]
    url = "/api/unidades/bh/fotos/" + chave.split("/")[-1] + "?miniatura=1"
    mini = ler_webp(b"".join(Client().get(url).streaming_content))
    assert (mini.width, mini.height) == (480, 240)
    original = ler_webp((contexto[4] / chave).read_bytes())
    assert (original.width, original.height) == (1200, 600)
    contexto[1].delete()
    assert Client().get(url).status_code == 404


def test_componente_de_imagem_nao_importa_pillow():
    import subprocess
    import sys

    programa = "import sys; sys.modules['PIL'] = None; import cardapio.fotos"
    subprocess.run([sys.executable, "-c", programa], check=True)
