"""Importação de extratos (planilha Sicoob e OFX) e leitura da planilha de controle."""

import zipfile
from datetime import date
from io import BytesIO
from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from core.tests.fabricas import criar_admin
from financeiro.importacao import importar_extrato, ler_extrato
from financeiro.importadores import comum
from financeiro.importadores.comum import ArquivoInvalido, gerar_identificadores, MovimentoLido, para_data, para_decimal
from financeiro.importadores.extrato_sicoob import ler_extrato_planilha
from financeiro.importadores.ofx import ler_extrato_ofx
from financeiro.importadores.planilha_controle import ler_planilha_controle
from financeiro.models import ImportacaoExtrato, MovimentoBancario

from .fabricas import criar_conta, ofx_exemplo, planilha_controle, planilha_sicoob

PIX_MARIA = {
    "data": date(2026, 9, 10),
    "historico": "PIX RECEBIDO - OUTRA IF",
    "forma": "PIX",
    "contraparte": "MARIA DOADORA",
    "documento_contraparte": "***.982.247-**",
    "credito": 50,
}
MOVIMENTOS_SETEMBRO = [
    {"data": date(2026, 9, 2), "historico": "PIX EMITIDO", "forma": "PIX", "contraparte": "PADARIA PAO BOM",
     "documento_contraparte": "11.222.333/0001-81", "debito": 120.4, "documento": "E123"},
    PIX_MARIA,
    dict(PIX_MARIA),  # segundo PIX idêntico no mesmo dia
    {"data": date(2026, 9, 15), "historico": "CRED. VENDA CARTAO", "credito": 1234.56, "observacao": "Lote 77"},
    {"data": date(2026, 9, 30), "historico": "TARIFA PACOTE", "debito": 25.0},
]
# 1000,00 + (50 + 50 + 1234,56) − (120,40 + 25,00) = 2189,16
SALDO_FINAL = Decimal("2189.16")


