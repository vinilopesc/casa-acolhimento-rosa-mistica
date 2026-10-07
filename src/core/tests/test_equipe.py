from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import EventoAcesso

from .fabricas import criar_admin, criar_usuario

Usuario = get_user_model()
SENHA_NOVA = "Acolhimento-seguro-77"


def dados_conta(**extra):
    dados = {
        "first_name": "Carla",
        "last_name": "Souza",
        "username": "carla",
        "email": "carla@exemplo.org",
        "funcao_equipe": "Psicóloga",
        "pode_acessar_prontuario": "on",
        "senha": SENHA_NOVA,
        "confirmacao": SENHA_NOVA,
    }
    dados.update(extra)
    return {chave: valor for chave, valor in dados.items() if valor is not None}


class EquipeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = criar_admin("gestora")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_lista_e_registro_de_acessos(self):
        resposta = self.client.get(reverse("equipe:lista"), {"q": "gest"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "gestora")
        resposta = self.client.get(reverse("equipe:acessos"), {"tipo": "login", "usuario": str(self.admin.pk)})
        self.assertEqual(resposta.status_code, 200)

    def test_criar_conta_com_senha_valida(self):
        resposta = self.client.post(reverse("equipe:nova"), dados_conta())
        self.assertRedirects(resposta, reverse("equipe:lista"))
        conta = Usuario.objects.get(username="carla")
        self.assertTrue(conta.check_password(SENHA_NOVA))
        self.assertTrue(conta.pode_acessar_prontuario)
        self.assertFalse(conta.pode_acessar_financeiro)
        self.assertFalse(conta.is_superuser)
        self.assertFalse(conta.is_staff)
        self.assertTrue(
            EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.EQUIPE_ALTERADA, detalhe__contains="carla").exists()
        )

    def test_criar_administradora_marca_is_staff(self):
        self.client.post(reverse("equipe:nova"), dados_conta(is_superuser="on"))
        conta = Usuario.objects.get(username="carla")
        self.assertTrue(conta.is_superuser)
        self.assertTrue(conta.is_staff)

    def test_validadores_de_senha(self):
        casos = {
            "curta": "Abc-12",
            "numerica": "1234567890123",
            "comum": "password123",
            "parecida_com_usuario": "carla@exemplo",
        }
        for nome, senha in casos.items():
            with self.subTest(caso=nome):
                resposta = self.client.post(reverse("equipe:nova"), dados_conta(senha=senha, confirmacao=senha))
                self.assertEqual(resposta.status_code, 200)
                self.assertTrue(resposta.context["form"].errors.get("senha"), resposta.context["form"].errors)
        self.assertFalse(Usuario.objects.filter(username="carla").exists())

    def test_confirmacao_diferente_e_recusada(self):
        resposta = self.client.post(reverse("equipe:nova"), dados_conta(confirmacao="Outra-senha-qualquer-9"))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("confirmacao", resposta.context["form"].errors)
        self.assertFalse(Usuario.objects.filter(username="carla").exists())

    def test_usuario_duplicado_ignora_maiusculas(self):
        criar_usuario("carla")
        resposta = self.client.post(reverse("equipe:nova"), dados_conta(username="CARLA"))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("username", resposta.context["form"].errors)

    def test_editar_conta(self):
        conta = criar_usuario("carla")
        dados = dados_conta(first_name="Carla Maria", funcao_equipe="Gestora", pode_acessar_financeiro="on")
        dados.pop("senha")
        dados.pop("confirmacao")
        resposta = self.client.post(reverse("equipe:editar", args=[conta.pk]), dados)
        self.assertRedirects(resposta, reverse("equipe:lista"))
        conta.refresh_from_db()
        self.assertEqual(conta.first_name, "Carla Maria")
        self.assertEqual(conta.funcao_equipe, "Gestora")
        self.assertTrue(conta.pode_acessar_financeiro)

    def test_redefinir_senha(self):
        conta = criar_usuario("carla")
        url = reverse("equipe:senha", args=[conta.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        resposta = self.client.post(url, {"senha": "123", "confirmacao": "123"})
        self.assertEqual(resposta.status_code, 200)
        resposta = self.client.post(url, {"senha": SENHA_NOVA, "confirmacao": SENHA_NOVA})
        self.assertRedirects(resposta, reverse("equipe:lista"))
        conta.refresh_from_db()
        self.assertTrue(conta.check_password(SENHA_NOVA))
        self.assertTrue(EventoAcesso.objects.filter(detalhe__startswith="Senha redefinida").exists())

    def test_desativar_e_reativar_conta(self):
        conta = criar_usuario("carla")
        url = reverse("equipe:situacao", args=[conta.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        conta.refresh_from_db()
        self.assertFalse(conta.is_active)
        self.client.post(url)
        conta.refresh_from_db()
        self.assertTrue(conta.is_active)

    def test_nao_pode_desativar_a_propria_conta(self):
        resposta = self.client.post(reverse("equipe:situacao", args=[self.admin.pk]), follow=True)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertContains(resposta, "não pode desativar a sua própria conta")

    def test_administrador_nao_remove_o_proprio_acesso_de_admin(self):
        dados = {
            "first_name": "Gestora",
            "last_name": "Teste",
            "username": "gestora",
            "email": "gestora@exemplo.org",
            "funcao_equipe": "Gestora",
            "pode_acessar_prontuario": "on",
            # is_superuser ausente = desmarcado no formulário
        }
        resposta = self.client.post(reverse("equipe:editar", args=[self.admin.pk]), dados)
        self.assertRedirects(resposta, reverse("equipe:lista"))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_superuser)
        self.assertTrue(self.admin.is_staff)
        self.assertEqual(self.admin.funcao_equipe, "Gestora")

    def test_administrador_pode_remover_admin_de_outra_conta(self):
        outra = criar_admin("outra")
        dados = {
            "first_name": "Outra",
            "username": "outra",
            "funcao_equipe": "Gestora",
        }
        self.client.post(reverse("equipe:editar", args=[outra.pk]), dados)
        outra.refresh_from_db()
        self.assertFalse(outra.is_superuser)
        self.assertFalse(outra.is_staff)
