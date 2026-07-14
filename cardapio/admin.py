from django.contrib import admin

from .models import Adicional, Categoria, GrupoAdicional, Produto


class AdministradorComEscopoExplicito(admin.ModelAdmin):
    def get_queryset(self, request):
        # O admin é uma das poucas telas autorizadas a comparar unidades.
        return self.model.objetos.sem_escopo()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        modelo_relacionado = db_field.remote_field.model
        if hasattr(modelo_relacionado, "objetos"):
            kwargs["queryset"] = modelo_relacionado.objetos.sem_escopo()

        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Categoria)
class CategoriaAdmin(AdministradorComEscopoExplicito):
    list_display = ["nome", "unidade", "ordem", "ativo"]
    list_filter = ["unidade", "ativo"]
    search_fields = ["nome"]
    ordering = ["unidade", "ordem", "nome"]


@admin.register(Produto)
class ProdutoAdmin(AdministradorComEscopoExplicito):
    list_display = [
        "nome",
        "unidade",
        "categoria",
        "preco",
        "ativo",
        "disponivel",
    ]
    list_filter = ["unidade", "categoria", "ativo", "disponivel"]
    search_fields = ["nome", "descricao"]
    ordering = ["unidade", "categoria", "ordem", "nome"]


@admin.register(GrupoAdicional)
class GrupoAdicionalAdmin(AdministradorComEscopoExplicito):
    list_display = [
        "nome",
        "unidade",
        "produto",
        "minimo_selecoes",
        "maximo_selecoes",
    ]
    list_filter = ["unidade"]
    search_fields = ["nome", "produto__nome"]


@admin.register(Adicional)
class AdicionalAdmin(AdministradorComEscopoExplicito):
    list_display = [
        "nome",
        "unidade",
        "grupo",
        "acrescimo_preco",
        "disponivel",
    ]
    list_filter = ["unidade", "disponivel"]
    search_fields = ["nome", "grupo__nome", "grupo__produto__nome"]
