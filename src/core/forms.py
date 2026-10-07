from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm

from .acesso import (
    bloqueio_ainda_nao_registrado,
    ip_cliente,
    limpar_falhas_login,
    login_bloqueado,
    registrar_evento,
    registrar_falha_login,
)
from .models import EventoAcesso

Usuario = get_user_model()

MENSAGEM_BLOQUEIO = (
    "Muitas tentativas sem sucesso. Por segurança, o acesso desta conta foi pausado por alguns minutos."
)


class LimiteTentativasMixin:
    """Bloqueia temporariamente a conta (e o IP) após várias senhas erradas e registra os eventos."""

    def clean(self):
        usuario_informado = (self.data.get("username") or "").strip()
        ip = ip_cliente(self.request) if self.request else None
        if login_bloqueado(usuario_informado, ip):
            if bloqueio_ainda_nao_registrado(usuario_informado, ip):
                registrar_evento(
                    self.request, EventoAcesso.Tipo.LOGIN_BLOQUEADO, usuario_informado=usuario_informado
                )
            raise forms.ValidationError(MENSAGEM_BLOQUEIO, code="bloqueado")
        try:
            dados = super().clean()
        except forms.ValidationError:
            registrar_falha_login(usuario_informado, ip)
            registrar_evento(self.request, EventoAcesso.Tipo.LOGIN_FALHOU, usuario_informado=usuario_informado)
            raise
        limpar_falhas_login(usuario_informado)
        return dados


class LoginForm(LimiteTentativasMixin, AuthenticationForm):
    error_messages = {
        "invalid_login": "Usuário ou senha incorretos.",
        "inactive": "Usuário ou senha incorretos.",
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autofocus": True})
        self.fields["password"].widget.attrs.update({"autocomplete": "current-password"})


class LoginAdminForm(LimiteTentativasMixin, AdminAuthenticationForm):
    """Login da administração técnica (/admin/) com o mesmo limite de tentativas."""


class UsuarioForm(forms.ModelForm):
    """Cadastro e edição de contas pela gestão (administradores)."""

    is_superuser = forms.BooleanField(
        label="Administrador",
        required=False,
        help_text="Gerencia a equipe, acessa todos os módulos e conclui projetos de vida.",
    )

    class Meta:
        model = Usuario
        fields = [
            "first_name",
            "last_name",
            "username",
            "email",
            "funcao_equipe",
            "is_superuser",
            "pode_acessar_prontuario",
            "pode_acessar_financeiro",
        ]
        labels = {
            "first_name": "Nome",
            "last_name": "Sobrenome",
            "username": "Usuário de acesso",
            "email": "E-mail",
            "funcao_equipe": "Função na Casa",
        }
        help_texts = {
            "username": "Usado para entrar no sistema. Letras, números e @ . + - _",
            "funcao_equipe": "Ex.: Assistente social, Gestora, Psicóloga, Tesouraria.",
        }

    def __init__(self, *args, editor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.fields["first_name"].required = True
        self.fields["funcao_equipe"].required = True
        self.fields["email"].required = False
        if self.instance.pk and editor and self.instance.pk == editor.pk:
            # Impede que a pessoa remova o próprio acesso de administradora por engano.
            self.fields["is_superuser"].disabled = True
            self.fields["is_superuser"].help_text = "Você não pode remover o seu próprio acesso de administrador."

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        conflito = Usuario.objects.filter(username__iexact=username).exclude(pk=self.instance.pk)
        if conflito.exists():
            raise forms.ValidationError("Já existe uma conta com este usuário.")
        return username

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.is_staff = usuario.is_superuser
        if commit:
            usuario.save()
        return usuario


class NovaSenhaMixin(forms.Form):
    senha = forms.CharField(
        label="Senha",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Mínimo de 10 caracteres, sem ser apenas números nem senha comum.",
    )
    confirmacao = forms.CharField(
        label="Confirme a senha",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def _validar_senha(self, usuario):
        senha = self.cleaned_data.get("senha")
        confirmacao = self.cleaned_data.get("confirmacao")
        if senha and confirmacao and senha != confirmacao:
            self.add_error("confirmacao", "As senhas não conferem.")
        elif senha:
            try:
                password_validation.validate_password(senha, usuario)
            except forms.ValidationError as erro:
                self.add_error("senha", erro)


class NovoUsuarioForm(UsuarioForm, NovaSenhaMixin):
    def clean(self):
        dados = super().clean()
        provisorio = Usuario(
            username=dados.get("username", ""),
            first_name=dados.get("first_name", ""),
            last_name=dados.get("last_name", ""),
            email=dados.get("email", ""),
        )
        self._validar_senha(provisorio)
        return dados

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.set_password(self.cleaned_data["senha"])
        if commit:
            usuario.save()
        return usuario


class RedefinirSenhaForm(NovaSenhaMixin):
    def __init__(self, usuario, *args, **kwargs):
        self.usuario = usuario
        super().__init__(*args, **kwargs)

    def clean(self):
        dados = super().clean()
        self._validar_senha(self.usuario)
        return dados

    def save(self):
        self.usuario.set_password(self.cleaned_data["senha"])
        self.usuario.save(update_fields=["password"])
        return self.usuario
