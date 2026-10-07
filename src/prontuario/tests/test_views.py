"""Fluxos do prontuário pelas telas (Client), incluindo registro de acessos e exportações."""

import time
from io import BytesIO

from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from core.models import EventoAcesso
from core.tests.fabricas import criar_admin, criar_usuario
from prontuario import services
from prontuario.forms import MotivoSaidaForm
from prontuario.models import (
    Acolhida,
    Acolhimento,
    HistoricoInicial,
    MotivoSaida,
    Objetivo,
    ProjetoDeVida,
    RelatorioMensal,
    RelatorioVersao,
)
from prontuario.views import INTERVALO_REGISTRO_CONSULTA

from .fabricas import (
    abrir_acolhimento_simples,
    criar_acolhida,
    criar_relatorio_simples,
    hoje,
    mes_atras,
    motivo_padrao,
    registrar_saida_simples,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ABAS = ["resumo", "historico", "acolhimentos", "projeto", "relatorios", "alteracoes"]


def dados_nova_acolhida(**extra):
    dados = {
        "nome_completo": "Maria Teste da Silva",
        "nome_social": "",
        "idade_informada": "35",
        "cpf": "52998224725",
        "nacionalidade": "Brasileira",
        "escolaridade": "Médio completo",
        "data_entrada": mes_atras(3).isoformat(),
        "forma_encaminhamento": "CREAS",
        "situacao_documentacao": "parcial",
        "relato_inicial": "Chegou encaminhada pelo CREAS, sem documentos.",
        "demanda_inicial": "Moradia",
    }
    dados.update(extra)
    return dados


class FluxoCompletoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.admin = criar_admin()

    def setUp(self):
        self.client.force_login(self.usuario)

    def _cadastrar(self, **extra):
        resposta = self.client.post(reverse("prontuario:acolhida_nova"), dados_nova_acolhida(**extra))
        acolhida = Acolhida.objects.get(nome_completo=extra.get("nome_completo", "Maria Teste da Silva"))
        self.assertRedirects(resposta, reverse("prontuario:acolhida_detalhe", args=[acolhida.pk]))
        return acolhida

    def test_fluxo_completo_do_prontuario(self):
        self.assertEqual(self.client.get(reverse("prontuario:acolhida_nova"), {"nome": "Maria"}).status_code, 200)

        # 1. Cadastro com entrada e histórico inicial.
        acolhida = self._cadastrar()
        self.assertEqual(acolhida.cpf, "529.982.247-25")
        acolhimento = acolhida.acolhimentos.get()
        self.assertTrue(acolhimento.aberto)
        self.assertEqual(acolhimento.situacao_documentacao, "parcial")
        self.assertEqual(acolhimento.criado_por, self.usuario)
        self.assertEqual(acolhida.historico_inicial.relato_inicial, "Chegou encaminhada pelo CREAS, sem documentos.")
        self.assertEqual(acolhida.historico_alteracoes.filter(entidade="Acolhida").count(), 1)

        # 2. Prontuário em cada aba.
        url = reverse("prontuario:acolhida_detalhe", args=[acolhida.pk])
        for aba in ABAS:
            with self.subTest(aba=aba):
                resposta = self.client.get(url, {"aba": aba})
                self.assertEqual(resposta.status_code, 200)
                self.assertEqual(resposta.context["aba"], aba)
        self.assertEqual(self.client.get(url, {"aba": "inexistente"}).context["aba"], "resumo")

        # 3. Saída.
        url_saida = reverse("prontuario:acolhimento_saida", args=[acolhimento.pk])
        self.assertEqual(self.client.get(url_saida).status_code, 200)
        resposta = self.client.post(
            url_saida,
            {"data_saida": mes_atras(2).isoformat(), "motivos": [motivo_padrao().pk], "observacoes_saida": "Família"},
        )
        self.assertRedirects(resposta, url)
        acolhimento.refresh_from_db()
        self.assertEqual(acolhimento.data_saida, mes_atras(2))
        self.assertRedirects(self.client.get(url_saida), url)  # já encerrado

        # 4. Retorno: novo acolhimento e histórico inicial atualizado (sem criar outro).
        url_retorno = reverse("prontuario:acolhimento_entrada", args=[acolhida.pk])
        self.assertEqual(self.client.get(url_retorno).status_code, 200)
        resposta = self.client.post(
            url_retorno,
            {"data_entrada": mes_atras(1).isoformat(), "relato_inicial": "Retornou após conflito familiar."},
        )
        self.assertRedirects(resposta, url)
        self.assertEqual(acolhida.acolhimentos.count(), 2)
        self.assertEqual(HistoricoInicial.objects.filter(acolhida=acolhida).count(), 1)
        self.assertEqual(HistoricoInicial.objects.get(acolhida=acolhida).relato_inicial, "Retornou após conflito familiar.")
        # Com acolhimento aberto, a tela de retorno volta para o prontuário.
        self.assertRedirects(self.client.get(url_retorno), url)

        # 5. Relatório novo, detalhe e correção.
        url_novo = reverse("prontuario:relatorio_novo", args=[acolhida.pk])
        self.assertEqual(self.client.get(url_novo).status_code, 200)
        mes = mes_atras(1).strftime("%Y-%m")
        resposta = self.client.post(
            url_novo, {"mes": mes, "acompanhamento_realizado": "Atendimento", "encaminhamentos": "", "resumo": "Bem"}
        )
        relatorio = RelatorioMensal.objects.get(acolhida=acolhida)
        self.assertRedirects(resposta, reverse("prontuario:relatorio_detalhe", args=[relatorio.pk]))
        self.assertEqual(relatorio.acolhimento, acolhida.acolhimentos.get(data_saida__isnull=True))
        self.assertEqual(self.client.get(reverse("prontuario:relatorio_detalhe", args=[relatorio.pk])).status_code, 200)
        # Pedir um relatório novo para um mês que já tem relatório leva à correção.
        self.assertRedirects(
            self.client.get(url_novo, {"mes": mes}), reverse("prontuario:relatorio_editar", args=[relatorio.pk])
        )
        url_editar = reverse("prontuario:relatorio_editar", args=[relatorio.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        resposta = self.client.post(
            url_editar, {"mes": mes, "acompanhamento_realizado": "Atendimento", "encaminhamentos": "CRAS", "resumo": "Melhor"}
        )
        self.assertRedirects(resposta, reverse("prontuario:relatorio_detalhe", args=[relatorio.pk]))
        relatorio.refresh_from_db()
        self.assertEqual((relatorio.versao, relatorio.resumo), (2, "Melhor"))
        self.assertEqual(RelatorioVersao.objects.filter(relatorio=relatorio).count(), 1)

        # 6. Todas as abas continuam abrindo com o histórico completo.
        for aba in ABAS:
            with self.subTest(aba=aba, etapa="final"):
                self.assertEqual(self.client.get(url, {"aba": aba}).status_code, 200)

    def test_cadastro_invalido_nao_grava_nada(self):
        amanha = hoje().toordinal() + 1
        from datetime import date

        resposta = self.client.post(
            reverse("prontuario:acolhida_nova"),
            dados_nova_acolhida(data_entrada=date.fromordinal(amanha).isoformat(), cpf="123.456.789-00", relato_inicial=""),
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("cpf", resposta.context["acolhida_form"].errors)
        self.assertIn("relato_inicial", resposta.context["historico_form"].errors)
        self.assertFalse(Acolhida.objects.exists())
        self.assertFalse(Acolhimento.objects.exists())

    def test_idade_manual_com_data_de_nascimento_e_recusada(self):
        resposta = self.client.post(
            reverse("prontuario:acolhida_nova"), dados_nova_acolhida(data_nascimento=mes_atras(360).isoformat())
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("idade_informada", resposta.context["acolhida_form"].errors)
        self.assertFalse(Acolhida.objects.exists())

    def test_saida_sem_motivo_mostra_erro(self):
        acolhida = self._cadastrar()
        acolhimento = acolhida.acolhimentos.get()
        resposta = self.client.post(
            reverse("prontuario:acolhimento_saida", args=[acolhimento.pk]), {"data_saida": mes_atras(1).isoformat()}
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("motivos", resposta.context["form"].errors)
        acolhimento.refresh_from_db()
        self.assertTrue(acolhimento.aberto)

    def test_retorno_antes_da_ultima_saida_mostra_erro(self):
        acolhida = self._cadastrar()
        registrar_saida_simples(acolhida.acolhimentos.get(), self.usuario, mes_atras(1, dia=20))
        resposta = self.client.post(
            reverse("prontuario:acolhimento_entrada", args=[acolhida.pk]),
            {"data_entrada": mes_atras(1, dia=10).isoformat(), "relato_inicial": "Retorno"},
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("não pode anteceder", str(resposta.context["entrada_form"].non_field_errors()))
        self.assertEqual(acolhida.acolhimentos.count(), 1)

    def test_correcoes_pelas_telas(self):
        acolhida = self._cadastrar()
        acolhimento = acolhida.acolhimentos.get()

        url = reverse("prontuario:acolhida_editar", args=[acolhida.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        resposta = self.client.post(url, {"nome_completo": "Maria Teste da Silva", "nome_social": "Mari"})
        self.assertRedirects(resposta, reverse("prontuario:acolhida_detalhe", args=[acolhida.pk]))
        acolhida.refresh_from_db()
        self.assertEqual(acolhida.nome_exibicao, "Mari")

        url = reverse("prontuario:historico_inicial_editar", args=[acolhida.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"relato_inicial": "Relato revisado", "situacao_social": "Rede frágil"})
        self.assertEqual(HistoricoInicial.objects.get(acolhida=acolhida).situacao_social, "Rede frágil")

        url = reverse("prontuario:acolhimento_editar", args=[acolhimento.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"data_entrada": mes_atras(4).isoformat(), "situacao_documentacao": "completa"})
        acolhimento.refresh_from_db()
        self.assertEqual((acolhimento.data_entrada, acolhimento.situacao_documentacao), (mes_atras(4), "completa"))

        registrar_saida_simples(acolhimento, self.usuario, mes_atras(2))
        url = reverse("prontuario:acolhimento_saida_editar", args=[acolhimento.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        outro = MotivoSaida.objects.get(descricao="Outro motivo")
        self.client.post(url, {"data_saida": mes_atras(2, dia=5).isoformat(), "motivos": [outro.pk]})
        acolhimento.refresh_from_db()
        self.assertEqual(acolhimento.data_saida, mes_atras(2, dia=5))
        self.assertEqual(list(acolhimento.motivos_saida.all()), [outro])

        # Desfazer saída: equipe sem administração não consegue; administradora sim.
        url = reverse("prontuario:acolhimento_desfazer_saida", args=[acolhimento.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        acolhimento.refresh_from_db()
        self.assertFalse(acolhimento.aberto)
        self.client.force_login(self.admin)
        self.client.post(url)
        acolhimento.refresh_from_db()
        self.assertTrue(acolhimento.aberto)

    def test_projeto_de_vida_pelas_telas(self):
        acolhida = self._cadastrar()
        url_projeto = reverse("prontuario:acolhida_detalhe", args=[acolhida.pk]) + "?aba=projeto"
        resposta = self.client.post(reverse("prontuario:objetivo_adicionar", args=[acolhida.pk]), {"descricao": " "})
        self.assertRedirects(resposta, url_projeto)
        self.assertFalse(Objetivo.objects.exists())

        self.client.post(reverse("prontuario:objetivo_adicionar", args=[acolhida.pk]), {"descricao": "Emitir RG"})
        objetivo = Objetivo.objects.get()
        self.client.post(reverse("prontuario:objetivo_concluir", args=[objetivo.pk]))
        objetivo.refresh_from_db()
        self.assertTrue(objetivo.concluido)

        projeto = ProjetoDeVida.objects.get(acolhida=acolhida)
        self.client.post(reverse("prontuario:projeto_concluir", args=[projeto.pk]))
        projeto.refresh_from_db()
        self.assertEqual(projeto.status, ProjetoDeVida.Status.RASCUNHO)

        self.client.force_login(self.admin)
        self.client.post(reverse("prontuario:projeto_concluir", args=[projeto.pk]))
        projeto.refresh_from_db()
        self.assertEqual(projeto.status, ProjetoDeVida.Status.COMPLETO)
        self.client.post(reverse("prontuario:objetivo_adicionar", args=[acolhida.pk]), {"descricao": "Novo objetivo"})
        self.assertEqual(projeto.objetivos.count(), 2)
        self.assertEqual(self.client.get(url_projeto).status_code, 200)


class ListasIndicadoresEExportacoesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.admin = criar_admin()
        cls.ana = criar_acolhida("Ana Lima", data_nascimento=mes_atras(12 * 40))
        a1 = abrir_acolhimento_simples(cls.ana, cls.usuario, mes_atras(5), situacao_documentacao="ausente")
        registrar_saida_simples(a1, cls.usuario, mes_atras(3))
        abrir_acolhimento_simples(cls.ana, cls.usuario, mes_atras(1))
        cls.bia = criar_acolhida("Bia Souza")
        abrir_acolhimento_simples(cls.bia, cls.usuario, mes_atras(2))
        criar_relatorio_simples(cls.ana, mes_atras(1), cls.usuario, resumo="=HYPERLINK(\"http://x\")")
        criar_relatorio_simples(cls.bia, mes_atras(2), cls.usuario)

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_painel(self):
        resposta = self.client.get(reverse("prontuario:painel"))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["total_presentes"], 2)
        self.assertNotIn("financeiro", resposta.context)
        # Com acesso ao financeiro, o painel mostra o resumo do mês.
        self.client.force_login(self.admin)
        resposta = self.client.get(reverse("prontuario:painel"))
        self.assertIn("financeiro", resposta.context)

    def test_lista_de_acolhidas_com_filtros(self):
        url = reverse("prontuario:acolhida_lista")
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["contagens"], {"todas": 2, "na_casa": 2, "egressas": 0})
        resposta = self.client.get(url, {"q": "bia"})
        self.assertEqual([a.pk for a in resposta.context["pagina"]], [self.bia.pk])
        resposta = self.client.get(url, {"q": f"#{self.ana.pk}"})
        self.assertEqual([a.pk for a in resposta.context["pagina"]], [self.ana.pk])
        for situacao in ("na-casa", "egressas", "todas"):
            for ordem in ("nome", "recentes", "entrada", "id"):
                with self.subTest(situacao=situacao, ordem=ordem):
                    self.assertEqual(self.client.get(url, {"situacao": situacao, "ordem": ordem}).status_code, 200)

    def test_lista_de_relatorios_com_filtros_e_pendentes(self):
        url = reverse("prontuario:relatorio_lista")
        resposta = self.client.get(url, {"inicio": mes_atras(2).isoformat(), "fim": hoje().isoformat()})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.context["pagina"].object_list), 2)
        resposta = self.client.get(
            url, {"inicio": mes_atras(2).isoformat(), "fim": hoje().isoformat(), "acolhida": f"#{self.bia.pk}"}
        )
        self.assertEqual([r.acolhida_id for r in resposta.context["pagina"]], [self.bia.pk])
        # Datas invertidas são trocadas; datas inválidas caem no padrão.
        resposta = self.client.get(url, {"inicio": hoje().isoformat(), "fim": mes_atras(2).isoformat()})
        self.assertEqual(resposta.context["inicio_periodo"], mes_atras(2))
        self.assertEqual(self.client.get(url, {"inicio": "31/02/2026"}).status_code, 200)
        resposta = self.client.get(url, {"pendentes": "1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.context["pendentes"]), 2)

    def test_indicadores(self):
        url = reverse("prontuario:indicadores")
        resposta = self.client.get(url, {"inicio": mes_atras(5).isoformat(), "fim": hoje().isoformat()})
        self.assertEqual(resposta.status_code, 200)
        numeros = {n["rotulo"]: n["valor"] for n in resposta.context["numeros"]}
        self.assertEqual(numeros["Entradas no período"], 3)
        resposta = self.client.get(url, {"acolhida": str(self.bia.pk)})
        self.assertEqual(resposta.context["acolhida_selecionada"], self.bia)

    def test_exportacao_de_relatorios_em_xlsx(self):
        resposta = self.client.get(
            reverse("prontuario:relatorio_exportar"), {"inicio": mes_atras(5).isoformat(), "fim": hoje().isoformat()}
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], XLSX)
        self.assertIn("attachment;", resposta["Content-Disposition"])
        livro = load_workbook(BytesIO(resposta.content))
        self.assertEqual(livro.sheetnames, ["Relatórios", "Entradas e saídas"])
        resumos = [linha[5] for linha in livro["Relatórios"].iter_rows(min_row=5, values_only=True)]
        # O texto que parece fórmula é exportado como texto.
        self.assertIn("'=HYPERLINK(\"http://x\")", resumos)
        evento = EventoAcesso.objects.get(tipo=EventoAcesso.Tipo.EXPORTACAO)
        self.assertEqual(evento.usuario, self.usuario)

    def test_exportacao_da_lista_de_acolhidas(self):
        egressa = criar_acolhida("Carla Egressa")
        registrar_saida_simples(abrir_acolhimento_simples(egressa, self.usuario, mes_atras(4)), self.usuario,
                                mes_atras(3))
        url = reverse("prontuario:acolhida_exportar")
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], XLSX)
        planilha = load_workbook(BytesIO(resposta.content))["Acolhidas"]
        linhas = list(planilha.iter_rows(min_row=5, values_only=True))
        situacoes = {linha[1]: linha[9] for linha in linhas}
        self.assertEqual(situacoes, {"Ana Lima": "Na Casa", "Bia Souza": "Na Casa", "Carla Egressa": "Egressa"})
        passagens = {linha[1]: linha[12] for linha in linhas}
        self.assertEqual(passagens["Ana Lima"], 2)

        resposta = self.client.get(url, {"situacao": "egressas"})
        linhas = list(load_workbook(BytesIO(resposta.content))["Acolhidas"].iter_rows(min_row=5, values_only=True))
        self.assertEqual([linha[1] for linha in linhas], ["Carla Egressa"])
        eventos = EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.EXPORTACAO, usuario=self.usuario)
        self.assertEqual(eventos.count(), 2)
        self.assertIn("egressas", eventos.first().detalhe)

    def test_exportacao_de_indicadores_em_xlsx(self):
        resposta = self.client.get(reverse("prontuario:indicadores_exportar"), {"acolhida": str(self.ana.pk)})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], XLSX)
        livro = load_workbook(BytesIO(resposta.content))
        self.assertEqual(livro.sheetnames, ["Indicadores", "Perfil", "Série mensal"])
        evento = EventoAcesso.objects.get(tipo=EventoAcesso.Tipo.EXPORTACAO)
        self.assertEqual(evento.acolhida, self.ana)

    def test_impressao_registra_evento_sempre(self):
        url = reverse("prontuario:acolhida_imprimir", args=[self.ana.pk])
        for _ in range(2):
            resposta = self.client.get(url)
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(resposta, "Ana Lima")
        self.assertEqual(
            EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.PRONTUARIO_IMPRESSO, acolhida=self.ana).count(), 2
        )

    def test_lista_de_motivos_de_saida_abre(self):
        # Regressão: a anotação "usos" conflitava com a relação reversa MotivoSaidaUsado.motivo
        # (related_name="usos") e a página respondia 500. Corrigido renomeando a anotação.
        url = reverse("prontuario:motivo_lista")
        self.assertEqual(self.client.get(url).status_code, 200)
        resposta = self.client.post(url, {"descricao": "reintegração FAMILIAR"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("descricao", resposta.context["form"].errors)

    def test_motivos_de_saida_cadastrar_editar_e_alternar(self):
        url = reverse("prontuario:motivo_lista")
        resposta = self.client.post(url, {"descricao": "  Mudança   de cidade "})
        self.assertRedirects(resposta, url, fetch_redirect_response=False)
        motivo = MotivoSaida.objects.get(descricao="Mudança de cidade")
        # Descrição repetida (sem diferenciar maiúsculas) é recusada pelo formulário.
        form = MotivoSaidaForm({"descricao": "mudança de cidade"})
        self.assertFalse(form.is_valid())
        self.assertIn("descricao", form.errors)

        url_editar = reverse("prontuario:motivo_editar", args=[motivo.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        self.client.post(url_editar, {"descricao": "Mudou de cidade"})
        motivo.refresh_from_db()
        self.assertEqual(motivo.descricao, "Mudou de cidade")

        self.client.post(reverse("prontuario:motivo_alternar", args=[motivo.pk]))
        motivo.refresh_from_db()
        self.assertFalse(motivo.ativo)
        self.client.post(reverse("prontuario:motivo_alternar", args=[motivo.pk]))
        motivo.refresh_from_db()
        self.assertTrue(motivo.ativo)


class RegistroDeConsultaTests(TestCase):
    """A consulta ao prontuário gera no máximo um evento a cada 30 minutos por sessão (ADR 0008)."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.ana = criar_acolhida("Ana Lima")
        cls.bia = criar_acolhida("Bia Souza")
        abrir_acolhimento_simples(cls.ana, cls.usuario, mes_atras(2))

    def setUp(self):
        self.client.force_login(self.usuario)

    def _consultas(self, acolhida):
        return EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.PRONTUARIO_CONSULTADO, acolhida=acolhida)

    def test_consulta_gera_evento_uma_vez_a_cada_30_minutos(self):
        url = reverse("prontuario:acolhida_detalhe", args=[self.ana.pk])
        for aba in ABAS:
            self.client.get(url, {"aba": aba})
        self.assertEqual(self._consultas(self.ana).count(), 1)
        evento = self._consultas(self.ana).get()
        self.assertEqual(evento.usuario, self.usuario)
        self.assertEqual(evento.ip, "127.0.0.1")

        # Simula a passagem de mais de 30 minutos desde o último registro nesta sessão.
        sessao = self.client.session
        sessao["consultas_prontuario"][str(self.ana.pk)] = time.time() - INTERVALO_REGISTRO_CONSULTA - 1
        sessao.save()
        self.client.get(url)
        self.assertEqual(self._consultas(self.ana).count(), 2)
        self.client.get(url)
        self.assertEqual(self._consultas(self.ana).count(), 2)

    def test_cada_prontuario_e_cada_sessao_contam_separadamente(self):
        self.client.get(reverse("prontuario:acolhida_detalhe", args=[self.ana.pk]))
        self.client.get(reverse("prontuario:acolhida_detalhe", args=[self.bia.pk]))
        self.assertEqual(self._consultas(self.ana).count(), 1)
        self.assertEqual(self._consultas(self.bia).count(), 1)

        outra_sessao = self.client_class()
        outra_sessao.force_login(self.usuario)
        outra_sessao.get(reverse("prontuario:acolhida_detalhe", args=[self.ana.pk]))
        self.assertEqual(self._consultas(self.ana).count(), 2)

    def test_telas_de_edicao_tambem_registram_a_consulta(self):
        acolhimento = self.ana.acolhimentos.get()
        urls = [
            reverse("prontuario:acolhida_editar", args=[self.ana.pk]),
            reverse("prontuario:historico_inicial_editar", args=[self.ana.pk]),
            reverse("prontuario:acolhimento_editar", args=[acolhimento.pk]),
            reverse("prontuario:acolhimento_saida", args=[acolhimento.pk]),
            reverse("prontuario:relatorio_novo", args=[self.ana.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                outra_sessao = self.client_class()
                outra_sessao.force_login(self.usuario)
                antes = self._consultas(self.ana).count()
                self.assertEqual(outra_sessao.get(url).status_code, 200)
                self.assertEqual(self._consultas(self.ana).count(), antes + 1)

    def test_detalhe_do_relatorio_conta_como_consulta(self):
        relatorio = criar_relatorio_simples(self.ana, mes_atras(1), self.usuario)
        self.client.get(reverse("prontuario:relatorio_detalhe", args=[relatorio.pk]))
        self.client.get(reverse("prontuario:acolhida_detalhe", args=[self.ana.pk]))
        self.assertEqual(self._consultas(self.ana).count(), 1)

    def test_prontuario_inexistente_responde_404_sem_evento(self):
        resposta = self.client.get(reverse("prontuario:acolhida_detalhe", args=[999999]))
        self.assertEqual(resposta.status_code, 404)
        self.assertFalse(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.PRONTUARIO_CONSULTADO).exists())

    def test_somente_administradores_veem_o_registro_de_acessos(self):
        self.assertEqual(self.client.get(reverse("equipe:acessos")).status_code, 403)
        self.client.force_login(criar_admin())
        self.client.get(reverse("prontuario:acolhida_detalhe", args=[self.ana.pk]))
        resposta = self.client.get(reverse("equipe:acessos"), {"tipo": "prontuario_consultado"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.context["pagina"].object_list), 1)


class ServicosUsadosPelasTelasTests(TestCase):
    """Garantias extras dos serviços chamados pelas telas."""

    def test_salvar_com_auditoria_exige_validacao(self):
        usuario = criar_usuario()
        acolhida = Acolhida(nome_completo="")
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            services.salvar_com_auditoria(acolhida, usuario)
        self.assertFalse(Acolhida.objects.exists())
