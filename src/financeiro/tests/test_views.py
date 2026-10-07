"""Telas do financeiro via Client: respostas, filtros, gravações, exportação e redirecionamentos."""

from datetime import date
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from core.models import EventoAcesso
from core.tests.fabricas import criar_admin, criar_usuario
from financeiro.models import (
    AlteracaoFinanceira,
    Categoria,
    Colaborador,
    Conta,
    Contato,
    ImportacaoExtrato,
    Lancamento,
    MovimentoBancario,
    ParametrosFolha,
)
from prontuario.tests.fabricas import hoje, mes_atras

from .fabricas import casa, categoria, confeitaria, criar_conta, criar_lancamento, criar_movimento, planilha_sicoob

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
URL_EXTERNA = "https://evil.example/roubo"


class FinanceiroViewsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", prontuario=False, financeiro=True)
        cls.admin = criar_admin()
        cls.conta = criar_conta()
        cls.mes = mes_atras(1)
        cls.despesa = criar_lancamento(cls.usuario, valor="120.00", data=mes_atras(1, dia=5), descricao="Farinha",
                                       conta=cls.conta)
        cls.receita = criar_lancamento(cls.usuario, tipo=Lancamento.Tipo.RECEITA, valor="300.00",
                                       data=mes_atras(1, dia=6), unidade=confeitaria())
        cls.a_pagar = criar_lancamento(cls.usuario, valor="55.00", data=mes_atras(1, dia=7),
                                       situacao=Lancamento.Situacao.PENDENTE, descricao="Conta de luz")
        cls.movimento = criar_movimento(cls.conta, mes_atras(1, dia=8), "-55.00", historico="DEBITO CONVENIO",
                                        contraparte="ENERGISA")

    def setUp(self):
        self.client.force_login(self.usuario)

    def _periodo(self):
        return {"inicio": mes_atras(1).isoformat(), "fim": mes_atras(1, dia=31).isoformat()}


class PainelERelatoriosTests(FinanceiroViewsBase):
    def test_painel_usa_o_ultimo_mes_com_lancamentos(self):
        resposta = self.client.get(reverse("financeiro:painel"))
        self.assertEqual(resposta.status_code, 200)
        # Sem lançamentos no mês atual, o painel abre no último mês com lançamentos.
        self.assertEqual(resposta.context["resumo"]["mes"], mes_atras(1))
        self.assertEqual(resposta.context["resumo"]["receitas"], Decimal("300.00"))
        self.assertEqual(resposta.context["resumo"]["despesas"], Decimal("175.00"))
        self.assertEqual(resposta.context["a_pagar_quantidade"], 1)

    def test_painel_aceita_mes_pedido(self):
        resposta = self.client.get(reverse("financeiro:painel"), {"mes": mes_atras(3).strftime("%Y-%m")})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["resumo"]["mes"], mes_atras(3))
        self.assertEqual(resposta.context["resumo"]["receitas"], Decimal("0"))
        self.assertEqual(resposta.context["mes_seguinte"], mes_atras(2))
        resposta = self.client.get(reverse("financeiro:painel"), {"mes": "2026-13"})
        self.assertEqual(resposta.status_code, 200)

    def test_relatorio(self):
        url = reverse("financeiro:relatorio")
        resposta = self.client.get(url, self._periodo())
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["resumo"]["total_receitas"], Decimal("300.00"))
        self.assertEqual(resposta.context["quantidade"], 3)
        resposta = self.client.get(url, {**self._periodo(), "unidade": str(confeitaria().pk)})
        self.assertEqual(resposta.context["quantidade"], 1)
        self.assertEqual(resposta.context["por_unidade"], [])


