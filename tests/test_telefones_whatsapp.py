from mensagens.telefones import normalizar_numero_whatsapp


def test_wa_id_sem_nono_digito_recebe_o_nove():
    assert normalizar_numero_whatsapp("553190971329") == "+5531990971329"


def test_wa_id_completo_ganha_mais():
    assert normalizar_numero_whatsapp("5531990971329") == "+5531990971329"


def test_numero_local_ganha_ddi():
    assert normalizar_numero_whatsapp("(31) 99097-1329") == "+5531990971329"


def test_numero_e164_fica_igual():
    assert normalizar_numero_whatsapp("+5531990971329") == "+5531990971329"


def test_fixo_nao_ganha_nove():
    assert normalizar_numero_whatsapp("553132221000") == "+553132221000"


def test_numero_estrangeiro_com_mais_fica_igual():
    # Sem o "+", 11 dígitos são lidos como celular brasileiro local.
    assert normalizar_numero_whatsapp("+14155550100") == "+14155550100"
