from django.contrib.auth import get_user_model


def test_projeto_usa_modelo_de_usuario_proprio() -> None:
    modelo_usuario = get_user_model()

    assert modelo_usuario._meta.label == "contas.Usuario"
