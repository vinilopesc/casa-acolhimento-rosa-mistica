from unittest import skipUnless

from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from core.models import EventoAcesso
from prontuario.models import Acolhida, HistoricoAlteracao
from prontuario.services import salvar_com_auditoria

from .fabricas import criar_usuario


@skipUnless(connection.vendor == "postgresql", "Os gatilhos de imutabilidade existem só no PostgreSQL.")
class GatilhosDeAuditoriaTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario("auditoria")
        salvar_com_auditoria(Acolhida(nome_completo="Teste Gatilho"), self.usuario)
        self.registro = HistoricoAlteracao.objects.get()
        self.evento = EventoAcesso.objects.create(tipo=EventoAcesso.Tipo.LOGIN, usuario=self.usuario)

    def test_update_direto_no_historico_e_recusado(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            HistoricoAlteracao.objects.filter(pk=self.registro.pk).update(entidade="Adulterado")
        self.registro.refresh_from_db()
        self.assertNotEqual(self.registro.entidade, "Adulterado")

    def test_delete_direto_do_registro_de_acessos_e_recusado(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            EventoAcesso.objects.filter(pk=self.evento.pk)._raw_delete(EventoAcesso.objects.db)
        self.assertTrue(EventoAcesso.objects.filter(pk=self.evento.pk).exists())