class FuncoesComunsTests(SimpleTestCase):
    def test_para_decimal(self):
        casos = {
            "1.234,56": Decimal("1234.56"),
            "R$ 1.234,56": Decimal("1234.56"),
            "-89.90": Decimal("-89.90"),
            "(10,00)": Decimal("-10.00"),
            "150,00D": Decimal("-150.00"),
            "150,00C": Decimal("150.00"),
            12.5: Decimal("12.50"),
            0.1 + 0.2: Decimal("0.30"),
            "": None,
            None: None,
            "=SOMA(A1:A2)": None,
            "abc": None,
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(para_decimal(entrada), esperado)

    def test_para_data(self):
        self.assertEqual(para_data("10/09/2026"), date(2026, 9, 10))
        self.assertEqual(para_data("10/09/26"), date(2026, 9, 10))
        self.assertEqual(para_data("2026-09-10"), date(2026, 9, 10))
        self.assertEqual(para_data(date(2026, 9, 10)), date(2026, 9, 10))
        self.assertIsNone(para_data("TOTAIS"))
        self.assertIsNone(para_data(None))

    def test_identificadores_estaveis_e_distintos_para_movimentos_identicos(self):
        def lote():
            return [
                MovimentoLido(data=date(2026, 9, 10), historico="PIX", valor=Decimal("50.00"), contraparte="Maria"),
                MovimentoLido(data=date(2026, 9, 10), historico="PIX", valor=Decimal("50.00"), contraparte="Maria"),
                MovimentoLido(data=date(2026, 9, 10), historico="PIX", valor=Decimal("50.00"), contraparte="Bia"),
            ]

        primeiro = [m.identificador for m in gerar_identificadores(lote(), "sicoob")]
        segundo = [m.identificador for m in gerar_identificadores(lote(), "sicoob")]
        self.assertEqual(primeiro, segundo)
        self.assertEqual(len(set(primeiro)), 3)
        self.assertTrue(all(i.startswith("sicoob:") for i in primeiro))


class ExtratoSicoobTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_admin()
        cls.conta = criar_conta()

    def test_leitura_da_planilha(self):
        extrato = ler_extrato_planilha(planilha_sicoob(MOVIMENTOS_SETEMBRO))
        self.assertEqual(extrato.formato, "planilha")
        self.assertEqual(extrato.saldo_anterior, Decimal("1000.00"))
        self.assertEqual(extrato.saldo_final_informado, SALDO_FINAL)
        self.assertEqual((extrato.periodo_inicio, extrato.periodo_fim), (date(2026, 9, 1), date(2026, 9, 30)))
        self.assertEqual(extrato.conta_descricao, "12.345-6 · Cooperativa 0001-9")
        self.assertEqual(len(extrato.movimentos), 5)
        primeiro = extrato.movimentos[0]
        self.assertEqual(primeiro.valor, Decimal("-120.40"))
        self.assertEqual(primeiro.contraparte, "PADARIA PAO BOM")
        self.assertEqual(primeiro.documento_contraparte, "11.222.333/0001-81")
        self.assertEqual(primeiro.documento, "E123")
        self.assertEqual(extrato.movimentos[3].observacao, "Lote 77")
        self.assertEqual(extrato.movimentos[3].valor, Decimal("1234.56"))

    def test_importacao_confere_totais_e_saldo(self):
        importacao = importar_extrato(planilha_sicoob(MOVIMENTOS_SETEMBRO), "extrato.xlsx", self.conta, self.usuario)
        self.assertEqual(importacao.formato, ImportacaoExtrato.Formato.PLANILHA_SICOOB)
        self.assertEqual(importacao.total_creditos, Decimal("1334.56"))
        self.assertEqual(importacao.total_debitos, Decimal("145.40"))
        self.assertEqual(importacao.movimentos_lidos, 5)
        self.assertEqual(importacao.movimentos_novos, 5)
        self.assertEqual(importacao.movimentos_repetidos, 0)
        self.assertEqual(importacao.saldo_final_calculado, SALDO_FINAL)
        self.assertEqual(importacao.diferenca_saldo, Decimal("0"))
        movimentos = list(MovimentoBancario.objects.filter(conta=self.conta).order_by("ordem"))
        self.assertEqual([m.saldo for m in movimentos], [Decimal("879.60"), Decimal("929.60"), Decimal("979.60"),
                                                          Decimal("2214.16"), SALDO_FINAL])
        self.assertTrue(all(m.situacao == MovimentoBancario.Situacao.PENDENTE for m in movimentos))
        self.assertEqual(self.conta.saldo_extrato(), (SALDO_FINAL, date(2026, 9, 30)))

    def test_diferenca_quando_o_saldo_informado_nao_confere(self):
        conteudo = planilha_sicoob(MOVIMENTOS_SETEMBRO, saldo_final_informado="2000.00")
        importacao = importar_extrato(conteudo, "extrato.xlsx", self.conta, self.usuario)
        self.assertEqual(importacao.diferenca_saldo, Decimal("189.16"))

    def test_dois_pix_identicos_no_mesmo_dia_geram_dois_movimentos(self):
        importar_extrato(planilha_sicoob(MOVIMENTOS_SETEMBRO), "extrato.xlsx", self.conta, self.usuario)
        pix = MovimentoBancario.objects.filter(conta=self.conta, contraparte="MARIA DOADORA")
        self.assertEqual(pix.count(), 2)
        self.assertEqual(len(set(pix.values_list("identificador", flat=True))), 2)

    def test_reimportacao_nao_duplica(self):
        conteudo = planilha_sicoob(MOVIMENTOS_SETEMBRO)
        importar_extrato(conteudo, "extrato.xlsx", self.conta, self.usuario)
        segunda = importar_extrato(conteudo, "extrato-de-novo.xlsx", self.conta, self.usuario)
        self.assertEqual(segunda.movimentos_lidos, 5)
        self.assertEqual(segunda.movimentos_novos, 0)
        self.assertEqual(segunda.movimentos_repetidos, 5)
        self.assertEqual(MovimentoBancario.objects.filter(conta=self.conta).count(), 5)
        self.assertEqual(MovimentoBancario.objects.filter(conta=self.conta, contraparte="MARIA DOADORA").count(), 2)

    def test_reimportacao_de_periodo_ampliado_so_traz_os_novos(self):
        importar_extrato(planilha_sicoob(MOVIMENTOS_SETEMBRO[:3]), "parcial.xlsx", self.conta, self.usuario)
        completa = importar_extrato(planilha_sicoob(MOVIMENTOS_SETEMBRO), "completo.xlsx", self.conta, self.usuario)
        self.assertEqual(completa.movimentos_novos, 2)
        self.assertEqual(MovimentoBancario.objects.filter(conta=self.conta).count(), 5)

    def test_mesma_planilha_em_outra_conta_e_importada(self):
        outra = criar_conta("Outra conta")
        conteudo = planilha_sicoob(MOVIMENTOS_SETEMBRO)
        importar_extrato(conteudo, "extrato.xlsx", self.conta, self.usuario)
        importacao = importar_extrato(conteudo, "extrato.xlsx", outra, self.usuario)
        self.assertEqual(importacao.movimentos_novos, 5)

    def test_planilha_sem_cabecalho_e_recusada(self):
        conteudo = planilha_controle([(date(2026, 9, 1), 10, None, "PIX", "X", "Vendas na igreja")])
        with self.assertRaisesMessage(ArquivoInvalido, "cabeçalho do extrato"):
            ler_extrato_planilha(conteudo)

    def test_arquivo_corrompido_e_recusado(self):
        with self.assertRaises(ArquivoInvalido):
            ler_extrato_planilha(b"PK\x03\x04 isto nao e um xlsx")
        with self.assertRaises(ArquivoInvalido):
            ler_extrato(b"texto qualquer", "extrato.csv")
        with self.assertRaises(ArquivoInvalido):
            ler_extrato(b"x" * (5 * 1024 * 1024 + 1), "grande.xlsx")

    def test_planilha_grande_demais_e_recusada_antes_de_abrir(self):
        def compactar(arquivos):
            buffer = BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as pacote:
                for nome, dados in arquivos:
                    pacote.writestr(nome, dados)
            return buffer.getvalue()

        muitos_arquivos = compactar((f"xl/x{i}.xml", b"") for i in range(comum.LIMITE_XLSX_ARQUIVOS_INTERNOS + 1))
        enorme = compactar([("xl/worksheets/sheet1.xml", b"0" * (comum.LIMITE_XLSX_DESCOMPACTADO + 1))])
        self.assertLess(len(enorme), 1024 * 1024)  # pequeno compactado, gigante descompactado
        for conteudo in (muitos_arquivos, enorme):
            with self.assertRaisesMessage(ArquivoInvalido, "grande demais"):
                ler_extrato_planilha(conteudo)
            with self.assertRaisesMessage(ArquivoInvalido, "grande demais"):
                ler_planilha_controle(conteudo)

    def test_planilha_sem_movimentos_e_recusada(self):
        with self.assertRaisesMessage(ArquivoInvalido, "não tem movimentos"):
            ler_extrato_planilha(planilha_sicoob([]))


class ExtratoOfxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_admin()
        cls.conta = criar_conta()

    def test_leitura_do_ofx(self):
        extrato = ler_extrato_ofx(ofx_exemplo())
        self.assertEqual(extrato.formato, "ofx")
        self.assertEqual(len(extrato.movimentos), 3)
        # Ordenados por data.
        self.assertEqual([m.data for m in extrato.movimentos],
                         [date(2026, 9, 5), date(2026, 9, 10), date(2026, 9, 30)])
        compra, pix, tarifa = extrato.movimentos
        self.assertEqual(compra.valor, Decimal("-89.90"))
        self.assertEqual(compra.documento, "4471")
        self.assertEqual(compra.historico, "COMPRA CARTAO MERCADO")
        self.assertEqual(pix.valor, Decimal("250.00"))
        self.assertEqual(pix.historico, "PIX RECEBIDO")
        self.assertEqual(pix.contraparte, "Joana Doadora")
        self.assertEqual(pix.forma, "CREDIT")
        self.assertEqual(pix.identificador, "ofx:202609100001")
        self.assertEqual(tarifa.valor, Decimal("-12.50"))
        self.assertEqual(extrato.saldo_final_informado, Decimal("1147.60"))
        self.assertEqual((extrato.periodo_inicio, extrato.periodo_fim), (date(2026, 9, 1), date(2026, 9, 30)))

    def test_importacao_e_reimportacao_do_ofx(self):
        importacao = importar_extrato(ofx_exemplo(), "extrato.ofx", self.conta, self.usuario)
        self.assertEqual(importacao.formato, ImportacaoExtrato.Formato.OFX)
        self.assertEqual(importacao.movimentos_novos, 3)
        self.assertEqual(importacao.total_creditos, Decimal("250.00"))
        self.assertEqual(importacao.total_debitos, Decimal("102.40"))
        self.assertIsNone(importacao.saldo_anterior)
        self.assertIsNone(importacao.diferenca_saldo)
        segunda = importar_extrato(ofx_exemplo(), "extrato.ofx", self.conta, self.usuario)
        self.assertEqual(segunda.movimentos_novos, 0)
        self.assertEqual(MovimentoBancario.objects.filter(conta=self.conta).count(), 3)

    def test_formato_detectado_pelo_conteudo(self):
        self.assertEqual(ler_extrato(ofx_exemplo(), "sem-extensao").formato, "ofx")
        self.assertEqual(ler_extrato(planilha_sicoob(MOVIMENTOS_SETEMBRO), "sem-extensao").formato, "planilha")

    def test_ofx_com_fitid_repetido_nao_derruba_a_importacao(self):
        # Regressão: FITID repetido no mesmo arquivo gerava identificadores iguais e o
        # bulk_create violava "movimento_unico_por_conta" (erro 500). Agora a ordem de
        # ocorrência desempata e a reimportação continua sem duplicar.
        conteudo = (
            b"OFXHEADER:100\r\n<OFX><BANKTRANLIST>\r\n"
            b"<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260910<TRNAMT>50.00<FITID>123<MEMO>PIX A</STMTTRN>\r\n"
            b"<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260910<TRNAMT>70.00<FITID>123<MEMO>PIX B</STMTTRN>\r\n"
            b"</BANKTRANLIST></OFX>"
        )
        try:
            importacao = importar_extrato(conteudo, "extrato.ofx", self.conta, self.usuario)
        except ArquivoInvalido:
            return
        self.assertEqual(importacao.movimentos_novos, 2)

    def test_ofx_invalido_ou_vazio(self):
        with self.assertRaisesMessage(ArquivoInvalido, "não parece ser um OFX"):
            ler_extrato_ofx(b"OFXHEADER:100\r\nsem corpo")
        with self.assertRaisesMessage(ArquivoInvalido, "não tem movimentos"):
            ler_extrato_ofx(b"OFXHEADER:100\r\n<OFX><BANKTRANLIST></BANKTRANLIST></OFX>")


class LeituraPlanilhaControleTests(SimpleTestCase):
    def test_leitura_com_titulo_cabecalho_e_total(self):
        conteudo = planilha_controle(
            [
                (date(2026, 9, 3), 150.5, None, "PIX", "Rita", "Vendas no varejo"),
                (None, None, 80, "Dinheiro", "Mercado Central", "Matéria-prima"),
                (date(2026, 9, 5), None, None, "", "", ""),  # sem valores: ignorada
            ]
        )
        abas = ler_planilha_controle(conteudo)
        self.assertEqual(len(abas), 1)
        aba = abas[0]
        self.assertEqual(aba.nome, "Lançam set2026")
        self.assertEqual(aba.mes, date(2026, 9, 1))
        self.assertEqual(aba.ultimo_dia, date(2026, 9, 30))
        self.assertEqual(len(aba.linhas), 2)
        self.assertEqual(aba.total_receitas, Decimal("150.50"))
        self.assertEqual(aba.total_despesas, Decimal("80.00"))
        primeira, segunda = aba.linhas
        self.assertEqual((primeira.linha, primeira.data, primeira.fornecedor, primeira.tipo),
                         (4, date(2026, 9, 3), "Rita", "Vendas no varejo"))
        self.assertIsNone(segunda.data)
        self.assertEqual(segunda.forma, "Dinheiro")

    def test_filtro_por_aba_e_planilha_sem_lancamentos(self):
        conteudo = planilha_controle([(date(2026, 9, 3), 10, None, "PIX", "X", "Vendas na igreja")])
        with self.assertRaises(ArquivoInvalido):
            ler_planilha_controle(conteudo, abas=["Outra aba"])
        with self.assertRaises(ArquivoInvalido):
            ler_planilha_controle(b"nao e xlsx")
