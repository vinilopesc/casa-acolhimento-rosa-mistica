"""Regressões apontadas na revisão de código do financeiro."""

from datetime import date
from decimal import Decimal

from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from core.campos import ValorField, data_iso
from core.tests.fabricas import criar_usuario
from financeiro.forms import ContaForm, LancamentoForm
from financeiro.models import Conta, Lancamento, MovimentoBancario
from financeiro.services import conciliar, reabrir_movimento
from financeiro.selectors import ultimo_dia
from prontuario.tests.fabricas import mes_atras

from .fabricas import casa, criar_conta, criar_lancamento, criar_movimento


class RegressoesBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", prontuario=False, financeiro=True)
        cls.conta = criar_conta()

    def setUp(self):
        self.client.force_login(self.usuario)


class IdentificadoresSemSeparadorDeMilharTests(RegressoesBase):
    def test_numero_inteiro_nao_ganha_ponto_de_milhar(self):
        with translation.override("pt-br"):
            self.assertEqual(Template("{{ n }}").render(Context({"n": 1234})), "1234")

    def test_conciliacao_envia_o_id_do_movimento_so_com_digitos(self):
        criar_movimento(self.conta, mes_atras(1, dia=8), "70.00", pk=1234)
        resposta = self.client.get(reverse("financeiro:conciliacao"), {"conta": self.conta.pk})
        self.assertContains(resposta, 'value="1234"')
        self.assertNotContains(resposta, 'value="1.234"')


class ContaArquivadaNaEdicaoTests(RegressoesBase):
    def test_editar_lancamento_de_conta_arquivada_mantem_a_conta(self):
        caixa = criar_conta("Caixa antigo", tipo=Conta.Tipo.CAIXA)
        lancamento = criar_lancamento(self.usuario, valor="40.00", data=mes_atras(1, dia=3), conta=caixa)
        Conta.objects.filter(pk=caixa.pk).update(ativa=False)
        form = LancamentoForm(instance=lancamento)
        self.assertIn(caixa, form.fields["conta"].queryset)
        # Num lançamento novo, a conta arquivada não aparece.
        self.assertNotIn(caixa, LancamentoForm().fields["conta"].queryset)


class ReabrirDesfazConciliacaoTests(RegressoesBase):
    def test_reabrir_devolve_o_lancamento_ao_estado_anterior(self):
        a_receber = criar_lancamento(
            self.usuario, tipo=Lancamento.Tipo.RECEITA, valor="70.00", data=mes_atras(1, dia=5),
            situacao=Lancamento.Situacao.PENDENTE,
        )
        pix = criar_movimento(self.conta, mes_atras(1, dia=9), "70.00")
        conciliar([pix], a_receber, self.usuario)
        a_receber.refresh_from_db()
        self.assertEqual((a_receber.situacao, a_receber.conta_id), (Lancamento.Situacao.PAGO, self.conta.pk))

        mensagem = reabrir_movimento(pix, self.usuario)
        a_receber.refresh_from_db()
        pix.refresh_from_db()
        self.assertEqual(pix.situacao, MovimentoBancario.Situacao.PENDENTE)
        self.assertEqual(a_receber.situacao, Lancamento.Situacao.PENDENTE)
        self.assertIsNone(a_receber.conta_id)
        self.assertIsNone(a_receber.data_pagamento)
        self.assertEqual(a_receber.vencimento, mes_atras(1, dia=5))
        self.assertIn("voltou ao que era", mensagem)

    def test_reabrir_mantem_lancamento_que_ja_estava_pago_na_conta(self):
        pago = criar_lancamento(self.usuario, valor="30.00", data=mes_atras(1, dia=4), conta=self.conta)
        debito = criar_movimento(self.conta, mes_atras(1, dia=4), "-30.00")
        conciliar([debito], pago, self.usuario)
        self.assertEqual(reabrir_movimento(debito, self.usuario), "")
        pago.refresh_from_db()
        self.assertEqual((pago.situacao, pago.conta_id), (Lancamento.Situacao.PAGO, self.conta.pk))

    def test_reabrir_exclui_lancamento_criado_do_extrato(self):
        movimento = criar_movimento(self.conta, mes_atras(1, dia=6), "15.00")
        criado = criar_lancamento(self.usuario, tipo=Lancamento.Tipo.RECEITA, valor="15.00", data=mes_atras(1, dia=6),
                                  conta=self.conta, origem=Lancamento.Origem.EXTRATO)
        conciliar([movimento], criado, self.usuario)
        resposta = self.client.post(reverse("financeiro:movimento_reabrir", args=[movimento.pk]), follow=True)
        self.assertContains(resposta, "foi excluído")
        self.assertFalse(Lancamento.objects.filter(pk=criado.pk).exists())

    def test_reabrir_junta_de_volta_a_parte_separada(self):
        venda = criar_lancamento(self.usuario, tipo=Lancamento.Tipo.RECEITA, valor="150.00", data=mes_atras(1, dia=8),
                                 situacao=Lancamento.Situacao.PENDENTE)
        pix = criar_movimento(self.conta, mes_atras(1, dia=8), "100.00")
        conciliar([pix], venda, self.usuario, separar_diferenca=True)
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("100.00"))

        reabrir_movimento(pix, self.usuario)
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("150.00"))
        self.assertFalse(venda.partes_separadas.exists())
        self.assertEqual(venda.situacao, Lancamento.Situacao.PENDENTE)


