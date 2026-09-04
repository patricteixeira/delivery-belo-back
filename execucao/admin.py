from django.contrib import admin

from .models import TarefaMorta


@admin.register(TarefaMorta)
class TarefaMortaAdmin(admin.ModelAdmin):
    list_display = ("nome_tarefa", "criado_em", "tentativas", "reprocessado_em")
    list_filter = ("nome_tarefa",)
    readonly_fields = ("nome_tarefa", "payload", "erro", "tentativas", "criado_em")
