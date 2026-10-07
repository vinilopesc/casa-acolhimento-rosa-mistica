"""Comandos de importação: planilha de controle financeiro e extrato bancário."""

import tempfile
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from core.tests.fabricas import criar_admin, criar_usuario
from financeiro.models import AlteracaoFinanceira, Categoria, Conta, Contato, Lancamento, MovimentoBancario

from .fabricas import confeitaria, planilha_controle, planilha_sicoob

LINHAS_SETEMBRO = [
    (date(2026, 9, 2), 350.0, None, "PIX", "Rita", "Vendas no varejo"),
    (date(2026, 9, 3), None, 89.9, "Cartão crédito", "Atacadão", "Matéria-prima"),
    (None, 120.0, None, "Dinheiro", "Paula (revenda de bolos)", "Vendas por revendedora"),  # sem data
    (date(2026, 9, 20), 75.5, None, "Débito à receber", "Paróquia São José", "Vendas na igreja"),
    (date(2026, 9, 25), None, 40.0, "PIX", "Confeitaria (embalagens de Natal)", "Embalagens"),
    (date(2026, 9, 28), None, 15.0, "Boleto", "Gráfica Nova", "Impressos"),  # categoria nova
]


class ImportarPlanilhaFinanceiraTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = criar_admin()

    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.arquivo = Path(self.pasta.name) / "controle.xlsx"
        self.arquivo.write_bytes(planilha_controle(LINHAS_SETEMBRO))

    def tearDown(self):
        self.pasta.cleanup()

    def _executar(self, *argumentos):
        saida = StringIO()
        call_command("importar_planilha_financeira", str(self.arquivo), "--unidade", "confeitaria", *argumentos,
                     stdout=saida)
        return saida.getvalue()

    def test_simulacao_nao_grava(self):
        saida = self._executar()
        self.assertIn("Simulação", saida)
        self.assertIn("receitas R$ 545.50", saida)
        self.assertIn("despesas R$ 144.90", saida)
        self.assertIn("6 novos", saida)
        self.assertFalse(Lancamento.objects.exists())
        self.assertFalse(AlteracaoFinanceira.objects.exists())
        self.assertFalse(Categoria.objects.filter(nome="Impressos").exists())

    def test_confirmar_grava_os_lancamentos(self):
        saida = self._executar("--confirmar")
        self.assertIn("6 lançamento(s) gravado(s) em Confeitaria", saida)
        lancamentos = Lancamento.objects.filter(unidade=confeitaria())
        self.assertEqual(lancamentos.count(), 6)
        self.assertTrue(all(l.origem == Lancamento.Origem.PLANILHA for l in lancamentos))
        self.assertTrue(all(l.criado_por == self.admin for l in lancamentos))
        receitas = sum(l.valor for l in lancamentos if l.tipo == Lancamento.Tipo.RECEITA)
        despesas = sum(l.valor for l in lancamentos if l.tipo == Lancamento.Tipo.DESPESA)
        self.assertEqual((receitas, despesas), (Decimal("545.50"), Decimal("144.90")))
        self.assertEqual(AlteracaoFinanceira.objects.filter(acao=AlteracaoFinanceira.Acao.CRIACAO).count(), 6)

        venda = lancamentos.get(valor=Decimal("350.00"))
        self.assertEqual(venda.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(venda.data_pagamento, date(2026, 9, 2))
        self.assertEqual(venda.forma_pagamento, Lancamento.FormaPagamento.PIX)
        self.assertEqual(venda.categoria.nome, "Vendas no varejo")
        self.assertEqual(venda.contato.nome, "Rita")
        self.assertEqual(venda.descricao, "")

        compra = lancamentos.get(valor=Decimal("89.90"))
        self.assertEqual(compra.forma_pagamento, Lancamento.FormaPagamento.CARTAO_CREDITO)
        self.assertEqual(compra.contato.tipo, Contato.Tipo.FORNECEDOR)

        embalagens = lancamentos.get(valor=Decimal("40.00"))
        self.assertIsNone(embalagens.contato)
        self.assertEqual(embalagens.descricao, "Embalagens de Natal")

        nova = lancamentos.get(valor=Decimal("15.00"))
        self.assertEqual(nova.categoria.nome, "Impressos")
        self.assertEqual(nova.categoria.tipo, Categoria.Tipo.DESPESA)

    def test_linha_sem_data_vai_para_o_ultimo_dia_do_mes(self):
        self._executar("--confirmar")
        sem_data = Lancamento.objects.get(valor=Decimal("120.00"))
        self.assertEqual(sem_data.data, date(2026, 9, 30))
        self.assertIn("último dia do mês", sem_data.observacoes)
        self.assertEqual(sem_data.contato.nome, "Paula")
        self.assertEqual(sem_data.descricao, "Revenda de bolos")

    def test_debito_a_receber_vira_pendente(self):
        self._executar("--confirmar")
        pendente = Lancamento.objects.get(valor=Decimal("75.50"))
        self.assertEqual(pendente.tipo, Lancamento.Tipo.RECEITA)
        self.assertEqual(pendente.situacao, Lancamento.Situacao.PENDENTE)
        self.assertEqual(pendente.vencimento, date(2026, 9, 20))
        self.assertIsNone(pendente.data_pagamento)
        self.assertIn("Débito à receber", pendente.observacoes)

    def test_reimportar_nao_duplica(self):
        self._executar("--confirmar")
        saida = self._executar("--confirmar")
        self.assertIn("0 novos", saida)
        self.assertIn("6 já importados", saida)
        self.assertEqual(Lancamento.objects.count(), 6)

    def test_filtro_por_aba(self):
        saida = self._executar("--aba", "Lançam set2026", "--confirmar")
        self.assertIn("Lançam set2026", saida)
        with self.assertRaises(CommandError):
            self._executar("--aba", "Inexistente")

    def test_erros_de_parametros(self):
        with self.assertRaisesMessage(CommandError, "Unidade não encontrada"):
            call_command("importar_planilha_financeira", str(self.arquivo), "--unidade", "Padaria", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "Arquivo não encontrado"):
            call_command("importar_planilha_financeira", "nao-existe.xlsx", "--unidade", "Confeitaria",
                         stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "--usuario"):
            call_command("importar_planilha_financeira", str(self.arquivo), "--unidade", "Confeitaria",
                         "--usuario", "ninguem", stdout=StringIO())

    def test_autor_informado_por_usuario(self):
        autor = criar_usuario("tesouraria", financeiro=True)
        self._executar("--usuario", "tesouraria", "--confirmar")
        self.assertTrue(all(l.criado_por == autor for l in Lancamento.objects.all()))


class ImportarExtratoComandoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = criar_admin()

    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.arquivo = Path(self.pasta.name) / "extrato.xlsx"
        self.arquivo.write_bytes(
            planilha_sicoob([{"data": date(2026, 9, 10), "historico": "PIX RECEBIDO", "credito": 100}])
        )

    def tearDown(self):
        self.pasta.cleanup()

    def test_cria_conta_e_importa(self):
        saida = StringIO()
        call_command(
            "importar_extrato", str(self.arquivo), "--conta", "Sicoob", "--criar-conta", "--saldo-inicial", "1000.00",
            "--data-saldo", "2026-08-31", stdout=saida,
        )
        conta = Conta.objects.get(nome="Sicoob")
        self.assertEqual(conta.saldo_inicial, Decimal("1000.00"))
        self.assertEqual(MovimentoBancario.objects.filter(conta=conta).count(), 1)
        self.assertIn("1 movimentos lidos, 1 novos", saida.getvalue())
        self.assertIn("Saldo final confere", saida.getvalue())

    def test_conta_inexistente_sem_criar(self):
        with self.assertRaisesMessage(CommandError, "Conta não encontrada"):
            call_command("importar_extrato", str(self.arquivo), "--conta", "Nenhuma", stdout=StringIO())
