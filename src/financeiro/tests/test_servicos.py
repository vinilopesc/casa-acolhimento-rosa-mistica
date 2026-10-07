"""Serviços do financeiro: auditoria dos lançamentos, conciliação bancária e folha."""

from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from core.tests.fabricas import criar_admin, criar_usuario
from financeiro import services
from financeiro.models import (
    AlteracaoFinanceira,
    Categoria,
    Colaborador,
    Conta,
    Contato,
    Lancamento,
    MovimentoBancario,
    ParametrosFolha,
)
from financeiro.selectors import mes_padrao, resumo_por_categoria, totais
from prontuario.tests.fabricas import hoje, mes_atras

from .fabricas import casa, categoria, confeitaria, criar_conta, criar_lancamento, criar_movimento

DESPESA = Lancamento.Tipo.DESPESA
RECEITA = Lancamento.Tipo.RECEITA


class LancamentoAuditoriaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", financeiro=True)
        cls.outra = criar_usuario("outra", financeiro=True)

    def test_criacao_registra_snapshot_completo(self):
        lancamento = criar_lancamento(self.usuario, valor="250.00", data=mes_atras(1, dia=10), descricao="Farinha")
        self.assertEqual(lancamento.criado_por, self.usuario)
        self.assertEqual(lancamento.data_pagamento, mes_atras(1, dia=10))  # pago sem data → usa a data
        registro = AlteracaoFinanceira.objects.get(lancamento_id_registrado=lancamento.pk)
        self.assertEqual(registro.acao, AlteracaoFinanceira.Acao.CRIACAO)
        self.assertEqual(registro.usuario, self.usuario)
        self.assertEqual(registro.valores_anteriores, {})
        self.assertEqual(registro.valores_novos["valor"], "250.00")
        self.assertEqual(registro.valores_novos["descricao"], "Farinha")
        self.assertEqual(registro.valores_novos["data"], mes_atras(1, dia=10).isoformat())
        self.assertEqual(set(registro.valores_novos), set(services.CAMPOS_AUDITADOS))

    def test_alteracao_registra_somente_campos_alterados(self):
        lancamento = criar_lancamento(self.usuario, valor="250.00", data=mes_atras(1, dia=10), descricao="Farinha")
        lancamento = Lancamento.objects.get(pk=lancamento.pk)
        lancamento.valor = Decimal("260.00")
        lancamento.descricao = "Farinha e açúcar"
        services.salvar_lancamento(lancamento, self.outra)
        registro = AlteracaoFinanceira.objects.filter(acao=AlteracaoFinanceira.Acao.ALTERACAO).get()
        self.assertEqual(registro.usuario, self.outra)
        self.assertEqual(registro.valores_anteriores, {"valor": "250.00", "descricao": "Farinha"})
        self.assertEqual(registro.valores_novos, {"valor": "260.00", "descricao": "Farinha e açúcar"})
        lancamento.refresh_from_db()
        self.assertEqual(lancamento.atualizado_por, self.outra)
        self.assertEqual(lancamento.criado_por, self.usuario)

    def test_salvar_sem_mudanca_nao_registra_alteracao(self):
        lancamento = criar_lancamento(self.usuario, data=mes_atras(1))
        services.salvar_lancamento(Lancamento.objects.get(pk=lancamento.pk), self.usuario)
        self.assertFalse(AlteracaoFinanceira.objects.filter(acao=AlteracaoFinanceira.Acao.ALTERACAO).exists())

    def test_categoria_de_tipo_diferente_e_rejeitada(self):
        with self.assertRaises(ValidationError) as contexto:
            criar_lancamento(self.usuario, tipo=DESPESA, data=mes_atras(1),
                             categoria_lancamento=categoria("Vendas no varejo", RECEITA))
        self.assertIn("categoria", contexto.exception.message_dict)
        self.assertFalse(Lancamento.objects.exists())
        self.assertFalse(AlteracaoFinanceira.objects.exists())

    def test_valor_zero_ou_negativo_e_rejeitado(self):
        for valor in ("0", "0.00", "-10.00"):
            with self.subTest(valor=valor):
                with self.assertRaises(ValidationError) as contexto:
                    criar_lancamento(self.usuario, valor=valor, data=mes_atras(1))
                self.assertIn("valor", contexto.exception.message_dict)
        self.assertFalse(Lancamento.objects.exists())

    def test_pagamento_no_futuro_e_rejeitado(self):
        with self.assertRaises(ValidationError):
            criar_lancamento(self.usuario, data=mes_atras(1), data_pagamento=hoje() + timedelta(days=2))

    def test_pendente_nao_guarda_data_de_pagamento(self):
        lancamento = criar_lancamento(
            self.usuario, data=mes_atras(1), situacao=Lancamento.Situacao.PENDENTE, data_pagamento=mes_atras(1)
        )
        self.assertIsNone(lancamento.data_pagamento)
        self.assertEqual(lancamento.vencimento, mes_atras(1))
        self.assertTrue(lancamento.atrasado)

    def test_excluir_registra_exclusao_e_devolve_movimentos_para_pendente(self):
        conta = criar_conta()
        lancamento = criar_lancamento(self.usuario, valor="80.00", data=mes_atras(1, dia=5), referencia="ref-x")
        movimento = criar_movimento(conta, mes_atras(1, dia=5), "-80.00")
        services.conciliar([movimento], lancamento, self.usuario)
        pk = lancamento.pk

        services.excluir_lancamento(lancamento, self.outra)
        self.assertFalse(Lancamento.objects.filter(pk=pk).exists())
        movimento.refresh_from_db()
        self.assertEqual(movimento.situacao, MovimentoBancario.Situacao.PENDENTE)
        self.assertIsNone(movimento.lancamento)
        self.assertIsNone(movimento.conciliado_por)
        self.assertIsNone(movimento.conciliado_em)
        registro = AlteracaoFinanceira.objects.get(lancamento_id_registrado=pk, acao=AlteracaoFinanceira.Acao.EXCLUSAO)
        self.assertEqual(registro.usuario, self.outra)
        self.assertEqual(registro.valores_novos, {})
        self.assertEqual(registro.valores_anteriores["valor"], "80.00")
        self.assertEqual(registro.valores_anteriores["referencia"], "ref-x")

    def test_trilha_de_auditoria_e_imutavel(self):
        lancamento = criar_lancamento(self.usuario, data=mes_atras(1))
        registro = AlteracaoFinanceira.objects.get(lancamento_id_registrado=lancamento.pk)
        with self.assertRaises(ValidationError):
            registro.save()
        with self.assertRaises(ValidationError):
            registro.delete()

    def test_marcar_como_pago(self):
        conta = criar_conta()
        lancamento = criar_lancamento(self.usuario, data=mes_atras(1), situacao=Lancamento.Situacao.PENDENTE)
        services.marcar_como_pago(lancamento, mes_atras(1, dia=3), self.usuario, conta=conta)
        lancamento.refresh_from_db()
        self.assertEqual(lancamento.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(lancamento.data_pagamento, mes_atras(1, dia=3))
        self.assertEqual(lancamento.conta, conta)
        registro = AlteracaoFinanceira.objects.get(acao=AlteracaoFinanceira.Acao.ALTERACAO)
        self.assertEqual(registro.valores_novos["situacao"], "pago")

    def test_duplicar_lancamento_desloca_um_mes(self):
        original = criar_lancamento(self.usuario, data=date(2026, 1, 31), descricao="Aluguel")
        copia = services.duplicar_lancamento(original, self.usuario)
        self.assertIsNone(copia.pk)
        self.assertEqual(copia.data, date(2026, 2, 28))
        self.assertEqual(copia.vencimento, date(2026, 2, 28))
        self.assertEqual(copia.situacao, Lancamento.Situacao.PENDENTE)
        self.assertEqual(copia.descricao, "Aluguel")

    def test_obter_contato_reaproveita_pelo_nome(self):
        contato = services.obter_contato("  Mercado   Central ")
        self.assertEqual(contato.nome, "Mercado Central")
        self.assertEqual(services.obter_contato("mercado central"), contato)
        self.assertIsNone(services.obter_contato("   "))
        self.assertEqual(Contato.objects.count(), 1)


class SelectorsFinanceiroTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", financeiro=True)

    def test_totais_e_resumo_por_categoria(self):
        criar_lancamento(self.usuario, tipo=RECEITA, valor="300.00", data=mes_atras(2))
        criar_lancamento(self.usuario, tipo=RECEITA, valor="100.00", data=mes_atras(2),
                         categoria_lancamento=categoria("Vendas na igreja"))
        criar_lancamento(self.usuario, tipo=DESPESA, valor="150.00", data=mes_atras(2))
        resultado = totais(Lancamento.objects.all())
        self.assertEqual(resultado, {"receitas": Decimal("400.00"), "despesas": Decimal("150.00"),
                                     "resultado": Decimal("250.00")})
        resumo = resumo_por_categoria(Lancamento.objects.all())
        self.assertEqual([l["categoria__nome"] for l in resumo["receitas"]], ["Vendas no varejo", "Vendas na igreja"])
        self.assertEqual(resumo["receitas"][0]["percentual"], 75.0)
        self.assertEqual(resumo["resultado"], Decimal("250.00"))

    def test_mes_padrao_usa_o_ultimo_mes_com_lancamentos(self):
        self.assertEqual(mes_padrao(), hoje().replace(day=1))
        criar_lancamento(self.usuario, data=mes_atras(3, dia=12))
        self.assertEqual(mes_padrao(), mes_atras(3))
        criar_lancamento(self.usuario, data=hoje())
        self.assertEqual(mes_padrao(), hoje().replace(day=1))

    def test_saldo_calculado_da_conta(self):
        conta = criar_conta(saldo_inicial="1000.00", data_saldo_inicial=mes_atras(3))
        criar_lancamento(self.usuario, tipo=RECEITA, valor="200.00", data=mes_atras(2), conta=conta)
        criar_lancamento(self.usuario, tipo=DESPESA, valor="50.00", data=mes_atras(2), conta=conta)
        criar_lancamento(self.usuario, tipo=DESPESA, valor="70.00", data=mes_atras(2), conta=conta,
                         situacao=Lancamento.Situacao.PENDENTE)
        # Antes da data do saldo inicial não conta.
        criar_lancamento(self.usuario, tipo=DESPESA, valor="999.00", data=mes_atras(4), conta=conta)
        self.assertEqual(conta.saldo_calculado(), Decimal("1150.00"))


class SugestoesDeConciliacaoTests(TestCase):
    """Compatível = mesmo tipo e valor, sem movimento vinculado, conta igual ou vazia e alguma das
    datas (data, pagamento ou vencimento) a até 5 dias OU no mesmo mês-calendário do movimento."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", financeiro=True)
        cls.conta = criar_conta()
        cls.caixa = criar_conta("Caixa", tipo=Conta.Tipo.CAIXA)

    def _lancamento(self, data, valor="100.00", tipo=DESPESA, **extra):
        return criar_lancamento(self.usuario, tipo=tipo, valor=valor, data=data, **extra)

    def test_mesmo_valor_e_tipo_perto_da_data(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=15), "-100.00")
        perto = self._lancamento(mes_atras(2, dia=18))
        mais_perto = self._lancamento(mes_atras(2, dia=14))
        self._lancamento(mes_atras(2, dia=15), tipo=RECEITA)  # outro tipo
        self._lancamento(mes_atras(2, dia=15), valor="99.99")  # outro valor
        self._lancamento(mes_atras(2, dia=16), conta=self.caixa)  # outra conta
        self.assertEqual(services.sugestoes_para(movimento), [mais_perto, perto])

    def test_mesmo_mes_mesmo_a_mais_de_cinco_dias(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=25), "-100.00")
        vinte_dias_antes = self._lancamento(mes_atras(2, dia=5))
        self.assertEqual(services.sugestoes_para(movimento), [vinte_dias_antes])

    def test_outro_mes_a_mais_de_cinco_dias_nao_e_sugerido(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=3), "-100.00")
        self._lancamento(mes_atras(2, dia=3) - timedelta(days=7))  # mês anterior, 7 dias antes
        self._lancamento(mes_atras(1, dia=1))  # mês seguinte, ~4 semanas depois
        self.assertEqual(services.sugestoes_para(movimento), [])

    def test_ate_cinco_dias_vale_mesmo_em_outro_mes(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=2), "-100.00")
        quatro_dias_antes = self._lancamento(mes_atras(2, dia=2) - timedelta(days=4))
        self.assertEqual(services.sugestoes_para(movimento), [quatro_dias_antes])

    def test_vencimento_ou_pagamento_na_janela_tambem_contam(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00")
        por_vencimento = self._lancamento(
            mes_atras(4, dia=10), situacao=Lancamento.Situacao.PENDENTE, vencimento=mes_atras(2, dia=12)
        )
        por_pagamento = self._lancamento(mes_atras(5, dia=10), data_pagamento=mes_atras(2, dia=9))
        self.assertEqual(services.sugestoes_para(movimento), [por_vencimento, por_pagamento])

    def test_lancamento_ja_vinculado_nao_e_sugerido(self):
        vinculado = self._lancamento(mes_atras(2, dia=10))
        outro_movimento = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00")
        services.conciliar([outro_movimento], vinculado, self.usuario)
        movimento = criar_movimento(self.conta, mes_atras(2, dia=11), "-100.00")
        self.assertEqual(services.sugestoes_para(movimento), [])

    def test_credito_sugere_receitas(self):
        movimento = criar_movimento(self.conta, mes_atras(2, dia=10), "100.00")
        receita = self._lancamento(mes_atras(2, dia=10), tipo=RECEITA)
        self._lancamento(mes_atras(2, dia=10))
        self.assertEqual(services.sugestoes_para(movimento), [receita])

    def test_sugestoes_em_lote(self):
        m1 = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00")
        m2 = criar_movimento(self.conta, mes_atras(2, dia=20), "250.00")
        m3 = criar_movimento(self.conta, mes_atras(2, dia=20), "-777.00")  # sem candidato
        m4 = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00", situacao=MovimentoBancario.Situacao.IGNORADO)
        a = self._lancamento(mes_atras(2, dia=9))
        b = self._lancamento(mes_atras(2, dia=12))
        c = self._lancamento(mes_atras(2, dia=28))
        receita = self._lancamento(mes_atras(2, dia=21), valor="250.00", tipo=RECEITA)
        resultado = services.sugestoes_em_lote([m1, m2, m3, m4])
        self.assertEqual(set(resultado), {m1.pk, m2.pk})
        self.assertEqual(resultado[m1.pk], [a, b])  # limite padrão de 2, os mais próximos primeiro
        self.assertEqual(resultado[m2.pk], [receita])
        self.assertEqual(services.sugestoes_para(m1, limite=5), [a, b, c])
        self.assertEqual(services.sugestoes_em_lote([m4]), {})


class ConciliacaoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", financeiro=True)
        cls.conta = criar_conta()
        cls.outra_conta = criar_conta("Outra conta bancária")
        cls.caixa = criar_conta("Caixa", tipo=Conta.Tipo.CAIXA)

    def test_conciliar_marca_pago_e_define_a_conta(self):
        lancamento = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2, dia=5),
                                      situacao=Lancamento.Situacao.PENDENTE)
        movimento = criar_movimento(self.conta, mes_atras(2, dia=7), "-100.00")
        services.conciliar([movimento], lancamento, self.usuario)

        movimento.refresh_from_db()
        lancamento.refresh_from_db()
        self.assertEqual(movimento.situacao, MovimentoBancario.Situacao.CONCILIADO)
        self.assertEqual(movimento.lancamento, lancamento)
        self.assertEqual(movimento.conciliado_por, self.usuario)
        self.assertIsNotNone(movimento.conciliado_em)
        self.assertEqual(lancamento.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(lancamento.data_pagamento, mes_atras(2, dia=7))
        self.assertEqual(lancamento.conta, self.conta)
        registro = AlteracaoFinanceira.objects.get(acao=AlteracaoFinanceira.Acao.CONCILIACAO)
        self.assertEqual(registro.valores_novos, {"movimentos": [movimento.pk]})
        alteracao = AlteracaoFinanceira.objects.get(acao=AlteracaoFinanceira.Acao.ALTERACAO)
        self.assertEqual(alteracao.valores_novos["conta_id"], self.conta.pk)

    def test_conciliar_varios_movimentos_com_um_lancamento(self):
        lancamento = criar_lancamento(self.usuario, tipo=RECEITA, valor="80.00", data=mes_atras(2, dia=5),
                                      situacao=Lancamento.Situacao.PENDENTE)
        m1 = criar_movimento(self.conta, mes_atras(2, dia=5), "50.00")
        m2 = criar_movimento(self.conta, mes_atras(2, dia=6), "30.00")
        services.conciliar([m1, m2], lancamento, self.usuario)
        self.assertEqual(lancamento.movimentos.count(), 2)
        lancamento.refresh_from_db()
        self.assertEqual(lancamento.data_pagamento, mes_atras(2, dia=6))

    def test_rejeita_mistura_de_credito_e_debito(self):
        lancamento = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2))
        credito = criar_movimento(self.conta, mes_atras(2), "50.00")
        debito = criar_movimento(self.conta, mes_atras(2), "-50.00")
        with self.assertRaisesMessage(ValidationError, "apenas créditos ou apenas débitos"):
            services.conciliar([credito, debito], lancamento, self.usuario)
        with self.assertRaisesMessage(ValidationError, "apenas créditos ou apenas débitos"):
            services.criar_lancamento_de_movimentos(
                [credito, debito], {"categoria": categoria("Vendas no varejo"), "unidade": casa()}, self.usuario
            )
        self.assertFalse(MovimentoBancario.objects.filter(situacao=MovimentoBancario.Situacao.CONCILIADO).exists())

    def test_rejeita_tipo_diferente_contas_diferentes_e_movimento_ja_conciliado(self):
        despesa = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2))
        credito = criar_movimento(self.conta, mes_atras(2), "100.00")
        with self.assertRaisesMessage(ValidationError, "outro tipo"):
            services.conciliar([credito], despesa, self.usuario)

        d1 = criar_movimento(self.conta, mes_atras(2), "-60.00")
        d2 = criar_movimento(self.outra_conta, mes_atras(2), "-40.00")
        with self.assertRaisesMessage(ValidationError, "contas diferentes"):
            services.conciliar([d1, d2], despesa, self.usuario)

        services.conciliar([d1], despesa, self.usuario)
        outra_despesa = criar_lancamento(self.usuario, valor="60.00", data=mes_atras(2))
        with self.assertRaisesMessage(ValidationError, "já estão conciliados"):
            services.conciliar([d1], outra_despesa, self.usuario)
        with self.assertRaisesMessage(ValidationError, "pelo menos um movimento"):
            services.conciliar([], despesa, self.usuario)

    def test_conciliar_com_lancamento_de_outra_conta_nao_deixa_conta_divergente(self):
        # Regressão: um lançamento já registrado em outra conta (ex.: Caixa) era conciliado com
        # o extrato do banco sem validação, deixando o saldo da conta bancária divergente.
        # Agora a conciliação recusa.
        lancamento = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2, dia=5), conta=self.caixa)
        movimento = criar_movimento(self.conta, mes_atras(2, dia=5), "-100.00")
        try:
            services.conciliar([movimento], lancamento, self.usuario)
        except ValidationError:
            return  # recusar também resolve
        lancamento.refresh_from_db()
        self.assertEqual(lancamento.conta, self.conta)

    def test_criar_lancamento_agrupado(self):
        pix = [
            criar_movimento(self.conta, mes_atras(2, dia=10), "50.00", contraparte="ANA"),
            criar_movimento(self.conta, mes_atras(2, dia=11), "30.00", contraparte="BIA"),
            criar_movimento(self.conta, mes_atras(2, dia=12), "20.00", contraparte="CIDA"),
        ]
        criados = services.criar_lancamento_de_movimentos(
            pix,
            {"categoria": categoria("Vendas no varejo"), "unidade": confeitaria(), "descricao": "Vendas por PIX",
             "forma_pagamento": Lancamento.FormaPagamento.PIX},
            self.usuario,
            agrupar=True,
        )
        self.assertEqual(len(criados), 1)
        lancamento = criados[0]
        self.assertEqual(lancamento.valor, Decimal("100.00"))
        self.assertEqual(lancamento.tipo, RECEITA)
        self.assertEqual(lancamento.data, mes_atras(2, dia=12))
        self.assertEqual(lancamento.data_pagamento, mes_atras(2, dia=12))
        self.assertEqual(lancamento.conta, self.conta)
        self.assertEqual(lancamento.origem, Lancamento.Origem.EXTRATO)
        self.assertEqual(lancamento.situacao, Lancamento.Situacao.PAGO)
        self.assertIn("3 movimentos", lancamento.observacoes)
        self.assertEqual(lancamento.movimentos.count(), 3)
        self.assertFalse(MovimentoBancario.objects.filter(situacao=MovimentoBancario.Situacao.PENDENTE).exists())

    def test_criar_lancamentos_separados_com_contato(self):
        movimentos = [
            criar_movimento(self.conta, mes_atras(2, dia=10), "-45.90", historico="PIX EMITIDO", contraparte="PADARIA",
                            documento_contraparte="11.222.333/0001-81"),
            criar_movimento(self.conta, mes_atras(2, dia=11), "-12.00", historico="TARIFA", contraparte=""),
        ]
        criados = services.criar_lancamento_de_movimentos(
            movimentos,
            {"categoria": categoria("Matéria-prima"), "unidade": casa(), "criar_contato": True},
            self.usuario,
            agrupar=False,
        )
        self.assertEqual(len(criados), 2)
        padaria, tarifa = criados
        self.assertEqual((padaria.valor, padaria.descricao), (Decimal("45.90"), "PADARIA"))
        self.assertEqual(padaria.contato.nome, "PADARIA")
        self.assertEqual(padaria.contato.documento, "11.222.333/0001-81")
        self.assertEqual((tarifa.valor, tarifa.descricao), (Decimal("12.00"), "TARIFA"))
        self.assertIsNone(tarifa.contato)
        for lancamento, movimento in zip(criados, movimentos):
            movimento.refresh_from_db()
            self.assertEqual(movimento.lancamento, lancamento)

    def test_criar_lancamento_valida_categoria_e_situacao(self):
        movimento = criar_movimento(self.conta, mes_atras(2), "-45.00")
        with self.assertRaisesMessage(ValidationError, "categoria de despesa"):
            services.criar_lancamento_de_movimentos(
                [movimento], {"categoria": categoria("Vendas no varejo"), "unidade": casa()}, self.usuario
            )
        services.ignorar_movimentos([movimento], "Estorno", self.usuario)
        with self.assertRaisesMessage(ValidationError, "já foram tratados"):
            services.criar_lancamento_de_movimentos(
                [movimento], {"categoria": categoria("Matéria-prima"), "unidade": casa()}, self.usuario
            )
        self.assertFalse(Lancamento.objects.exists())

    def test_ignorar_e_reabrir_movimentos(self):
        m1 = criar_movimento(self.conta, mes_atras(2), "-500.00")
        m2 = criar_movimento(self.conta, mes_atras(2), "500.00")
        lancamento = criar_lancamento(self.usuario, tipo=RECEITA, valor="500.00", data=mes_atras(2))
        services.conciliar([m2], lancamento, self.usuario)

        quantidade = services.ignorar_movimentos([m1, m2], "Transferência entre contas", self.usuario)
        self.assertEqual(quantidade, 1)  # só o pendente
        m1.refresh_from_db()
        m2.refresh_from_db()
        self.assertEqual(m1.situacao, MovimentoBancario.Situacao.IGNORADO)
        self.assertEqual(m1.motivo_ignorado, "Transferência entre contas")
        self.assertEqual(m2.situacao, MovimentoBancario.Situacao.CONCILIADO)

        services.reabrir_movimento(m1, self.usuario)
        m1.refresh_from_db()
        self.assertEqual((m1.situacao, m1.motivo_ignorado), (MovimentoBancario.Situacao.PENDENTE, ""))

        services.reabrir_movimento(m2, self.usuario)
        m2.refresh_from_db()
        self.assertEqual(m2.situacao, MovimentoBancario.Situacao.PENDENTE)
        self.assertIsNone(m2.lancamento)
        registro = AlteracaoFinanceira.objects.filter(acao=AlteracaoFinanceira.Acao.CONCILIACAO).first()
        self.assertEqual(registro.valores_anteriores, {"movimentos": [m2.pk]})
        self.assertEqual(registro.lancamento_id_registrado, lancamento.pk)

    def test_ignorar_sem_motivo_usa_texto_padrao(self):
        movimento = criar_movimento(self.conta, mes_atras(2), "-10.00")
        services.ignorar_movimentos([movimento], "", self.usuario)
        movimento.refresh_from_db()
        self.assertEqual(movimento.motivo_ignorado, "Não é receita nem despesa")

    def test_auto_conciliar_so_com_candidato_unico(self):
        unico = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00")
        ambiguo = criar_movimento(self.conta, mes_atras(2, dia=10), "-200.00")
        sem_candidato = criar_movimento(self.conta, mes_atras(2, dia=10), "-300.00")
        lancamento_unico = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2, dia=8))
        criar_lancamento(self.usuario, valor="200.00", data=mes_atras(2, dia=9))
        criar_lancamento(self.usuario, valor="200.00", data=mes_atras(2, dia=20))  # mesmo mês: também candidato
        criar_lancamento(self.usuario, valor="300.00", data=mes_atras(4, dia=10))  # longe demais

        self.assertEqual(services.auto_conciliar(self.conta, self.usuario), 1)
        unico.refresh_from_db()
        ambiguo.refresh_from_db()
        sem_candidato.refresh_from_db()
        self.assertEqual(unico.lancamento, lancamento_unico)
        self.assertEqual(ambiguo.situacao, MovimentoBancario.Situacao.PENDENTE)
        self.assertEqual(sem_candidato.situacao, MovimentoBancario.Situacao.PENDENTE)
        # Rodar de novo não concilia mais nada.
        self.assertEqual(services.auto_conciliar(self.conta, self.usuario), 0)

    def test_auto_conciliar_nao_usa_o_mesmo_lancamento_duas_vezes(self):
        primeiro = criar_movimento(self.conta, mes_atras(2, dia=10), "-100.00")
        segundo = criar_movimento(self.conta, mes_atras(2, dia=11), "-100.00")
        lancamento = criar_lancamento(self.usuario, valor="100.00", data=mes_atras(2, dia=10))
        self.assertEqual(services.auto_conciliar(self.conta, self.usuario), 1)
        primeiro.refresh_from_db()
        segundo.refresh_from_db()
        self.assertEqual(primeiro.lancamento, lancamento)
        self.assertEqual(segundo.situacao, MovimentoBancario.Situacao.PENDENTE)


class SepararDiferencaTests(TestCase):
    """Venda recebida parte em PIX e parte em dinheiro: só o que passou pelo banco fica na conta."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("tesouraria", financeiro=True)
        cls.conta = criar_conta(saldo_inicial="0", data_saldo_inicial=mes_atras(6))

    def _venda(self, valor="2097.00", **extra):
        extra.setdefault("forma_pagamento", Lancamento.FormaPagamento.DINHEIRO_PIX)
        return criar_lancamento(self.usuario, tipo=RECEITA, valor=valor, data=mes_atras(2, dia=10),
                                descricao="Venda na feira", **extra)

    def test_separa_a_parte_que_nao_passou_pelo_banco(self):
        venda = self._venda()
        pix = criar_movimento(self.conta, mes_atras(2, dia=10), "1500.00")
        conciliado = services.conciliar([pix], venda, self.usuario, separar_diferenca=True)

        separado = conciliado.lancamento_separado
        self.assertIsNotNone(separado)
        self.assertEqual(separado.valor, Decimal("597.00"))
        self.assertIsNone(separado.conta)
        self.assertEqual(separado.forma_pagamento, Lancamento.FormaPagamento.DINHEIRO)
        self.assertEqual((separado.tipo, separado.categoria, separado.unidade),
                         (venda.tipo, venda.categoria, venda.unidade))
        self.assertEqual(separado.situacao, Lancamento.Situacao.PAGO)
        self.assertIn("parte fora da conta bancária", separado.descricao)
        self.assertIn("R$ 597.00", separado.observacoes)

        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("1500.00"))
        self.assertEqual(venda.forma_pagamento, Lancamento.FormaPagamento.PIX)
        self.assertEqual(venda.conta, self.conta)
        self.assertIn(f"#{separado.pk}", venda.observacoes)
        # O total da venda é preservado e o saldo da conta bate com o banco.
        self.assertEqual(venda.valor + separado.valor, Decimal("2097.00"))
        self.assertEqual(self.conta.saldo_calculado(), Decimal("1500.00"))
        # Tudo auditado: criação do separado e alteração do original.
        self.assertTrue(AlteracaoFinanceira.objects.filter(lancamento_id_registrado=separado.pk,
                                                           acao=AlteracaoFinanceira.Acao.CRIACAO).exists())
        alteracao = AlteracaoFinanceira.objects.filter(lancamento_id_registrado=venda.pk,
                                                       acao=AlteracaoFinanceira.Acao.ALTERACAO).last()
        self.assertEqual(alteracao.valores_anteriores["valor"], "2097.00")

    def test_sem_a_opcao_ou_sem_diferenca_nao_separa(self):
        venda = self._venda(valor="100.00")
        pix = criar_movimento(self.conta, mes_atras(2, dia=10), "60.00")
        conciliado = services.conciliar([pix], venda, self.usuario)
        self.assertIsNone(conciliado.lancamento_separado)
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("100.00"))

        outra = self._venda(valor="80.00")
        m1 = criar_movimento(self.conta, mes_atras(2, dia=11), "50.00")
        m2 = criar_movimento(self.conta, mes_atras(2, dia=11), "30.00")
        conciliado = services.conciliar([m1, m2], outra, self.usuario, separar_diferenca=True)
        self.assertIsNone(conciliado.lancamento_separado)
        self.assertEqual(Lancamento.objects.count(), 2)

    def test_considera_movimentos_ja_vinculados(self):
        venda = self._venda(valor="100.00", forma_pagamento=Lancamento.FormaPagamento.PIX)
        primeiro = criar_movimento(self.conta, mes_atras(2, dia=10), "30.00")
        services.conciliar([primeiro], venda, self.usuario)
        segundo = criar_movimento(self.conta, mes_atras(2, dia=12), "50.00")
        conciliado = services.conciliar([segundo], venda, self.usuario, separar_diferenca=True)
        self.assertEqual(conciliado.lancamento_separado.valor, Decimal("20.00"))
        self.assertEqual(conciliado.lancamento_separado.forma_pagamento, Lancamento.FormaPagamento.PIX)
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("80.00"))
        self.assertEqual(venda.movimentos.count(), 2)

    def test_vinculos_posteriores_reincorporam_a_parte_separada(self):
        venda = self._venda()  # R$ 2.097,00 em dinheiro e PIX
        pix1 = criar_movimento(self.conta, mes_atras(2, dia=10), "1500.00")
        separado = services.conciliar([pix1], venda, self.usuario, separar_diferenca=True).lancamento_separado
        self.assertEqual(separado.separado_de_id, venda.pk)
        self.assertEqual(list(venda.partes_separadas.all()), [separado])

        # Outro PIX da mesma venda chega dias depois: volta para o lançamento original.
        pix2 = criar_movimento(self.conta, mes_atras(2, dia=12), "300.00")
        conciliado = services.conciliar([pix2], venda, self.usuario, separar_diferenca=True)
        self.assertEqual(conciliado.valor_reincorporado, Decimal("300.00"))
        self.assertIsNone(conciliado.lancamento_separado)
        venda.refresh_from_db()
        separado.refresh_from_db()
        self.assertEqual((venda.valor, separado.valor), (Decimal("1800.00"), Decimal("297.00")))
        self.assertIn("reincorporados", venda.observacoes)

        # O restante chega: a parte separada é toda reincorporada e excluída (com auditoria).
        pix3 = criar_movimento(self.conta, mes_atras(2, dia=14), "297.00")
        conciliado = services.conciliar([pix3], venda, self.usuario)
        self.assertEqual(conciliado.valor_reincorporado, Decimal("297.00"))
        self.assertFalse(Lancamento.objects.filter(pk=separado.pk).exists())
        self.assertTrue(AlteracaoFinanceira.objects.filter(lancamento_id_registrado=separado.pk,
                                                           acao=AlteracaoFinanceira.Acao.EXCLUSAO).exists())
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("2097.00"))
        self.assertEqual(venda.movimentos.count(), 3)
        self.assertEqual(self.conta.saldo_calculado(), Decimal("2097.00"))

    def test_sem_parte_separada_nada_e_reincorporado(self):
        venda = self._venda(valor="100.00")
        pix = criar_movimento(self.conta, mes_atras(2, dia=10), "120.00")
        conciliado = services.conciliar([pix], venda, self.usuario, separar_diferenca=True)
        self.assertEqual(conciliado.valor_reincorporado, Decimal("0"))
        self.assertIsNone(conciliado.lancamento_separado)
        venda.refresh_from_db()
        self.assertEqual(venda.valor, Decimal("100.00"))

    def test_pendente_separado_continua_pendente(self):
        venda = self._venda(valor="300.00", situacao=Lancamento.Situacao.PENDENTE)
        pix = criar_movimento(self.conta, mes_atras(2, dia=15), "200.00")
        conciliado = services.conciliar([pix], venda, self.usuario, separar_diferenca=True)
        self.assertEqual(conciliado.situacao, Lancamento.Situacao.PAGO)
        self.assertEqual(conciliado.lancamento_separado.situacao, Lancamento.Situacao.PENDENTE)
        self.assertEqual(conciliado.lancamento_separado.valor, Decimal("100.00"))


class FolhaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = criar_admin()

    def test_custo_reproduz_a_planilha_fopag(self):
        colaboradora = Colaborador(nome="Helena", unidade=confeitaria(), salario_base=Decimal("1819.25"))
        custo = colaboradora.custo()
        self.assertEqual(custo["salario"], Decimal("1819.25"))
        self.assertEqual(custo["fgts"], Decimal("139.35"))
        self.assertEqual(custo["decimo_terceiro"], Decimal("151.60"))
        self.assertEqual(custo["ferias"], Decimal("197.09"))
        self.assertEqual(custo["total"], Decimal("2307.29"))

    def test_custo_usa_os_parametros_informados(self):
        parametros = ParametrosFolha(fgts_percentual=Decimal("8.00"), fator_ferias=Decimal("1.000"))
        custo = Colaborador(nome="X", unidade=casa(), salario_base=Decimal("1200.00")).custo(parametros)
        self.assertEqual(custo["fgts"], Decimal("96.00"))
        self.assertEqual(custo["decimo_terceiro"], Decimal("100.00"))
        self.assertEqual(custo["ferias"], Decimal("100.00"))
        self.assertEqual(custo["total"], Decimal("1496.00"))

    def test_gerar_folha_cria_pendentes_sem_duplicar(self):
        helena = Colaborador.objects.create(nome="Helena", unidade=confeitaria(), salario_base=Decimal("1819.25"))
        Colaborador.objects.create(nome="Rosa", unidade=casa(), salario_base=Decimal("1500.00"))
        Colaborador.objects.create(nome="Desligada", unidade=casa(), salario_base=Decimal("1500.00"), ativo=False)
        mes = mes_atras(2, dia=17)

        criados, existentes = services.gerar_folha(mes, self.admin)
        self.assertEqual((len(criados), len(existentes)), (2, 0))
        folha = Lancamento.objects.get(referencia=f"folha:{helena.pk}:{mes:%Y-%m}")
        self.assertEqual(folha.valor, Decimal("2307.29"))
        self.assertEqual(folha.unidade, confeitaria())
        self.assertEqual(folha.categoria, Categoria.objects.get(nome="Folha de pagamento", tipo=DESPESA))
        self.assertEqual(folha.situacao, Lancamento.Situacao.PENDENTE)
        self.assertEqual(folha.origem, Lancamento.Origem.FOLHA)
        fim_do_mes = mes_atras(2, dia=31)
        self.assertEqual((folha.data, folha.vencimento), (fim_do_mes, fim_do_mes))
        helena.refresh_from_db()
        self.assertEqual(helena.contato.nome, "Helena")
        self.assertEqual(helena.contato.tipo, Contato.Tipo.COLABORADOR)

        criados, existentes = services.gerar_folha(mes, self.admin)
        self.assertEqual((len(criados), len(existentes)), (0, 2))
        self.assertEqual(Lancamento.objects.filter(origem=Lancamento.Origem.FOLHA).count(), 2)

        # Outro mês gera novos lançamentos.
        criados, _ = services.gerar_folha(mes_atras(1), self.admin)
        self.assertEqual(len(criados), 2)
