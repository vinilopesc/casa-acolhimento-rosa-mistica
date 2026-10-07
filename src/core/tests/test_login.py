from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.acesso import login_bloqueado
from core.forms import MENSAGEM_BLOQUEIO, LoginAdminForm
from core.models import EventoAcesso, TentativaLogin

from .fabricas import SENHA_TESTE, criar_usuario


class LoginTests(TestCase):
    def setUp(self):
        # O contador de tentativas fica na tabela TentativaLogin: cada teste começa zerado.
        self.usuario = criar_usuario("ana")
        self.url = reverse("login")

    def _entrar(self, senha, username="ana"):
        return self.client.post(self.url, {"username": username, "password": senha})

    def test_pagina_de_login_responde_sem_autenticacao(self):
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 200)

    def test_credenciais_erradas_registram_login_falhou(self):
        resposta = self._entrar("senha-errada-qualquer")
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Usuário ou senha incorretos.")
        evento = EventoAcesso.objects.get(tipo=EventoAcesso.Tipo.LOGIN_FALHOU)
        self.assertEqual(evento.usuario_informado, "ana")
        self.assertIsNone(evento.usuario)
        self.assertEqual(evento.ip, "127.0.0.1")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_com_sucesso_registra_evento_login(self):
        resposta = self._entrar(SENHA_TESTE)
        self.assertRedirects(resposta, reverse("inicio"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.usuario.pk)
        evento = EventoAcesso.objects.get(tipo=EventoAcesso.Tipo.LOGIN)
        self.assertEqual(evento.usuario, self.usuario)

    def test_bloqueio_apos_limite_de_falhas_mesmo_com_senha_certa(self):
        limite = settings.LOGIN_TENTATIVAS_MAXIMAS
        for _ in range(limite):
            self._entrar("senha-errada-qualquer")
        self.assertEqual(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.LOGIN_FALHOU).count(), limite)

        resposta = self._entrar(SENHA_TESTE)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, MENSAGEM_BLOQUEIO)
        self.assertNotIn("_auth_user_id", self.client.session)
        bloqueio = EventoAcesso.objects.get(tipo=EventoAcesso.Tipo.LOGIN_BLOQUEADO)
        self.assertEqual(bloqueio.usuario_informado, "ana")
        self.assertFalse(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.LOGIN).exists())

    def test_bloqueio_por_conta_ignora_maiusculas(self):
        for _ in range(settings.LOGIN_TENTATIVAS_MAXIMAS):
            self._entrar("senha-errada-qualquer", username="ANA")
        resposta = self._entrar(SENHA_TESTE, username="ana")
        self.assertContains(resposta, MENSAGEM_BLOQUEIO)

    def test_falhas_abaixo_do_limite_nao_bloqueiam_e_sucesso_zera_contagem(self):
        for _ in range(settings.LOGIN_TENTATIVAS_MAXIMAS - 1):
            self._entrar("senha-errada-qualquer")
        resposta = self._entrar(SENHA_TESTE)
        self.assertEqual(resposta.status_code, 302)
        self.client.logout()
        # Depois do sucesso a contagem da conta recomeça.
        for _ in range(settings.LOGIN_TENTATIVAS_MAXIMAS - 1):
            self._entrar("senha-errada-qualquer")
        resposta = self._entrar(SENHA_TESTE)
        self.assertEqual(resposta.status_code, 302)

    def test_bloqueio_de_uma_conta_nao_afeta_outra(self):
        criar_usuario("bia")
        for _ in range(settings.LOGIN_TENTATIVAS_MAXIMAS):
            self._entrar("senha-errada-qualquer")
        resposta = self._entrar(SENHA_TESTE, username="bia")
        self.assertEqual(resposta.status_code, 302)

    def test_conta_desativada_nao_entra(self):
        criar_usuario("inativa", ativo=False)
        resposta = self._entrar(SENHA_TESTE, username="inativa")
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Usuário ou senha incorretos.")

    def test_login_ignora_next_externo(self):
        resposta = self.client.post(
            self.url, {"username": "ana", "password": SENHA_TESTE, "next": "https://evil.example/"}
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta["Location"], reverse("inicio"))

    def test_login_segue_next_interno(self):
        resposta = self.client.post(
            self.url, {"username": "ana", "password": SENHA_TESTE, "next": reverse("prontuario:painel")}
        )
        self.assertEqual(resposta["Location"], reverse("prontuario:painel"))

    def test_post_sem_token_csrf_e_recusado(self):
        cliente = Client(enforce_csrf_checks=True)
        resposta = cliente.post(self.url, {"username": "ana", "password": SENHA_TESTE})
        self.assertEqual(resposta.status_code, 403)
        self.assertTemplateUsed(resposta, "core/erro_csrf.html")
        self.assertNotIn("_auth_user_id", cliente.session)

    def test_logout_registra_evento(self):
        self._entrar(SENHA_TESTE)
        self.client.post(reverse("logout"))
        self.assertTrue(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.LOGOUT, usuario=self.usuario).exists())


