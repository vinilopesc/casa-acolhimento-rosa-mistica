from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from .acesso import registrar_evento
from .models import EventoAcesso


@receiver(user_logged_in)
def registrar_login(sender, request, user, **kwargs):
    if request is not None:
        registrar_evento(request, EventoAcesso.Tipo.LOGIN, usuario=user)


@receiver(user_logged_out)
def registrar_logout(sender, request, user, **kwargs):
    if request is not None and user is not None:
        registrar_evento(request, EventoAcesso.Tipo.LOGOUT, usuario=user)
