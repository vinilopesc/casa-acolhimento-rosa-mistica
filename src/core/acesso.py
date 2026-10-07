"""Identificação do cliente, registro de acessos e limite de tentativas de login."""

import logging
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import EventoAcesso, TentativaLogin

logger = logging.getLogger("acesso")

# O limite por IP é mais alto que o limite por conta: a equipe pode compartilhar
# a mesma conexão de internet da Casa e não deve ser bloqueada em conjunto.
FATOR_LIMITE_IP = 4


def ip_cliente(request):
    """IP do cliente. Atrás do proxy reverso confiável, usa o último salto do X-Forwarded-For."""
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None):
        encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if encaminhado:
            return encaminhado.split(",")[-1].strip() or None
    return request.META.get("REMOTE_ADDR") or None


def registrar_evento(request, tipo, *, usuario=None, acolhida=None, detalhe="", usuario_informado=""):
    if usuario is None and request is not None and request.user.is_authenticated:
        usuario = request.user
    usuario_informado = (usuario_informado or "")[:150]
    evento = EventoAcesso.objects.create(
        tipo=tipo,
        usuario=usuario,
        usuario_informado=usuario_informado,
        acolhida=acolhida,
        ip=ip_cliente(request) if request is not None else None,
        navegador=(request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:255],
        detalhe=detalhe[:255],
    )
    # %r escapa quebras de linha: o texto digitado no login não consegue forjar linhas de log.
    logger.info(
        "%s usuario=%s informado=%r acolhida=%s ip=%s",
        tipo,
        getattr(usuario, "pk", None),
        usuario_informado[:60],
        getattr(acolhida, "pk", None),
        evento.ip,
    )
    return evento


# --- Limite de tentativas de login ------------------------------------------------------


def normalizar_usuario(usuario_informado):
    """Mesma normalização do Django ao autenticar (NFKC), sem diferenciar maiúsculas.

    Sem isso, "ａｄｍｉｎ" (largura total) entraria como "admin" mas com contador próprio.
    """
    return unicodedata.normalize("NFKC", usuario_informado or "").strip().casefold()[:150]


def _limites(usuario_informado, ip):
    maximo = settings.LOGIN_TENTATIVAS_MAXIMAS
    return [
        (f"conta:{normalizar_usuario(usuario_informado)}", maximo),
        (f"ip:{ip or '-'}", maximo * FATOR_LIMITE_IP),
    ]


def _inicio_janela():
    return timezone.now() - timedelta(seconds=settings.LOGIN_BLOQUEIO_SEGUNDOS)


def login_bloqueado(usuario_informado, ip):
    inicio = _inicio_janela()
    return any(
        TentativaLogin.objects.filter(chave=chave, falhas__gte=limite, primeira_falha_em__gte=inicio).exists()
        for chave, limite in _limites(usuario_informado, ip)
    )


def bloqueio_ainda_nao_registrado(usuario_informado, ip):
    """True só na primeira tentativa bloqueada da janela (evita inundar o registro de acessos)."""
    inicio = _inicio_janela()
    marcados = 0
    for chave, limite in _limites(usuario_informado, ip):
        marcados += TentativaLogin.objects.filter(
            chave=chave, falhas__gte=limite, primeira_falha_em__gte=inicio, bloqueio_registrado=False
        ).update(bloqueio_registrado=True)
    return marcados > 0


def registrar_falha_login(usuario_informado, ip):
    agora = timezone.now()
    inicio = _inicio_janela()
    for chave, _ in _limites(usuario_informado, ip):
        tentativa, _ = TentativaLogin.objects.get_or_create(chave=chave, defaults={"primeira_falha_em": agora})
        # Janela vencida: recomeça a contagem.
        TentativaLogin.objects.filter(pk=tentativa.pk, primeira_falha_em__lt=inicio).update(
            falhas=0, primeira_falha_em=agora, bloqueio_registrado=False
        )
        TentativaLogin.objects.filter(pk=tentativa.pk).update(falhas=F("falhas") + 1)


def limpar_falhas_login(usuario_informado):
    TentativaLogin.objects.filter(chave=f"conta:{normalizar_usuario(usuario_informado)}").delete()
