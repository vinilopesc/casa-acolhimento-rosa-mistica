from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Q
from django.http import HttpResponse, HttpResponsePermanentRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .acesso import registrar_evento
from .forms import LoginForm, NovoUsuarioForm, RedefinirSenhaForm, UsuarioForm
from .models import EventoAcesso

Usuario = get_user_model()


class EntrarView(auth_views.LoginView):
    template_name = "core/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


def inicio(request):
    """Página inicial conforme os módulos que a pessoa acessa."""
    if request.user.tem_acesso("prontuario"):
        return redirect("prontuario:painel")
    if request.user.tem_acesso("financeiro"):
        return redirect("financeiro:painel")
    return render(request, "core/sem_modulo.html")


@login_not_required
@never_cache
@require_GET
def saude(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


@login_not_required
@require_GET
def favicon(request):
    # Resolvido na requisição: o nome com hash só existe depois do collectstatic.
    return HttpResponsePermanentRedirect(static("core/img/favicon.svg"))


@login_not_required
def falha_csrf(request, reason=""):
    return render(request, "core/erro_csrf.html", status=403)


@require_GET
def busca(request):
    termo = request.GET.get("q", "").strip()
    resultados = []
    if termo and request.user.tem_acesso("prontuario"):
        from prontuario.models import Acolhida

        resultados = list(
            Acolhida.objects.buscar(termo).with_situacao().order_by("nome_completo", "id")[:8]
        )
    return render(request, "core/components/busca_resultados.html", {"termo": termo, "resultados": resultados})


@require_POST
def manter_sessao(request):
    """Renova a sessão enquanto um formulário longo está sendo preenchido (sem salvar dados)."""
    return HttpResponse(status=204)


def ajuda(request):
    return render(request, "core/ajuda.html")


# --- Minha conta -----------------------------------------------------------


def minha_conta(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    for nome in ("old_password", "new_password1", "new_password2"):
        form.fields[nome].widget.attrs.pop("autofocus", None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        update_session_auth_hash(request, usuario)
        messages.success(request, "Senha alterada.")
        return redirect("minha_conta")
    return render(request, "core/minha_conta.html", {"form": form})


# --- Equipe (somente administradores; protegido pelo namespace "equipe") -------


def equipe_lista(request):
    termo = request.GET.get("q", "").strip()
    usuarios = Usuario.objects.all()
    if termo:
        usuarios = usuarios.filter(
            Q(first_name__icontains=termo)
            | Q(last_name__icontains=termo)
            | Q(username__icontains=termo)
            | Q(funcao_equipe__icontains=termo)
        )
    usuarios = usuarios.order_by("-is_active", "first_name", "username")
    return render(request, "core/equipe/lista.html", {"usuarios": usuarios, "termo": termo})


def equipe_nova(request):
    form = NovoUsuarioForm(request.POST or None, editor=request.user)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        registrar_evento(
            request, EventoAcesso.Tipo.EQUIPE_ALTERADA, detalhe=f"Conta criada: {usuario.username}"
        )
        messages.success(request, f"Conta de {usuario.nome_exibicao} criada.")
        return redirect("equipe:lista")
    return render(request, "core/equipe/form.html", {"form": form})


def equipe_editar(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    form = UsuarioForm(request.POST or None, instance=usuario, editor=request.user)
    if request.method == "POST" and form.is_valid():
        alterados = ", ".join(form.changed_data) or "sem mudanças"
        form.save()
        registrar_evento(
            request,
            EventoAcesso.Tipo.EQUIPE_ALTERADA,
            detalhe=f"Conta editada: {usuario.username} ({alterados})",
        )
        messages.success(request, "Conta atualizada.")
        return redirect("equipe:lista")
    return render(request, "core/equipe/form.html", {"form": form, "usuario": usuario})


def equipe_senha(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    form = RedefinirSenhaForm(usuario, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        registrar_evento(
            request, EventoAcesso.Tipo.EQUIPE_ALTERADA, detalhe=f"Senha redefinida: {usuario.username}"
        )
        messages.success(request, f"Senha de {usuario.nome_exibicao} redefinida.")
        return redirect("equipe:lista")
    return render(request, "core/equipe/senha.html", {"form": form, "usuario": usuario})


@require_POST
def equipe_situacao(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if usuario.pk == request.user.pk:
        messages.error(request, "Você não pode desativar a sua própria conta.")
        return redirect("equipe:lista")
    usuario.is_active = not usuario.is_active
    usuario.save(update_fields=["is_active"])
    situacao = "reativada" if usuario.is_active else "desativada"
    registrar_evento(
        request, EventoAcesso.Tipo.EQUIPE_ALTERADA, detalhe=f"Conta {situacao}: {usuario.username}"
    )
    messages.success(request, f"Conta de {usuario.nome_exibicao} {situacao}.")
    return redirect("equipe:lista")


def equipe_acessos(request):
    eventos = EventoAcesso.objects.select_related("usuario", "acolhida")
    tipo = request.GET.get("tipo", "")
    if tipo in EventoAcesso.Tipo.values:
        eventos = eventos.filter(tipo=tipo)
    usuario_id = request.GET.get("usuario", "")
    if usuario_id.isdigit():
        eventos = eventos.filter(usuario_id=int(usuario_id))
    pagina = Paginator(eventos, 50).get_page(request.GET.get("pagina"))
    return render(
        request,
        "core/equipe/acessos.html",
        {
            "pagina": pagina,
            "tipos": EventoAcesso.Tipo.choices,
            "tipo": tipo,
            "usuario_id": usuario_id,
            "usuarios": Usuario.objects.order_by("first_name", "username"),
        },
    )


# --- Páginas de erro -----------------------------------------------------------


def erro_403(request, exception=None):
    return render(request, "403.html", {"mensagem": str(exception) if exception else ""}, status=403)


def erro_404(request, exception=None):
    return render(request, "404.html", status=404)
