from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class TentativaLogin(models.Model):
    """Contador de senhas erradas por conta ou por IP (limite de tentativas de login).

    O incremento é feito com UPDATE atômico no banco: requisições paralelas não
    conseguem contar a menos, e o bloqueio vale para todos os processos do Gunicorn.
    """

    chave = models.CharField("chave", max_length=200, unique=True)
    falhas = models.PositiveIntegerField("falhas", default=0)
    primeira_falha_em = models.DateTimeField("primeira falha em")
    bloqueio_registrado = models.BooleanField("bloqueio registrado", default=False)

    class Meta:
        verbose_name = "tentativa de login"
        verbose_name_plural = "tentativas de login"


class EventoAcesso(models.Model):
    """Registro imutável de acessos e eventos de segurança.

    Complementa o histórico de alterações do prontuário: aquele registra o que
    mudou; este registra quem entrou no sistema e quem consultou dados sensíveis.
    """

    class Tipo(models.TextChoices):
        LOGIN = "login", "Entrada no sistema"
        LOGOUT = "logout", "Saída do sistema"
        LOGIN_FALHOU = "login_falhou", "Tentativa de login recusada"
        LOGIN_BLOQUEADO = "login_bloqueado", "Login bloqueado por excesso de tentativas"
        PRONTUARIO_CONSULTADO = "prontuario_consultado", "Prontuário consultado"
        PRONTUARIO_IMPRESSO = "prontuario_impresso", "Prontuário impresso"
        EXPORTACAO = "exportacao", "Exportação de dados"
        EQUIPE_ALTERADA = "equipe_alterada", "Conta da equipe alterada"

    tipo = models.CharField("evento", max_length=32, choices=Tipo.choices)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="eventos_acesso",
    )
    usuario_informado = models.CharField("usuário informado", max_length=150, blank=True)
    acolhida = models.ForeignKey(
        "prontuario.Acolhida",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="eventos_acesso",
    )
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    navegador = models.CharField("navegador", max_length=255, blank=True)
    detalhe = models.CharField("detalhe", max_length=255, blank=True)
    ocorrido_em = models.DateTimeField("data e hora", auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-ocorrido_em", "-id"]
        indexes = [models.Index(fields=["tipo", "ocorrido_em"])]
        verbose_name = "evento de acesso"
        verbose_name_plural = "eventos de acesso"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.ocorrido_em:%d/%m/%Y %H:%M}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("O registro de acessos é imutável.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("O registro de acessos é imutável.")
