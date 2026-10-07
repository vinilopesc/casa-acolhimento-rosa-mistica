"""Projeto de vida, objetivos e relatórios mensais (com versões)."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from core.tests.fabricas import criar_admin, criar_usuario
from prontuario import services
from prontuario.forms import RelatorioMensalForm
from prontuario.models import HistoricoAlteracao, Objetivo, ProjetoDeVida, RelatorioMensal, RelatorioVersao

from .fabricas import (
    abrir_acolhimento_simples,
    criar_acolhida,
    criar_relatorio_simples,
    hoje,
    mes_atras,
    registrar_saida_simples,
)


class ProjetoDeVidaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.admin = criar_admin()

    def setUp(self):
        self.acolhida = criar_acolhida()
        self.projeto = services.obter_projeto(self.acolhida, self.usuario)

    def test_obter_projeto_cria_rascunho_uma_unica_vez(self):
        self.assertEqual(self.projeto.status, ProjetoDeVida.Status.RASCUNHO)
        self.assertEqual(services.obter_projeto(self.acolhida, self.usuario).pk, self.projeto.pk)
        self.assertEqual(ProjetoDeVida.objects.filter(acolhida=self.acolhida).count(), 1)
        self.assertEqual(
            HistoricoAlteracao.objects.filter(acolhida=self.acolhida, entidade="Projeto De Vida").count(), 1
        )

    def test_objetivo_concluido_nao_reabre(self):
        objetivo = services.adicionar_objetivo(self.projeto, "Emitir segunda via do RG", self.usuario)
        self.assertFalse(objetivo.concluido)
        objetivo = services.concluir_objetivo(objetivo, self.usuario)
        self.assertTrue(objetivo.concluido)
        self.assertEqual(objetivo.concluido_por, self.usuario)
        self.assertIsNotNone(objetivo.concluido_em)

        objetivo.concluido = False
        with self.assertRaisesMessage(ValidationError, "não pode ser reaberto"):
            objetivo.save()
        self.assertTrue(Objetivo.objects.get(pk=objetivo.pk).concluido)

    def test_concluir_objetivo_duas_vezes_nao_gera_nova_alteracao(self):
        objetivo = services.adicionar_objetivo(self.projeto, "Matricular no EJA", self.usuario)
        services.concluir_objetivo(objetivo, self.usuario)
        total = HistoricoAlteracao.objects.count()
        services.concluir_objetivo(objetivo, self.admin)
        self.assertEqual(HistoricoAlteracao.objects.count(), total)
        objetivo.refresh_from_db()
        self.assertEqual(objetivo.concluido_por, self.usuario)

    def test_somente_superusuario_conclui_o_projeto(self):
        with self.assertRaises(PermissionDenied):
            services.concluir_projeto(self.projeto, self.usuario)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.status, ProjetoDeVida.Status.RASCUNHO)

        projeto = services.concluir_projeto(self.projeto, self.admin)
        self.assertEqual(projeto.status, ProjetoDeVida.Status.COMPLETO)
        self.assertEqual(projeto.concluido_por, self.admin)
        alteracao = HistoricoAlteracao.objects.filter(entidade="Projeto De Vida", usuario=self.admin).get()
        self.assertEqual(alteracao.valores_anteriores["status"], "rascunho")
        self.assertEqual(alteracao.valores_novos["status"], "completo")

    def test_projeto_completo_nao_volta_para_rascunho(self):
        services.concluir_projeto(self.projeto, self.admin)
        projeto = ProjetoDeVida.objects.get(pk=self.projeto.pk)
        projeto.status = ProjetoDeVida.Status.RASCUNHO
        with self.assertRaisesMessage(ValidationError, "não pode voltar para rascunho"):
            projeto.save()
        self.assertEqual(ProjetoDeVida.objects.get(pk=self.projeto.pk).status, ProjetoDeVida.Status.COMPLETO)

    def test_projeto_completo_aceita_novos_objetivos(self):
        services.concluir_projeto(self.projeto, self.admin)
        objetivo = services.adicionar_objetivo(self.projeto, "Nova necessidade: curso de confeitaria", self.usuario)
        self.assertEqual(objetivo.projeto, self.projeto)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.status, ProjetoDeVida.Status.COMPLETO)
        self.assertEqual(self.projeto.objetivos.count(), 1)

    def test_objetivo_vazio_e_recusado(self):
        with self.assertRaises(ValidationError):
            services.adicionar_objetivo(self.projeto, "", self.usuario)


class RelatorioMensalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.outra = criar_usuario("outra")

    def setUp(self):
        self.acolhida = criar_acolhida()
        self.acolhimento = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(6))

    def test_relatorio_aponta_acolhimento_ativo_no_mes(self):
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario)
        self.assertEqual(relatorio.acolhimento, self.acolhimento)
        self.assertEqual(relatorio.mes, mes_atras(2))
        self.assertEqual(relatorio.versao, 1)
        self.assertEqual(relatorio.criado_por, self.usuario)

    def test_relatorio_de_mes_sem_acolhimento_fica_sem_vinculo(self):
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(8), self.usuario)
        self.assertIsNone(relatorio.acolhimento)

    def test_um_relatorio_por_acolhida_e_mes(self):
        criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario)
        with self.assertRaises(ValidationError):
            criar_relatorio_simples(self.acolhida, mes_atras(2, dia=15), self.outra)
        self.assertEqual(RelatorioMensal.objects.filter(acolhida=self.acolhida).count(), 1)
        # Outra acolhida pode ter relatório no mesmo mês.
        outra_acolhida = criar_acolhida("Outra Pessoa")
        criar_relatorio_simples(outra_acolhida, mes_atras(2), self.usuario)

    def test_formulario_rejeita_mes_duplicado_e_mes_futuro(self):
        criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario)
        form = RelatorioMensalForm(
            {"mes": mes_atras(2).strftime("%Y-%m"), "resumo": "x"}, acolhida=self.acolhida
        )
        self.assertFalse(form.is_valid())
        self.assertIn("Já existe relatório", form.errors["mes"][0])

        atual = hoje()
        indice = atual.year * 12 + atual.month  # mês seguinte (0-based + 1)
        proximo = f"{indice // 12:04d}-{indice % 12 + 1:02d}"
        form = RelatorioMensalForm({"mes": proximo, "resumo": "x"}, acolhida=self.acolhida)
        self.assertFalse(form.is_valid())
        self.assertIn("futuro", form.errors["mes"][0])

    def test_formulario_normaliza_para_o_primeiro_dia_e_exige_resumo(self):
        form = RelatorioMensalForm({"mes": mes_atras(1, dia=20).isoformat(), "resumo": "ok"}, acolhida=self.acolhida)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["mes"], mes_atras(1))
        form = RelatorioMensalForm({"mes": hoje().strftime("%Y-%m"), "resumo": ""}, acolhida=self.acolhida)
        self.assertFalse(form.is_valid())
        self.assertIn("resumo", form.errors)

    def test_correcao_cria_versao_com_valores_anterior_e_novo(self):
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario, resumo="Resumo original")
        corrigido = services.corrigir_relatorio(
            relatorio,
            mes_atras(2),
            {"acompanhamento_realizado": "Atendimento individual.", "encaminhamentos": "CRAS", "resumo": "Resumo novo"},
            self.outra,
        )
        self.assertEqual(corrigido.versao, 2)
        self.assertEqual(corrigido.atualizado_por, self.outra)
        self.assertEqual(corrigido.criado_por, self.usuario)
        versao = RelatorioVersao.objects.get(relatorio=relatorio)
        self.assertEqual(versao.numero, 2)
        self.assertEqual(versao.alterado_por, self.outra)
        self.assertEqual(versao.valores_anteriores["Resumo"], "Resumo original")
        self.assertEqual(versao.valores_novos["Resumo"], "Resumo novo")
        self.assertEqual(versao.valores_anteriores["Encaminhamentos"], "")
        self.assertEqual(versao.valores_novos["Encaminhamentos"], "CRAS")

        # Nova correção incrementa de novo.
        corrigido = services.corrigir_relatorio(
            corrigido,
            mes_atras(2),
            {"acompanhamento_realizado": "", "encaminhamentos": "CRAS", "resumo": "Resumo novo"},
            self.usuario,
        )
        self.assertEqual(corrigido.versao, 3)
        self.assertEqual(list(relatorio.historico_versoes.values_list("numero", flat=True)), [3, 2])

    def test_correcao_sem_mudanca_nao_cria_versao(self):
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario, resumo="Igual")
        services.corrigir_relatorio(
            relatorio,
            mes_atras(2),
            {"acompanhamento_realizado": "Atendimento individual.", "encaminhamentos": "", "resumo": "Igual"},
            self.usuario,
        )
        relatorio.refresh_from_db()
        self.assertEqual(relatorio.versao, 1)
        self.assertFalse(RelatorioVersao.objects.exists())

    def test_vinculo_recalculado_quando_ha_retorno_no_mesmo_mes(self):
        # Saída no dia 10 e retorno no dia 20 do mesmo mês (M-2): o relatório desse mês
        # passa a apontar para o acolhimento iniciado mais recentemente.
        registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(2, dia=10))
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(2), self.usuario)
        self.assertEqual(relatorio.acolhimento, self.acolhimento)

        retorno = abrir_acolhimento_simples(self.acolhida, self.outra, mes_atras(2, dia=20))
        relatorio.refresh_from_db()
        self.assertEqual(relatorio.acolhimento, retorno)
        self.assertEqual(relatorio.versao, 2)
        self.assertEqual(relatorio.atualizado_por, self.outra)
        versao = relatorio.historico_versoes.get()
        self.assertEqual(versao.valores_anteriores["Acolhimento"], self.acolhimento.pk)
        self.assertEqual(versao.valores_novos["Acolhimento"], retorno.pk)
        self.assertTrue(
            HistoricoAlteracao.objects.filter(entidade="Relatório Mensal", entidade_id=relatorio.pk, usuario=self.outra)
            .exists()
        )

        # Corrigir a data do retorno para o mês seguinte devolve o vínculo ao 1º acolhimento.
        services.corrigir_acolhimento(retorno, {"data_entrada": mes_atras(1, dia=5)}, self.usuario)
        relatorio.refresh_from_db()
        self.assertEqual(relatorio.acolhimento, self.acolhimento)
        self.assertEqual(relatorio.versao, 3)

    def test_correcao_de_saida_recalcula_vinculo(self):
        # Relatório de M-1 sem acolhimento ativo (saída em M-2) ganha vínculo se a saída for corrigida para M-1.
        registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(2, dia=10))
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(1), self.usuario)
        self.assertIsNone(relatorio.acolhimento)
        services.corrigir_saida(
            self.acolhimento, mes_atras(1, dia=3), "", list(self.acolhimento.motivos_saida.all()), self.usuario
        )
        relatorio.refresh_from_db()
        self.assertEqual(relatorio.acolhimento, self.acolhimento)
        self.assertEqual(relatorio.versao, 2)

    def test_mudar_o_mes_na_correcao_recalcula_o_vinculo(self):
        relatorio = criar_relatorio_simples(self.acolhida, mes_atras(8), self.usuario)
        self.assertIsNone(relatorio.acolhimento)
        relatorio = services.corrigir_relatorio(
            relatorio,
            mes_atras(3),
            {"acompanhamento_realizado": "", "encaminhamentos": "", "resumo": "Mês corrigido"},
            self.usuario,
        )
        self.assertEqual(relatorio.mes, mes_atras(3))
        self.assertEqual(relatorio.acolhimento, self.acolhimento)
        versao = relatorio.historico_versoes.get()
        self.assertEqual(versao.valores_anteriores["Mês de referência"], mes_atras(8).isoformat())
        self.assertEqual(versao.valores_novos["Mês de referência"], mes_atras(3).isoformat())