class EventoAcessoImutavelTests(TestCase):
    def test_evento_nao_pode_ser_alterado_nem_excluido(self):
        evento = EventoAcesso.objects.create(tipo=EventoAcesso.Tipo.LOGIN_FALHOU, usuario_informado="x")
        evento.detalhe = "alterado"
        with self.assertRaises(ValidationError):
            evento.save()
        with self.assertRaises(ValidationError):
            evento.delete()
        self.assertEqual(EventoAcesso.objects.get(pk=evento.pk).detalhe, "")



@override_settings(LOGIN_BLOQUEIO_SEGUNDOS=15 * 60)
class JanelaDeBloqueioTests(TestCase):
    """O bloqueio vale por LOGIN_BLOQUEIO_SEGUNDOS a partir da primeira falha, para todos os processos."""

    def setUp(self):
        self.usuario = criar_usuario("ana")

    def _entrar(self, senha, username="ana"):
        return self.client.post(reverse("login"), {"username": username, "password": senha})

    def _falhar_ate_o_limite(self, username="ana"):
        for _ in range(settings.LOGIN_TENTATIVAS_MAXIMAS):
            self._entrar("senha-errada-qualquer", username=username)

    def test_contador_fica_no_banco(self):
        self._falhar_ate_o_limite()
        tentativa = TentativaLogin.objects.get(chave="conta:ana")
        self.assertEqual(tentativa.falhas, settings.LOGIN_TENTATIVAS_MAXIMAS)

    def test_bloqueio_dura_a_janela_inteira_e_depois_libera(self):
        self._falhar_ate_o_limite()
        agora = timezone.now()
        # Seis minutos depois (mais que os 300 s padrão de cache) continua bloqueado.
        with mock.patch("django.utils.timezone.now", return_value=agora + timedelta(minutes=6)):
            self.assertTrue(login_bloqueado("ana", "127.0.0.1"))
            self.assertContains(self._entrar(SENHA_TESTE), MENSAGEM_BLOQUEIO)
        # Passada a janela, a senha certa volta a funcionar.
        with mock.patch("django.utils.timezone.now", return_value=agora + timedelta(minutes=16)):
            self.assertFalse(login_bloqueado("ana", "127.0.0.1"))
            self.assertEqual(self._entrar(SENHA_TESTE).status_code, 302)

    def test_falha_depois_da_janela_recomeca_a_contagem(self):
        self._falhar_ate_o_limite()
        agora = timezone.now()
        with mock.patch("django.utils.timezone.now", return_value=agora + timedelta(minutes=16)):
            self._entrar("senha-errada-qualquer")
            self.assertEqual(TentativaLogin.objects.get(chave="conta:ana").falhas, 1)
            self.assertFalse(login_bloqueado("ana", "127.0.0.1"))

    def test_bloqueio_e_registrado_uma_vez_por_janela(self):
        self._falhar_ate_o_limite()
        for _ in range(3):
            self.assertContains(self._entrar(SENHA_TESTE), MENSAGEM_BLOQUEIO)
        self.assertEqual(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.LOGIN_BLOQUEADO).count(), 1)

    def test_usuario_com_caracteres_de_largura_total_conta_para_a_mesma_conta(self):
        # O Django normaliza o usuário (NFKC) ao autenticar: "ａｎａ" entra como "ana".
        self._falhar_ate_o_limite(username="ａｎａ")
        self.assertContains(self._entrar(SENHA_TESTE, username="ana"), MENSAGEM_BLOQUEIO)

    def test_limite_por_ip_bloqueia_varias_contas(self):
        limite_ip = settings.LOGIN_TENTATIVAS_MAXIMAS * 4
        for numero in range(limite_ip):
            self._entrar("senha-errada-qualquer", username=f"conta{numero}")
        self.assertContains(self._entrar(SENHA_TESTE, username="ana"), MENSAGEM_BLOQUEIO)
        # De outro IP, a conta continua acessível.
        resposta = self.client.post(
            reverse("login"), {"username": "ana", "password": SENHA_TESTE}, REMOTE_ADDR="10.9.9.9"
        )
        self.assertEqual(resposta.status_code, 302)

    def test_login_da_administracao_tecnica_usa_o_mesmo_limite(self):
        admin = criar_usuario("tecnica", superuser=True)
        self._falhar_ate_o_limite(username="tecnica")
        requisicao = RequestFactory().post("/admin/login/", REMOTE_ADDR="127.0.0.1")
        requisicao.user = AnonymousUser()
        form = LoginAdminForm(requisicao, data={"username": admin.username, "password": SENHA_TESTE})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors().as_data()[0].code, "bloqueado")
