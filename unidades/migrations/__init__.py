"""Auxiliares compartilhados pelas migrações de `unidades`.

Vivem aqui, e não em `servicos.py`, porque migração histórica não pode depender de
código de aplicação que evolui: o serviço muda, e a migração de 2026 precisa continuar
significando o que significava quando foi escrita. Receber o modelo como argumento
mantém a função testável e compatível com `apps.get_model`.
"""

EXPEDIENTE_PADRAO = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]


def semear_expediente(modelo_unidade) -> None:
    """Preenche o expediente informado pela proprietária nas unidades já existentes.

    Só toca unidades sem expediente, então reexecutar é seguro e nunca sobrescreve um
    horário que alguém já ajustou pelo painel.
    """
    for unidade in modelo_unidade.objects.filter(horarios_funcionamento=[]):
        unidade.horarios_funcionamento = [dict(dia) for dia in EXPEDIENTE_PADRAO]
        unidade.save(update_fields=["horarios_funcionamento"])
