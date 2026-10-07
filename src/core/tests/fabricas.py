"""Fábricas simples de dados para os testes (sem bibliotecas externas)."""

from django.contrib.auth import get_user_model

# Senha usada só nos testes: atende aos validadores (10+ caracteres, não numérica, não comum).
SENHA_TESTE = "Rosa-Mistica-teste-2026"


def criar_usuario(
    username="equipe",
    *,
    superuser=False,
    prontuario=True,
    financeiro=False,
    senha=SENHA_TESTE,
    ativo=True,
    **extra,
):
    """Cria uma conta da equipe. Por padrão acessa apenas o prontuário (regra do MVP)."""
    Usuario = get_user_model()
    dados = {
        "first_name": username.capitalize(),
        "last_name": "Teste",
        "email": f"{username}@exemplo.org",
        "funcao_equipe": "Assistente social",
        "is_superuser": superuser,
        "is_staff": superuser,
        "is_active": ativo,
        "pode_acessar_prontuario": prontuario,
        "pode_acessar_financeiro": financeiro,
    }
    dados.update(extra)
    usuario = Usuario(username=username, **dados)
    usuario.set_password(senha)
    usuario.save()
    return usuario


def criar_admin(username="gestora", **extra):
    return criar_usuario(username, superuser=True, financeiro=True, **extra)
