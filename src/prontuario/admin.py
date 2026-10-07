from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from core.forms import LoginAdminForm

from .models import Usuario


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("Função e módulos", {"fields": ("funcao_equipe", "pode_acessar_prontuario", "pode_acessar_financeiro")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Função e módulos", {"fields": ("funcao_equipe", "pode_acessar_prontuario", "pode_acessar_financeiro")}),
    )
    list_display = ("username", "first_name", "last_name", "funcao_equipe", "is_active", "is_superuser")
    search_fields = ("username", "first_name", "last_name", "email")


# A administração técnica usa o mesmo limite de tentativas do login da aplicação.
admin.site.login_form = LoginAdminForm
admin.site.site_header = "Administração técnica · Casa Rosa Mística"
admin.site.site_title = "Administração técnica"
admin.site.index_title = "Contas de usuário"
