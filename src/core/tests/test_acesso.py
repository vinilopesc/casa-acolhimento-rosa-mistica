from django.test import TestCase
from django.urls import reverse

from prontuario.tests.fabricas import criar_acolhida

from .fabricas import criar_admin, criar_usuario


class AcessoPorModuloTests(TestCase):
    """Middleware de acesso por namespace (ADR 0006)."""

    @classmethod
    def setUpTestData(cls):
        cls.so_prontuario = criar_usuario("prontuario", prontuario=True, financeiro=False)
        cls.so_financeiro = criar_usuario("financeiro", prontuario=False, financeiro=True)
        cls.sem_modulo = criar_usuario("nenhum", prontuario=False, financeiro=False)
        cls.admin = criar_admin()
        cls.acolhida = criar_acolhida()

    def test_usuario_sem_financeiro_recebe_403_no_financeiro(self):
        self.client.force_login(self.so_prontuario)
        for nome in ("financeiro:painel", "financeiro:lancamento_lista", "financeiro:conciliacao", "financeiro:folha"):
            with self.subTest(url=nome):
                self.assertEqual(self.client.get(reverse(nome)).status_code, 403)
        resposta = self.client.get("/financeiro/")
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(resposta, "não tem acesso", status_code=403)

    def test_usuario_sem_prontuario_recebe_403_no_prontuario(self):
        self.client.force_login(self.so_financeiro)
        urls = [
            reverse("prontuario:painel"),
            reverse("prontuario:acolhida_lista"),
            reverse("prontuario:acolhida_nova"),
            reverse("prontuario:acolhida_detalhe", args=[self.acolhida.pk]),
            reverse("prontuario:relatorio_lista"),
            reverse("prontuario:indicadores"),
            reverse("prontuario:motivo_lista"),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_post_sem_acesso_tambem_e_bloqueado(self):
        self.client.force_login(self.so_financeiro)
        resposta = self.client.post(reverse("prontuario:motivo_lista"), {"descricao": "Novo motivo"})
        self.assertEqual(resposta.status_code, 403)

    def test_usuario_com_acesso_entra_nos_modulos(self):
        self.client.force_login(self.so_financeiro)
        self.assertEqual(self.client.get(reverse("financeiro:painel")).status_code, 200)
        self.client.force_login(self.so_prontuario)
        self.assertEqual(self.client.get(reverse("prontuario:painel")).status_code, 200)

    def test_nao_administrador_recebe_403_na_equipe(self):
        self.client.force_login(self.so_prontuario)
        for url in (
            reverse("equipe:lista"),
            reverse("equipe:nova"),
            reverse("equipe:acessos"),
            reverse("equipe:editar", args=[self.admin.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        resposta = self.client.post(reverse("equipe:situacao", args=[self.admin.pk]))
        self.assertEqual(resposta.status_code, 403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_administrador_acessa_tudo(self):
        self.client.force_login(self.admin)
        for url in (reverse("equipe:lista"), reverse("financeiro:painel"), reverse("prontuario:painel")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_conta_desativada_perde_acesso_aos_modulos(self):
        usuario = criar_usuario("desativada")
        usuario.is_active = False
        self.assertFalse(usuario.tem_acesso("prontuario"))
        self.assertFalse(usuario.tem_acesso("financeiro"))

    def test_funcao_da_equipe_nao_altera_permissoes(self):
        gestora = criar_usuario("funcao", funcao_equipe="Gestora")
        self.assertTrue(gestora.tem_acesso("prontuario"))
        self.assertFalse(gestora.tem_acesso("financeiro"))
        self.assertFalse(gestora.tem_acesso("administracao"))

    def test_anonimo_e_redirecionado_para_o_login(self):
        for url in ("/", "/financeiro/", reverse("prontuario:painel"), reverse("equipe:lista"), "/busca/?q=a"):
            with self.subTest(url=url):
                resposta = self.client.get(url)
                self.assertEqual(resposta.status_code, 302)
                self.assertTrue(resposta["Location"].startswith("/entrar/"), resposta["Location"])

    def test_saude_responde_sem_login(self):
        resposta = self.client.get(reverse("saude"))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"status": "ok"})

    def test_favicon_responde_sem_login(self):
        resposta = self.client.get("/favicon.ico")
        self.assertEqual(resposta.status_code, 301)
        self.assertTrue(resposta["Location"].endswith("core/img/favicon.svg"))

    def test_administracao_tecnica_pode_ser_desligada(self):
        import importlib

        import config.urls
        from django.test import override_settings
        from django.urls import clear_url_caches

        try:
            with override_settings(ADMIN_HABILITADO=False):
                rotas = [str(p.pattern) for p in importlib.reload(config.urls).urlpatterns]
                self.assertNotIn("admin/", rotas)
            with override_settings(ADMIN_HABILITADO=True):
                rotas = [str(p.pattern) for p in importlib.reload(config.urls).urlpatterns]
                self.assertIn("admin/", rotas)
        finally:
            importlib.reload(config.urls)
            clear_url_caches()

    def test_inicio_direciona_conforme_o_modulo(self):
        self.client.force_login(self.so_prontuario)
        self.assertRedirects(self.client.get("/"), reverse("prontuario:painel"))
        self.client.force_login(self.so_financeiro)
        self.assertRedirects(self.client.get("/"), reverse("financeiro:painel"))
        self.client.force_login(self.sem_modulo)
        resposta = self.client.get("/")
        self.assertEqual(resposta.status_code, 200)
        self.assertTemplateUsed(resposta, "core/sem_modulo.html")

    def test_minha_conta_altera_a_propria_senha(self):
        from .fabricas import SENHA_TESTE

        self.client.force_login(self.so_prontuario)
        self.assertEqual(self.client.get(reverse("minha_conta")).status_code, 200)
        nova = "Outra-senha-segura-2026"
        resposta = self.client.post(
            reverse("minha_conta"),
            {"old_password": SENHA_TESTE, "new_password1": nova, "new_password2": nova},
        )
        self.assertRedirects(resposta, reverse("minha_conta"))
        self.so_prontuario.refresh_from_db()
        self.assertTrue(self.so_prontuario.check_password(nova))


class CabecalhosDeSegurancaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario()

    def test_csp_sem_unsafe_inline_em_script_src(self):
        resposta = self.client.get(reverse("login"))
        csp = resposta["Content-Security-Policy"]
        diretivas = {parte.split()[0]: parte.split()[1:] for parte in csp.split("; ")}
        self.assertIn("script-src", diretivas)
        self.assertNotIn("'unsafe-inline'", diretivas["script-src"])
        self.assertEqual(diretivas["frame-ancestors"], ["'none'"])
        self.assertEqual(diretivas["object-src"], ["'none'"])

    def test_x_frame_options_deny(self):
        self.assertEqual(self.client.get(reverse("login"))["X-Frame-Options"], "DENY")
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.get(reverse("prontuario:painel"))["X-Frame-Options"], "DENY")

    def test_paginas_autenticadas_nao_ficam_em_cache(self):
        self.client.force_login(self.usuario)
        resposta = self.client.get(reverse("prontuario:painel"))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("no-store", resposta["Cache-Control"])

    def test_outros_cabecalhos_de_seguranca(self):
        resposta = self.client.get(reverse("login"))
        self.assertIn("camera=()", resposta["Permissions-Policy"])
        self.assertEqual(resposta["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(resposta["X-Content-Type-Options"], "nosniff")
        self.assertEqual(resposta["Referrer-Policy"], "same-origin")

    def test_pagina_403_tambem_recebe_os_cabecalhos(self):
        self.client.force_login(self.usuario)
        resposta = self.client.get(reverse("financeiro:painel"))
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("Content-Security-Policy", resposta)
        self.assertIn("no-store", resposta["Cache-Control"])
