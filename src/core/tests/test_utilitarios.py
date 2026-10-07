"""Campos de formulário, filtros de template, planilhas e busca global."""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from django import forms
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from core.acesso import ip_cliente
from core.campos import ValorField, apenas_digitos, cpf_valido, formatar_cpf, formatar_documento
from core.planilhas import Aba, gerar_xlsx, resposta_xlsx
from core.templatetags.ui import brl, id_publico, iniciais, mes_ano, mes_nome, numero, pct, sub, tom
from prontuario.tests.fabricas import abrir_acolhimento_simples, criar_acolhida

from .fabricas import criar_usuario


class ValorFieldTests(SimpleTestCase):
    def test_aceita_formatos_brasileiros_e_ponto_decimal(self):
        campo = ValorField()
        casos = {
            "1.234,56": Decimal("1234.56"),
            "1234,56": Decimal("1234.56"),
            "1234.56": Decimal("1234.56"),
            "R$ 1.234,56": Decimal("1234.56"),
            "R$\xa01.234,56": Decimal("1234.56"),
            " 15,9 ": Decimal("15.9"),
            "1.000.000,00": Decimal("1000000.00"),
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(campo.clean(entrada), esperado)

    def test_rejeita_texto_invalido_zero_e_obrigatorio(self):
        campo = ValorField()
        for entrada in ("abc", "0", "0,00", "", "-5,00"):
            with self.subTest(entrada=entrada):
                with self.assertRaises(forms.ValidationError):
                    campo.clean(entrada)

    def test_sem_minimo_aceita_negativo_e_vazio_quando_opcional(self):
        campo = ValorField(min_value=None, required=False)
        self.assertEqual(campo.clean("-10,50"), Decimal("-10.50"))
        self.assertIsNone(campo.clean(""))

    def test_prepara_valor_para_exibicao(self):
        self.assertEqual(ValorField().prepare_value(Decimal("1234567.5")), "1.234.567,50")
        self.assertEqual(ValorField().prepare_value("texto"), "texto")


class DocumentosTests(SimpleTestCase):
    def test_cpf_valido(self):
        self.assertTrue(cpf_valido("529.982.247-25"))
        self.assertTrue(cpf_valido("52998224725"))
        self.assertFalse(cpf_valido("529.982.247-24"))
        self.assertFalse(cpf_valido("111.111.111-11"))
        self.assertFalse(cpf_valido("123"))
        self.assertFalse(cpf_valido(""))
        self.assertFalse(cpf_valido(None))

    def test_formatacao(self):
        self.assertEqual(apenas_digitos("529.982.247-25"), "52998224725")
        self.assertEqual(formatar_cpf("52998224725"), "529.982.247-25")
        self.assertEqual(formatar_cpf("123"), "123")
        self.assertEqual(formatar_documento("11222333000181"), "11.222.333/0001-81")
        self.assertEqual(formatar_documento("52998224725"), "529.982.247-25")
        self.assertEqual(formatar_documento(" ***.982.247-** "), "***.982.247-**")
        self.assertEqual(formatar_documento(None), "")


class FiltrosUiTests(SimpleTestCase):
    def test_brl(self):
        # O filtro usa espaço não separável entre "R$" e o número.
        self.assertEqual(brl(Decimal("1234.5")), "R$\xa01.234,50")
        self.assertEqual(brl(0), "R$\xa00,00")
        self.assertEqual(brl("1000000"), "R$\xa01.000.000,00")
        self.assertEqual(brl(Decimal("-15.256")), "−R$\xa015,26")
        self.assertEqual(brl(10, "sinal"), "+R$\xa010,00")
        self.assertEqual(brl(None), "—")
        self.assertEqual(brl("abc"), "—")

    def test_numero(self):
        self.assertEqual(numero(1234), "1.234")
        self.assertEqual(numero("1234.5", 1), "1.234,5")
        self.assertEqual(numero(Decimal("-9876.54"), 2), "−9.876,54")
        self.assertEqual(numero(None), "—")
        self.assertEqual(numero(""), "—")

    def test_pct(self):
        self.assertEqual(pct(12.5, 1), "12,5%")
        self.assertEqual(pct(50), "50%")
        self.assertEqual(pct(None), "—")

    def test_mes_ano(self):
        self.assertEqual(mes_ano(date(2026, 9, 1)), "setembro de 2026")
        self.assertEqual(mes_ano(date(2026, 3, 15), "curto"), "mar/26")
        self.assertEqual(mes_ano(datetime(2025, 12, 31, 10, 0)), "dezembro de 2025")
        self.assertEqual(mes_ano("2026-09-01"), "—")
        self.assertEqual(mes_ano(None), "—")

    def test_id_publico(self):
        self.assertEqual(id_publico(12), "#0012")
        self.assertEqual(id_publico("7"), "#0007")
        self.assertEqual(id_publico(12345), "#12345")
        self.assertEqual(id_publico(None), "")
        self.assertEqual(id_publico("abc"), "")

    def test_sub(self):
        self.assertEqual(sub(Decimal("10.50"), 3), Decimal("7.50"))
        self.assertEqual(sub("5", "7"), Decimal("-2"))
        self.assertIsNone(sub(None, 1))
        self.assertIsNone(sub(1, "x"))

    def test_outros_filtros(self):
        self.assertEqual(mes_nome(3), "março")
        self.assertEqual(mes_nome("x"), "")
        self.assertEqual(iniciais("Maria da Silva"), "MS")
        self.assertEqual(iniciais("Joana"), "JO")
        self.assertEqual(iniciais(""), "?")
        self.assertEqual(tom(Decimal("5")), "valor-positivo")
        self.assertEqual(tom(-1), "valor-negativo")
        self.assertEqual(tom(0), "valor-neutro")


class PlanilhasTests(SimpleTestCase):
    def _ler(self, conteudo):
        return load_workbook(BytesIO(conteudo))

    def test_neutraliza_injecao_de_formula(self):
        aba = Aba(
            "Dados",
            ["Texto", "Valor"],
            [["=HYPERLINK(\"http://x\",\"clique\")", Decimal("10.5")], ["+1+1", 3], ["@SOMA(A1)", None], ["-2", 1],
             ["normal", 2]],
            colunas_moeda={1},
        )
        planilha = self._ler(gerar_xlsx([aba]))["Dados"]
        celula = planilha["A2"]
        self.assertNotEqual(celula.data_type, "f")
        self.assertEqual(celula.value, "'=HYPERLINK(\"http://x\",\"clique\")")
        self.assertEqual(planilha["A3"].value, "'+1+1")
        self.assertEqual(planilha["A4"].value, "'@SOMA(A1)")
        self.assertEqual(planilha["A5"].value, "'-2")
        self.assertEqual(planilha["A6"].value, "normal")
        for linha in planilha.iter_rows(min_row=2):
            for celula in linha:
                self.assertNotEqual(celula.data_type, "f")
        self.assertEqual(planilha["B2"].value, 10.5)
        self.assertIn("R$", planilha["B2"].number_format)

    def test_descricao_totais_e_datas(self):
        aba = Aba(
            "Lançamentos com um título muito longo para o Excel",
            ["Data", "Valor"],
            [[date(2026, 9, 1), Decimal("1")]],
            colunas_moeda={1},
            descricao="Relatório de teste",
            totais=["Total", Decimal("1")],
        )
        livro = self._ler(gerar_xlsx([aba]))
        planilha = livro.worksheets[0]
        self.assertEqual(len(planilha.title), 31)
        self.assertEqual(planilha["A1"].value, "Relatório de teste")
        self.assertEqual(planilha["A4"].value, "Data")
        self.assertEqual(planilha["A5"].value.date(), date(2026, 9, 1))
        self.assertEqual(planilha["A6"].value, "Total")

    def test_resposta_http(self):
        resposta = resposta_xlsx("arquivo.xlsx", [Aba("A", ["x"], [[1]])])
        self.assertEqual(
            resposta["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        self.assertEqual(resposta["Content-Disposition"], 'attachment; filename="arquivo.xlsx"')
        self.assertTrue(resposta.content.startswith(b"PK"))


class BuscaGlobalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario()
        cls.maria = criar_acolhida("Maria Aparecida da Silva")
        cls.joana = criar_acolhida("Joana Pereira", nome_social="Jô")
        abrir_acolhimento_simples(cls.joana, cls.usuario)

    def setUp(self):
        self.client.force_login(self.usuario)

    def _buscar(self, termo):
        resposta = self.client.get(reverse("busca"), {"q": termo})
        self.assertEqual(resposta.status_code, 200)
        return resposta.context["resultados"]

    def test_busca_por_nome(self):
        self.assertEqual(self._buscar("aparecida"), [self.maria])
        self.assertEqual(self._buscar("PEREIRA"), [self.joana])

    def test_busca_por_nome_social(self):
        resultados = self._buscar("Jô")
        self.assertEqual(resultados, [self.joana])
        self.assertIsNotNone(resultados[0].entrada_aberta)

    def test_busca_por_id_com_e_sem_cerquilha(self):
        self.assertEqual(self._buscar(f"#{self.maria.pk}"), [self.maria])
        self.assertEqual(self._buscar(str(self.joana.pk)), [self.joana])

    def test_busca_sem_resultado_oferece_cadastro(self):
        resposta = self.client.get(reverse("busca"), {"q": "Inexistente"})
        self.assertContains(resposta, "Nenhuma acolhida encontrada")

    def test_termo_vazio_nao_busca(self):
        self.assertEqual(self._buscar(""), [])

    def test_termo_e_escapado_e_numero_enorme_nao_quebra(self):
        resposta = self.client.get(reverse("busca"), {"q": "<script>alert(1)</script>"})
        self.assertNotContains(resposta, "<script>alert(1)</script>")
        self.assertContains(resposta, "&lt;script&gt;")
        resposta = self.client.get(reverse("busca"), {"q": "#" + "9" * 25})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["resultados"], [])

    def test_usuario_sem_prontuario_nao_ve_resultados(self):
        self.client.force_login(criar_usuario("caixa", prontuario=False, financeiro=True))
        self.assertEqual(self._buscar("Maria"), [])


class IpClienteTests(SimpleTestCase):
    def test_sem_proxy_usa_remote_addr(self):
        requisicao = RequestFactory().get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(ip_cliente(requisicao), "10.0.0.5")

    @override_settings(SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_atras_do_proxy_usa_o_ultimo_salto(self):
        requisicao = RequestFactory().get("/", REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="6.6.6.6, 200.1.2.3")
        self.assertEqual(ip_cliente(requisicao), "200.1.2.3")
        requisicao = RequestFactory().get("/", REMOTE_ADDR="172.18.0.2")
        self.assertEqual(ip_cliente(requisicao), "172.18.0.2")
