from django.test import TestCase

from .fabricas import criar_usuario


class AjudaTests(TestCase):
    def test_ajuda_mostra_somente_as_secoes_do_perfil(self):
        casos = {
            "assistente": ({"prontuario": True}, ["Cadastrar uma acolhida"], ["Conciliação bancária", "Administração"]),
            "tesouraria": (
                {"prontuario": False, "financeiro": True},
                ["Conciliação bancária"],
                ["Cadastrar uma acolhida", "Administração"],
            ),
            "gestora": ({"superuser": True}, ["Cadastrar uma acolhida", "Conciliação bancária", "Administração"], []),
        }
        for username, (perfil, presentes, ausentes) in casos.items():
            with self.subTest(perfil=username):
                self.client.force_login(criar_usuario(username, **perfil))
                resposta = self.client.get("/ajuda/")
                self.assertEqual(resposta.status_code, 200)
                conteudo = resposta.content.decode()
                for texto in presentes:
                    self.assertIn(texto, conteudo)
                for texto in ausentes:
                    self.assertNotIn(f">{texto}<", conteudo)

    def test_ajuda_exige_login(self):
        self.assertRedirects(self.client.get("/ajuda/"), "/entrar/?next=/ajuda/", fetch_redirect_response=False)


class FaviconTests(TestCase):
    def test_favicon_redireciona_sem_login(self):
        resposta = self.client.get("/favicon.ico")
        self.assertEqual(resposta.status_code, 301)
        self.assertTrue(resposta["Location"].endswith("core/img/favicon.svg"))


class ManterSessaoTests(TestCase):
    def test_manter_sessao_exige_login_e_post(self):
        self.assertEqual(self.client.post("/sessao/manter/").status_code, 302)
        self.client.force_login(criar_usuario("relatora"))
        self.assertEqual(self.client.get("/sessao/manter/").status_code, 405)
        self.assertEqual(self.client.post("/sessao/manter/").status_code, 204)