class LancamentoViewsTests(FinanceiroViewsBase):
    def test_lista_com_periodo_padrao_e_filtros(self):
        url = reverse("financeiro:lancamento_lista")
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["filtros"]["inicio"], mes_atras(1))
        self.assertEqual(resposta.context["quantidade"], 3)

        filtros = {
            "tipo=receita": ({"tipo": "receita"}, [self.receita]),
            "situacao=pendente": ({"situacao": "pendente"}, [self.a_pagar]),
            "situacao=atrasado": ({"situacao": "atrasado"}, [self.a_pagar]),
            "unidade": ({"unidade": str(confeitaria().pk)}, [self.receita]),
            "categoria": ({"categoria": str(self.despesa.categoria_id)}, [self.a_pagar, self.despesa]),
            "conta": ({"conta": str(self.conta.pk)}, [self.despesa]),
            "q": ({"q": "luz"}, [self.a_pagar]),
        }
        for nome, (parametros, esperados) in filtros.items():
            with self.subTest(filtro=nome):
                resposta = self.client.get(url, {**self._periodo(), **parametros})
                self.assertEqual(resposta.status_code, 200)
                self.assertEqual([l.pk for l in resposta.context["pagina"]], [l.pk for l in esperados])

    def test_filtro_por_contato_e_datas_invalidas(self):
        contato = Contato.objects.create(nome="Mercado Central")
        Lancamento.objects.filter(pk=self.despesa.pk).update(contato=contato)
        url = reverse("financeiro:lancamento_lista")
        resposta = self.client.get(url, {**self._periodo(), "contato": str(contato.pk)})
        self.assertEqual([l.pk for l in resposta.context["pagina"]], [self.despesa.pk])
        self.assertEqual(resposta.context["contato_filtro"], contato)
        resposta = self.client.get(url, {"inicio": "xx"})
        self.assertEqual(resposta.status_code, 200)

    def test_novo_lancamento(self):
        url = reverse("financeiro:lancamento_novo")
        self.assertEqual(self.client.get(url, {"tipo": "receita"}).status_code, 200)
        dados = {
            "tipo": "despesa",
            "data": mes_atras(1, dia=9).isoformat(),
            "valor": "1.234,56",
            "categoria": str(categoria("Gás").pk),
            "unidade": str(casa().pk),
            "descricao": "Botijão",
            "situacao": "pago",
            "contato_nome": "Distribuidora de Gás Nova",
        }
        resposta = self.client.post(url, dados)
        self.assertRedirects(resposta, reverse("financeiro:lancamento_lista"))
        lancamento = Lancamento.objects.get(descricao="Botijão")
        self.assertEqual(lancamento.valor, Decimal("1234.56"))
        self.assertEqual(lancamento.contato.nome, "Distribuidora de Gás Nova")
        self.assertEqual(lancamento.contato.tipo, Contato.Tipo.FORNECEDOR)
        self.assertEqual(lancamento.criado_por, self.usuario)
        self.assertTrue(AlteracaoFinanceira.objects.filter(lancamento_id_registrado=lancamento.pk,
                                                           acao=AlteracaoFinanceira.Acao.CRIACAO).exists())

        resposta = self.client.post(url, {**dados, "descricao": "Outro", "salvar_e_novo": "1"})
        self.assertRedirects(resposta, f"{url}?tipo=despesa&unidade={casa().pk}", fetch_redirect_response=False)

    def test_novo_lancamento_invalido(self):
        url = reverse("financeiro:lancamento_novo")
        base = {"tipo": "despesa", "data": mes_atras(1).isoformat(), "unidade": str(casa().pk), "situacao": "pago"}
        resposta = self.client.post(url, {**base, "valor": "0", "categoria": str(categoria("Gás").pk)})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("valor", resposta.context["form"].errors)
        # Categoria de receita num lançamento de despesa não é aceita.
        resposta = self.client.post(url, {**base, "valor": "10,00", "categoria": str(categoria("Vendas no varejo").pk)})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("categoria", resposta.context["form"].errors)
        self.assertEqual(Lancamento.objects.count(), 3)

    def test_pendente_sem_vencimento_usa_a_data(self):
        self.client.post(
            reverse("financeiro:lancamento_novo"),
            {"tipo": "receita", "data": mes_atras(1, dia=3).isoformat(), "valor": "99,00", "situacao": "pendente",
             "categoria": str(categoria("Vendas eventos").pk), "unidade": str(casa().pk), "descricao": "Evento"},
        )
        lancamento = Lancamento.objects.get(descricao="Evento")
        self.assertEqual(lancamento.situacao, Lancamento.Situacao.PENDENTE)
        self.assertEqual(lancamento.vencimento, mes_atras(1, dia=3))
        self.assertEqual(lancamento.contato, None)

    def test_duplicar_lancamento(self):
        resposta = self.client.get(reverse("financeiro:lancamento_novo"), {"duplicar": str(self.despesa.pk)})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.context["duplicando"])
        self.assertEqual(resposta.context["form"].initial["descricao"], "Farinha")
        self.assertEqual(resposta.context["form"].initial["situacao"], Lancamento.Situacao.PENDENTE)

    def test_editar_lancamento_registra_alteracao(self):
        url = reverse("financeiro:lancamento_editar", args=[self.despesa.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        dados = {
            "tipo": "despesa",
            "data": self.despesa.data.isoformat(),
            "valor": "130,00",
            "categoria": str(self.despesa.categoria_id),
            "unidade": str(casa().pk),
            "descricao": "Farinha",
            "conta": str(self.conta.pk),
            "situacao": "pago",
            "data_pagamento": self.despesa.data.isoformat(),
        }
        resposta = self.client.post(url, dados)
        self.assertRedirects(resposta, reverse("financeiro:lancamento_lista"))
        registro = AlteracaoFinanceira.objects.get(
            lancamento_id_registrado=self.despesa.pk, acao=AlteracaoFinanceira.Acao.ALTERACAO
        )
        self.assertEqual(registro.valores_anteriores, {"valor": "120.00"})
        self.assertEqual(registro.valores_novos, {"valor": "130.00"})

    def test_excluir_lancamento(self):
        url = reverse("financeiro:lancamento_excluir", args=[self.despesa.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse("financeiro:lancamento_lista"))
        self.assertFalse(Lancamento.objects.filter(pk=self.despesa.pk).exists())
        self.assertTrue(AlteracaoFinanceira.objects.filter(lancamento_id_registrado=self.despesa.pk,
                                                           acao=AlteracaoFinanceira.Acao.EXCLUSAO).exists())

    def test_pagar_lancamento_e_voltar_interno(self):
        url = reverse("financeiro:lancamento_pagar", args=[self.a_pagar.pk])
        destino = reverse("financeiro:lancamento_lista") + "?situacao=pendente"
        resposta = self.client.post(url, {"voltar": destino})
        self.assertRedirects(resposta, destino, fetch_redirect_response=False)
        self.a_pagar.refresh_from_db()
        self.assertEqual(self.a_pagar.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(self.a_pagar.data_pagamento, hoje())

    def test_exportacao_xlsx(self):
        resposta = self.client.get(reverse("financeiro:lancamento_exportar"), self._periodo())
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], XLSX)
        livro = load_workbook(BytesIO(resposta.content))
        self.assertEqual(livro.sheetnames, ["Lançamentos", "Resumo por tipo"])
        linhas = list(livro["Lançamentos"].iter_rows(min_row=5, values_only=True))
        self.assertEqual(len(linhas), 4)  # 3 lançamentos + total
        self.assertEqual(linhas[-1][:3], ("Total", 300, 175))
        self.assertTrue(EventoAcesso.objects.filter(tipo=EventoAcesso.Tipo.EXPORTACAO, usuario=self.usuario).exists())


class RedirecionamentoAbertoTests(FinanceiroViewsBase):
    """O parâmetro `voltar` com URL externa não pode ser seguido (open redirect)."""

    def test_pagar_ignora_url_externa(self):
        for destino in (URL_EXTERNA, "//evil.example/roubo", "https:evil.example", "javascript:alert(1)"):
            with self.subTest(destino=destino):
                resposta = self.client.post(
                    reverse("financeiro:lancamento_pagar", args=[self.a_pagar.pk]), {"voltar": destino}
                )
                self.assertEqual(resposta.status_code, 302)
                self.assertEqual(resposta["Location"], reverse("financeiro:lancamento_lista"))

    def test_voltar_externo_pela_query_string_tambem_e_ignorado(self):
        url = reverse("financeiro:lancamento_pagar", args=[self.a_pagar.pk]) + f"?voltar={URL_EXTERNA}"
        resposta = self.client.post(url)
        self.assertEqual(resposta["Location"], reverse("financeiro:lancamento_lista"))

    def test_reabrir_e_vincular_ignoram_url_externa(self):
        conciliacao = f"{reverse('financeiro:conciliacao')}?conta={self.conta.pk}"
        resposta = self.client.post(
            reverse("financeiro:movimento_vincular"),
            {"movimentos": [str(self.movimento.pk)], "lancamento": str(self.a_pagar.pk), "voltar": URL_EXTERNA},
        )
        self.assertEqual(resposta["Location"], conciliacao)
        self.movimento.refresh_from_db()
        self.assertEqual(self.movimento.lancamento_id, self.a_pagar.pk)

        resposta = self.client.post(
            reverse("financeiro:movimento_reabrir", args=[self.movimento.pk]), {"voltar": URL_EXTERNA}
        )
        self.assertEqual(resposta["Location"], conciliacao)


class ConciliacaoViewsTests(FinanceiroViewsBase):
    def test_conciliacao_com_filtros_e_sugestoes(self):
        url = reverse("financeiro:conciliacao")
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["conta"], self.conta)
        movimento = resposta.context["pagina"].object_list[0]
        self.assertEqual([l.pk for l in movimento.sugestoes], [self.a_pagar.pk])
        filtros = [
            {"situacao": "conciliado"},
            {"situacao": "todos"},
            {"sentido": "creditos"},
            {"sentido": "debitos"},
            {"q": "energisa"},
            {"data": mes_atras(1, dia=8).isoformat()},
            {"data": "invalida"},
            {"conta": str(self.conta.pk), "pagina": "2"},
        ]
        for parametros in filtros:
            with self.subTest(**parametros):
                self.assertEqual(self.client.get(url, parametros).status_code, 200)
        self.assertEqual(len(self.client.get(url, {"sentido": "creditos"}).context["pagina"].object_list), 0)
        self.assertEqual(len(self.client.get(url, {"q": "energisa"}).context["pagina"].object_list), 1)

    def test_conciliacao_sem_conta_bancaria(self):
        Conta.objects.update(ativa=False)
        resposta = self.client.get(reverse("financeiro:conciliacao"))
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.context["sem_conta"])

    def test_importar_extrato_por_upload(self):
        url = reverse("financeiro:extrato_importar")
        self.assertEqual(self.client.get(url).status_code, 200)
        conteudo = planilha_sicoob([
            {"data": date(2026, 9, 10), "historico": "PIX RECEBIDO", "contraparte": "MARIA", "credito": 50},
            {"data": date(2026, 9, 11), "historico": "TARIFA", "debito": 10},
        ])
        arquivo = SimpleUploadedFile("extrato.xlsx", conteudo, content_type=XLSX)
        resposta = self.client.post(url, {"conta": str(self.conta.pk), "arquivo": arquivo})
        importacao = ImportacaoExtrato.objects.get()
        self.assertRedirects(resposta, reverse("financeiro:extrato_detalhe", args=[importacao.pk]))
        self.assertEqual(importacao.movimentos_novos, 2)
        self.assertEqual(importacao.importado_por, self.usuario)
        self.assertEqual(self.client.get(reverse("financeiro:extrato_detalhe", args=[importacao.pk])).status_code, 200)

        # Reenviar o mesmo arquivo não duplica.
        arquivo = SimpleUploadedFile("extrato.xlsx", conteudo, content_type=XLSX)
        self.client.post(url, {"conta": str(self.conta.pk), "arquivo": arquivo})
        self.assertEqual(ImportacaoExtrato.objects.latest("pk").movimentos_novos, 0)
        self.assertEqual(MovimentoBancario.objects.filter(conta=self.conta).count(), 3)

    def test_importar_arquivo_invalido(self):
        url = reverse("financeiro:extrato_importar")
        arquivo = SimpleUploadedFile("extrato.csv", b"a;b;c", content_type="text/csv")
        resposta = self.client.post(url, {"conta": str(self.conta.pk), "arquivo": arquivo})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("arquivo", resposta.context["form"].errors)
        arquivo = SimpleUploadedFile("extrato.xlsx", b"PK nao e planilha", content_type=XLSX)
        resposta = self.client.post(url, {"conta": str(self.conta.pk), "arquivo": arquivo})
        self.assertIn("arquivo", resposta.context["form"].errors)
        self.assertFalse(ImportacaoExtrato.objects.exists())

    def test_importar_sem_conta_bancaria_redireciona_para_cadastro(self):
        Conta.objects.update(ativa=False)
        resposta = self.client.get(reverse("financeiro:extrato_importar"))
        self.assertRedirects(resposta, f"{reverse('financeiro:conta_nova')}?tipo=banco")

    def test_escolher_lancamento_e_vincular(self):
        url = reverse("financeiro:movimento_escolher_lancamento")
        self.assertRedirects(self.client.get(url), reverse("financeiro:conciliacao"))
        resposta = self.client.post(url, {"movimentos": [str(self.movimento.pk)]})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual([l.pk for l in resposta.context["candidatos"]][0], self.a_pagar.pk)
        resposta = self.client.post(url, {"movimentos": [str(self.movimento.pk)], "q": "luz"})
        self.assertEqual([l.pk for l in resposta.context["candidatos"]], [self.a_pagar.pk])

        self.client.post(reverse("financeiro:movimento_vincular"),
                         {"movimentos": [str(self.movimento.pk)], "lancamento": str(self.a_pagar.pk)})
        self.a_pagar.refresh_from_db()
        self.assertEqual(self.a_pagar.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(self.a_pagar.conta, self.conta)

    def test_vincular_separando_a_diferenca(self):
        venda = criar_lancamento(self.usuario, tipo=Lancamento.Tipo.RECEITA, valor="150.00",
                                 data=mes_atras(1, dia=8), forma_pagamento=Lancamento.FormaPagamento.DINHEIRO_PIX,
                                 descricao="Venda")
        pix = criar_movimento(self.conta, mes_atras(1, dia=8), "100.00")
        resposta = self.client.post(
            reverse("financeiro:movimento_vincular"),
            {"movimentos": [str(pix.pk)], "lancamento": str(venda.pk), "separar_diferenca": "1"},
            follow=True,
        )
        self.assertContains(resposta, "ficou em um lançamento separado")
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("100.00"))
        self.assertTrue(Lancamento.objects.filter(valor=Decimal("50.00"), conta__isnull=True).exists())

    def test_vincular_reincorpora_parte_separada(self):
        venda = criar_lancamento(self.usuario, tipo=Lancamento.Tipo.RECEITA, valor="150.00",
                                 data=mes_atras(1, dia=8), forma_pagamento=Lancamento.FormaPagamento.DINHEIRO_PIX,
                                 descricao="Venda")
        pix1 = criar_movimento(self.conta, mes_atras(1, dia=8), "100.00")
        pix2 = criar_movimento(self.conta, mes_atras(1, dia=9), "50.00")
        url = reverse("financeiro:movimento_vincular")
        self.client.post(url, {"movimentos": [str(pix1.pk)], "lancamento": str(venda.pk), "separar_diferenca": "1"})
        resposta = self.client.post(
            url, {"movimentos": [str(pix2.pk)], "lancamento": str(venda.pk), "separar_diferenca": "1"}, follow=True
        )
        self.assertContains(resposta, "voltaram da parte separada")
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("150.00"))
        self.assertFalse(venda.partes_separadas.exists())

    def test_vincular_sem_selecao_mostra_erro(self):
        resposta = self.client.post(reverse("financeiro:movimento_vincular"), {"conta": str(self.conta.pk)})
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(MovimentoBancario.objects.filter(situacao="conciliado").count(), 0)

    def test_criar_lancamento_a_partir_de_movimentos(self):
        url = reverse("financeiro:movimento_criar_lancamento")
        self.assertRedirects(self.client.get(url), reverse("financeiro:conciliacao"))
        m1 = criar_movimento(self.conta, mes_atras(1, dia=10), "40.00", historico="PIX RECEBIDO", forma="PIX")
        m2 = criar_movimento(self.conta, mes_atras(1, dia=10), "60.00", historico="PIX RECEBIDO", forma="PIX")
        ids = [str(m1.pk), str(m2.pk)]
        resposta = self.client.post(url, {"movimentos": ids})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.context["form"].initial["agrupar"])

        resposta = self.client.post(
            url,
            {"movimentos": ids, "confirmar": "1", "categoria": str(categoria("Vendas no varejo").pk),
             "unidade": str(confeitaria().pk), "descricao": "Vendas do dia", "agrupar": "on",
             "forma_pagamento": "pix"},
        )
        self.assertRedirects(resposta, f"{reverse('financeiro:conciliacao')}?conta={self.conta.pk}",
                             fetch_redirect_response=False)
        lancamento = Lancamento.objects.get(descricao="Vendas do dia")
        self.assertEqual(lancamento.valor, Decimal("100.00"))
        self.assertEqual(lancamento.movimentos.count(), 2)

    def test_criar_lancamento_com_credito_e_debito_misturados(self):
        credito = criar_movimento(self.conta, mes_atras(1, dia=10), "40.00")
        resposta = self.client.post(
            reverse("financeiro:movimento_criar_lancamento"), {"movimentos": [str(credito.pk), str(self.movimento.pk)]}
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(Lancamento.objects.filter(origem=Lancamento.Origem.EXTRATO).exists())

    def test_ignorar_reabrir_e_conciliacao_automatica(self):
        resposta = self.client.post(reverse("financeiro:movimento_ignorar"),
                                    {"movimentos": [str(self.movimento.pk)], "motivo": "Estorno"})
        self.assertEqual(resposta.status_code, 302)
        self.movimento.refresh_from_db()
        self.assertEqual((self.movimento.situacao, self.movimento.motivo_ignorado), ("ignorado", "Estorno"))
        self.assertEqual(self.client.post(reverse("financeiro:movimento_ignorar"), {}).status_code, 302)

        self.client.post(reverse("financeiro:movimento_reabrir", args=[self.movimento.pk]))
        self.movimento.refresh_from_db()
        self.assertEqual(self.movimento.situacao, "pendente")

        self.client.post(reverse("financeiro:conciliacao_automatica", args=[self.conta.pk]))
        self.movimento.refresh_from_db()
        self.assertEqual(self.movimento.lancamento_id, self.a_pagar.pk)
        # Sem candidatos, a conciliação automática apenas informa.
        resposta = self.client.post(reverse("financeiro:conciliacao_automatica", args=[self.conta.pk]), follow=True)
        self.assertContains(resposta, "Nenhum movimento")


class CadastrosViewsTests(FinanceiroViewsBase):
    def test_categorias(self):
        url = reverse("financeiro:categoria_lista")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertRedirects(self.client.post(url, {"nome": "  Material   de limpeza ", "tipo": "despesa"}), url)
        nova = Categoria.objects.get(nome="Material de limpeza")
        resposta = self.client.post(url, {"nome": "material de limpeza", "tipo": "despesa"})
        self.assertIn("nome", resposta.context["form"].errors)

        url_editar = reverse("financeiro:categoria_editar", args=[nova.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        self.client.post(url_editar, {"nome": "Limpeza", "tipo": "receita"})
        nova.refresh_from_db()
        self.assertEqual((nova.nome, nova.tipo), ("Limpeza", "receita"))

        # Com lançamentos, o tipo não muda.
        usada = self.despesa.categoria
        self.client.post(reverse("financeiro:categoria_editar", args=[usada.pk]), {"nome": usada.nome, "tipo": "receita"})
        usada.refresh_from_db()
        self.assertEqual(usada.tipo, "despesa")

        self.client.post(reverse("financeiro:categoria_alternar", args=[nova.pk]))
        nova.refresh_from_db()
        self.assertFalse(nova.ativa)

    def test_contas(self):
        self.assertEqual(self.client.get(reverse("financeiro:conta_lista")).status_code, 200)
        url = reverse("financeiro:conta_nova")
        self.assertEqual(self.client.get(url, {"tipo": "caixa"}).status_code, 200)
        resposta = self.client.post(url, {"nome": "Caixa da Confeitaria", "tipo": "caixa", "saldo_inicial": "R$ 150,00",
                                          "data_saldo_inicial": mes_atras(1).isoformat()})
        self.assertRedirects(resposta, reverse("financeiro:conta_lista"))
        caixa = Conta.objects.get(nome="Caixa da Confeitaria")
        self.assertEqual(caixa.saldo_inicial, Decimal("150.00"))

        url_editar = reverse("financeiro:conta_editar", args=[caixa.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        self.client.post(url_editar, {"nome": "Caixa", "tipo": "caixa", "saldo_inicial": "",
                                      "data_saldo_inicial": mes_atras(1).isoformat()})
        caixa.refresh_from_db()
        self.assertEqual((caixa.nome, caixa.saldo_inicial), ("Caixa", Decimal("0")))

        self.client.post(reverse("financeiro:conta_alternar", args=[caixa.pk]))
        caixa.refresh_from_db()
        self.assertFalse(caixa.ativa)

    def test_contatos(self):
        url = reverse("financeiro:contato_lista")
        self.assertEqual(self.client.get(url, {"q": "x", "tipo": "doador"}).status_code, 200)
        url_novo = reverse("financeiro:contato_novo")
        self.assertEqual(self.client.get(url_novo).status_code, 200)
        self.client.post(url_novo, {"nome": "Paróquia São José", "tipo": "doador", "documento": "11222333000181"})
        contato = Contato.objects.get(nome="Paróquia São José")
        self.assertEqual(contato.documento, "11.222.333/0001-81")
        resposta = self.client.post(url_novo, {"nome": "paróquia são josé", "tipo": "doador"})
        self.assertIn("nome", resposta.context["form"].errors)

        url_editar = reverse("financeiro:contato_editar", args=[contato.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        self.client.post(url_editar, {"nome": "Paróquia S. José", "tipo": "doador"})
        contato.refresh_from_db()
        self.assertEqual(contato.nome, "Paróquia S. José")

        # Sem lançamentos é excluído; com lançamentos é arquivado.
        self.client.post(reverse("financeiro:contato_excluir", args=[contato.pk]))
        self.assertFalse(Contato.objects.filter(pk=contato.pk).exists())
        usado = Contato.objects.create(nome="Fornecedor usado")
        Lancamento.objects.filter(pk=self.despesa.pk).update(contato=usado)
        self.client.post(reverse("financeiro:contato_excluir", args=[usado.pk]))
        usado.refresh_from_db()
        self.assertFalse(usado.ativo)


class FolhaViewsTests(FinanceiroViewsBase):
    def test_folha_colaboradores_e_geracao(self):
        url = reverse("financeiro:folha")
        self.assertEqual(self.client.get(url).status_code, 200)

        url_novo = reverse("financeiro:colaborador_novo")
        self.assertEqual(self.client.get(url_novo).status_code, 200)
        resposta = self.client.post(url_novo, {"nome": "Helena", "funcao": "Confeiteira",
                                               "unidade": str(confeitaria().pk), "salario_base": "1.819,25"})
        self.assertRedirects(resposta, url)
        colaboradora = Colaborador.objects.get(nome="Helena")
        self.assertEqual(colaboradora.salario_base, Decimal("1819.25"))

        resposta = self.client.get(url)
        linha = resposta.context["linhas"][0]
        self.assertEqual(linha["total"], Decimal("2307.29"))
        self.assertEqual(resposta.context["total"], Decimal("2307.29"))

        mes = mes_atras(1).strftime("%Y-%m")
        self.client.post(reverse("financeiro:folha_gerar"), {"mes": mes})
        self.client.post(reverse("financeiro:folha_gerar"), {"mes": mes})
        self.assertEqual(Lancamento.objects.filter(origem=Lancamento.Origem.FOLHA).count(), 1)

        url_editar = reverse("financeiro:colaborador_editar", args=[colaboradora.pk])
        self.assertEqual(self.client.get(url_editar).status_code, 200)
        self.client.post(url_editar, {"nome": "Helena", "unidade": str(confeitaria().pk), "salario_base": "2000,00"})
        colaboradora.refresh_from_db()
        self.assertEqual(colaboradora.salario_base, Decimal("2000.00"))

        self.client.post(reverse("financeiro:colaborador_alternar", args=[colaboradora.pk]))
        colaboradora.refresh_from_db()
        self.assertFalse(colaboradora.ativo)
        resposta = self.client.post(reverse("financeiro:folha_gerar"), {"mes": "invalido"}, follow=True)
        self.assertContains(resposta, "Cadastre colaboradores ativos")

    def test_parametros_da_folha_somente_admin(self):
        url = reverse("financeiro:folha_parametros")
        self.client.post(url, {"fgts_percentual": "8.00", "fator_ferias": "1.200"})
        self.assertEqual(ParametrosFolha.atual().fgts_percentual, Decimal("7.66"))
        self.client.force_login(self.admin)
        self.client.post(url, {"fgts_percentual": "8.00", "fator_ferias": "1.200"})
        parametros = ParametrosFolha.atual()
        self.assertEqual((parametros.fgts_percentual, parametros.fator_ferias), (Decimal("8.00"), Decimal("1.200")))
        resposta = self.client.post(url, {"fgts_percentual": "abc"}, follow=True)
        self.assertContains(resposta, "Revise os parâmetros")