class PainelComPeriodoFechadoTests(RegressoesBase):
    def test_links_dos_indicadores_levam_o_fim_do_mes_exibido(self):
        mes = mes_atras(2)
        criar_lancamento(self.usuario, valor="10.00", data=mes)
        resposta = self.client.get(reverse("financeiro:painel"), {"mes": f"{mes:%Y-%m}"})
        fim = ultimo_dia(mes)
        self.assertContains(resposta, f"inicio={mes:%Y-%m-%d}&amp;fim={fim:%Y-%m-%d}", count=3)


class ValorNegativoTests(TestCase):
    def test_saldo_negativo_mantem_o_sinal_ao_reexibir(self):
        campo = ValorField(min_value=None)
        self.assertEqual(campo.prepare_value(Decimal("-0.50")), "-0,50")
        self.assertEqual(campo.prepare_value(Decimal("-1234.56")), "-1.234,56")
        self.assertEqual(campo.prepare_value(Decimal("1234.56")), "1.234,56")

    def test_campo_de_saldo_inicial_permite_negativo_na_mascara(self):
        form = ContaForm()
        self.assertIn("data-permite-negativo", form.fields["saldo_inicial"].widget.attrs)
        self.assertNotIn("data-permite-negativo", LancamentoForm().fields["valor"].widget.attrs)
        form = ContaForm(data={"nome": "Caixa", "tipo": Conta.Tipo.CAIXA, "saldo_inicial": "-150,00",
                               "data_saldo_inicial": "2026-01-01"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["saldo_inicial"], Decimal("-150.00"))


class AnoForaDaFaixaTests(RegressoesBase):
    def test_data_iso_recusa_anos_implausiveis(self):
        self.assertEqual(data_iso("2026-09-30"), date(2026, 9, 30))
        for texto in ("0001-03-15", "1899-12-31", "2101-01-01"):
            with self.subTest(texto=texto), self.assertRaises(ValueError):
                data_iso(texto)

    def test_telas_com_ano_0001_nao_quebram(self):
        criar_lancamento(self.usuario, valor="10.00", data=mes_atras(1, dia=2), unidade=casa())
        urls = [
            (reverse("financeiro:painel"), {"mes": "0001-01"}),
            (reverse("financeiro:lancamento_lista"), {"inicio": "0001-01-01", "fim": "0001-03-15"}),
            (reverse("financeiro:relatorio"), {"fim": "0001-03-15"}),
            (reverse("financeiro:conciliacao"), {"data": "0001-01-01"}),
        ]
        for url, parametros in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url, parametros).status_code, 200)

    def test_folha_com_mes_invalido_usa_o_mes_atual(self):
        resposta = self.client.post(reverse("financeiro:folha_gerar"), {"mes": "0001-01"})
        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(Lancamento.objects.filter(data__year__lt=1900).exists())
