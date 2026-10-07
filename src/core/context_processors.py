from django.conf import settings
from django.utils.functional import SimpleLazyObject


def _contagens(user):
    contagens = {"relatorios_pendentes": 0, "movimentos_pendentes": 0}
    if user.tem_acesso("prontuario"):
        from prontuario.selectors import acolhidas_sem_relatorio_do_mes

        contagens["relatorios_pendentes"] = acolhidas_sem_relatorio_do_mes().count()
    if user.tem_acesso("financeiro"):
        from financeiro.models import MovimentoBancario

        contagens["movimentos_pendentes"] = MovimentoBancario.objects.filter(
            situacao=MovimentoBancario.Situacao.PENDENTE
        ).count()
    return contagens


def navegacao(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"nome_instituicao": settings.NOME_INSTITUICAO}
    return {
        "nome_instituicao": settings.NOME_INSTITUICAO,
        "acesso": {
            "prontuario": user.tem_acesso("prontuario"),
            "financeiro": user.tem_acesso("financeiro"),
            "administracao": user.is_superuser,
        },
        "contagens_nav": SimpleLazyObject(lambda: _contagens(user)),
    }
