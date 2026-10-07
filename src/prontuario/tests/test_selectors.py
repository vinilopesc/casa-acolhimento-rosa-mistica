"""Consultas de leitura: indicadores, série mensal, trajetória e pendências."""

from datetime import date, timedelta

from django.test import TestCase

from core.tests.fabricas import criar_usuario
from prontuario import selectors, services
from prontuario.models import Acolhida, MotivoSaida

from .fabricas import (
    abrir_acolhimento_simples,
    criar_acolhida,
    criar_relatorio_simples,
    hoje,
    mes_atras,
    registrar_saida_simples,
)


class CenarioMixin:
    """Cenário com datas relativas ao mês atual (M):

    - Ana: 1º acolhimento de M-5/01 a M-2/01; retorno em M-1/01 (aberto, documentação completa).
    - Bia: acolhimento de M-2/15 a M-1/15.
    - Carla: acolhimento aberto desde M-1/01, documentação parcial, 30 anos, faz aniversário neste mês.
    - Dora: acolhimento de M-8/01 a M-7/01 (fora do período analisado).
    """

    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        reintegracao = MotivoSaida.objects.get(descricao="Reintegração familiar")
        decisao = MotivoSaida.objects.get(descricao="Decisão da acolhida")

        cls.ana = criar_acolhida("Ana Lima")
        cls.e1 = abrir_acolhimento_simples(cls.ana, cls.usuario, mes_atras(5))
        cls.e1 = registrar_saida_simples(cls.e1, cls.usuario, mes_atras(2), motivos=[reintegracao])
        cls.e1b = abrir_acolhimento_simples(cls.ana, cls.usuario, mes_atras(1), situacao_documentacao="completa")

        cls.bia = criar_acolhida("Bia Souza")
        cls.e2 = abrir_acolhimento_simples(cls.bia, cls.usuario, mes_atras(2, dia=15))
        cls.e2 = registrar_saida_simples(cls.e2, cls.usuario, mes_atras(1, dia=15), motivos=[decisao])

        atual = hoje()
        cls.carla = criar_acolhida(
            "Carla Dias", data_nascimento=date(atual.year - 30, atual.month, 1), escolaridade="médio  completo"
        )
        cls.e3 = abrir_acolhimento_simples(cls.carla, cls.usuario, mes_atras(1), situacao_documentacao="parcial")

        cls.dora = criar_acolhida("Dora Reis")
        cls.e4 = abrir_acolhimento_simples(cls.dora, cls.usuario, mes_atras(8))
        cls.e4 = registrar_saida_simples(cls.e4, cls.usuario, mes_atras(7))

        # Relatórios: Carla em M-1, Ana em M (mês atual) e em M-4.
        criar_relatorio_simples(cls.carla, mes_atras(1), cls.usuario)
        criar_relatorio_simples(cls.ana, hoje(), cls.usuario)
        criar_relatorio_simples(cls.ana, mes_atras(4), cls.usuario)

        # Ana tem projeto de vida com objetivo (em rascunho); Carla não tem objetivos.
        projeto = services.obter_projeto(cls.ana, cls.usuario)
        services.adicionar_objetivo(projeto, "Retomar os estudos", cls.usuario)
        services.obter_projeto(cls.carla, cls.usuario)


class IndicadoresTests(CenarioMixin, TestCase):
    def _numeros(self, dados):
        return {n["rotulo"]: n for n in dados["numeros"]}

    def test_indicadores_gerais_do_periodo(self):
        dados = selectors.indicadores(mes_atras(2), hoje())
        numeros = self._numeros(dados)

        self.assertEqual(numeros["Acolhidas na Casa hoje"]["valor"], 2)
        self.assertEqual(numeros["Atendidas no período"]["valor"], 3)
        self.assertEqual(numeros["Entradas no período"]["valor"], 3)
        self.assertIn("1 retorno(s)", numeros["Entradas no período"]["contexto"])
        self.assertEqual(numeros["Saídas no período"]["valor"], 2)
        dias = [(mes_atras(2) - mes_atras(5)).days, (mes_atras(1, dia=15) - mes_atras(2, dia=15)).days]
        self.assertEqual(numeros["Permanência média"]["valor"], round(sum(dias) / 2))
        self.assertEqual(numeros["Documentação pendente"]["valor"], 1)
        self.assertTrue(numeros["Documentação pendente"]["alerta"])
        self.assertEqual(numeros["Relatórios mensais"]["valor"], 2)  # Carla (M-1) e Ana (M)
        self.assertEqual(numeros["Acolhidas com retorno"]["valor"], 1)
        self.assertIn("25,0%", numeros["Acolhidas com retorno"]["contexto"])
        self.assertEqual(dados["total_acolhidas"], 4)

    def test_cada_numero_informa_a_unidade(self):
        numeros = self._numeros(selectors.indicadores(mes_atras(2), hoje()))
        esperado = {
            "Acolhidas na Casa hoje": "acolhidas",
            "Atendidas no período": "acolhidas",
            "Entradas no período": "acolhimentos",
            "Saídas no período": "acolhimentos",
            "Permanência média": "dias",
            "Documentação pendente": "acolhimentos",
            "Relatórios mensais": "relatórios",
            "Acolhidas com retorno": "acolhidas",
        }
        self.assertEqual({rotulo: n["unidade"] for rotulo, n in numeros.items()}, esperado)

    def test_motivos_e_perfil(self):
        dados = selectors.indicadores(mes_atras(2), hoje())
        motivos = {item["rotulo"]: item["quantidade"] for item in dados["motivos_saida"].itens}
        self.assertEqual(motivos, {"Reintegração familiar": 1, "Decisão da acolhida": 1})
        self.assertEqual(dados["motivos_saida"].unidade, "registros de motivo")

        perfil = {dist.titulo: dist for dist in dados["perfil"]}
        faixas = {item["rotulo"]: item["quantidade"] for item in perfil["Faixa etária"].itens}
        self.assertEqual(faixas, {"25 a 34 anos": 1, "Não informado": 2})
        self.assertEqual(perfil["Faixa etária"].unidade, "acolhidas")
        # Texto livre é normalizado (espaços e maiúsculas) e agrupado.
        escolaridade = {item["rotulo"]: item["quantidade"] for item in perfil["Escolaridade"].itens}
        self.assertEqual(escolaridade, {"Médio completo": 1, "Não informado": 2})
        documentacao = {item["rotulo"]: item["quantidade"] for item in perfil["Documentação disponível"].itens}
        self.assertEqual(documentacao, {"Completa": 1, "Parcial": 1, "Não informado": 2})
        self.assertEqual(perfil["Documentação disponível"].unidade, "acolhimentos")

    def test_indicadores_filtrados_por_acolhida(self):
        dados = selectors.indicadores(mes_atras(2), hoje(), acolhida=self.ana)
        numeros = self._numeros(dados)
        self.assertEqual(numeros["Acolhidas na Casa hoje"]["valor"], 1)
        self.assertEqual(numeros["Entradas no período"]["valor"], 1)
        self.assertIn("1 retorno(s)", numeros["Entradas no período"]["contexto"])
        self.assertEqual(numeros["Saídas no período"]["valor"], 1)
        self.assertEqual(numeros["Permanência média"]["valor"], (mes_atras(2) - mes_atras(5)).days)
        self.assertEqual(numeros["Documentação pendente"]["valor"], 0)
        self.assertEqual(numeros["Relatórios mensais"]["valor"], 1)
        self.assertNotIn("Acolhidas com retorno", numeros)

    def test_periodo_sem_saidas_nao_tem_permanencia_media(self):
        numeros = self._numeros(selectors.indicadores(hoje(), hoje()))
        self.assertIsNone(numeros["Permanência média"]["valor"])
        self.assertEqual(numeros["Saídas no período"]["valor"], 0)


class SerieMensalTests(CenarioMixin, TestCase):
    def test_entradas_saidas_e_presentes_por_mes(self):
        serie = selectors.serie_mensal(6)
        self.assertEqual(len(serie), 6)
        self.assertEqual([p["mes"] for p in serie], [mes_atras(n) for n in range(5, -1, -1)])
        por_mes = {p["mes"]: p for p in serie}
        self.assertEqual((por_mes[mes_atras(5)]["entradas"], por_mes[mes_atras(5)]["saidas"]), (1, 0))
        self.assertEqual((por_mes[mes_atras(2)]["entradas"], por_mes[mes_atras(2)]["saidas"]), (1, 1))
        self.assertEqual((por_mes[mes_atras(1)]["entradas"], por_mes[mes_atras(1)]["saidas"]), (2, 1))
        self.assertEqual((por_mes[mes_atras(0)]["entradas"], por_mes[mes_atras(0)]["saidas"]), (0, 0))
        self.assertEqual(por_mes[mes_atras(2)]["presentes"], 1)  # só Bia no fim de M-2
        self.assertEqual(por_mes[mes_atras(1)]["presentes"], 2)  # Ana e Carla
        self.assertEqual(por_mes[mes_atras(0)]["presentes"], 2)
        self.assertEqual(max(p["altura_entradas"] for p in serie), 100.0)

    def test_serie_por_acolhida(self):
        serie = selectors.serie_mensal(6, acolhida=self.bia)
        self.assertEqual(sum(p["entradas"] for p in serie), 1)
        self.assertEqual(sum(p["saidas"] for p in serie), 1)

    def test_somar_meses(self):
        self.assertEqual(selectors.somar_meses(date(2026, 1, 15), -1), date(2025, 12, 1))
        self.assertEqual(selectors.somar_meses(date(2026, 11, 1), 3), date(2027, 2, 1))


class TrajetoriaTests(CenarioMixin, TestCase):
    def test_trechos_da_trajetoria(self):
        dados = selectors.trajetoria(list(self.ana.acolhimentos.all()))
        self.assertEqual(dados["passagens"], 2)
        primeiro, segundo = dados["trechos"]
        self.assertEqual((primeiro["numero"], segundo["numero"]), (1, 2))
        self.assertEqual(primeiro["episodio"], self.e1)
        self.assertFalse(primeiro["aberto"])
        self.assertTrue(segundo["aberto"])
        self.assertEqual(primeiro["esquerda"], 0)
        self.assertLessEqual(segundo["direita"], 100)
        self.assertLess(primeiro["esquerda"] + primeiro["largura"], segundo["esquerda"] + 0.001)
        self.assertEqual(dados["escala"][0], mes_atras(5))
        self.assertEqual(dados["escala"][-1], hoje())
        self.assertEqual(dados["total_dias"], self.e1.dias + self.e1b.dias)

    def test_trajetoria_vazia(self):
        self.assertIsNone(selectors.trajetoria([]))

    def test_passagem_curta_tem_janela_minima(self):
        acolhida = criar_acolhida("Recente")
        acolhimento = abrir_acolhimento_simples(acolhida, self.usuario, hoje() - timedelta(days=5))
        dados = selectors.trajetoria([acolhimento])
        trecho = dados["trechos"][0]
        self.assertGreater(trecho["esquerda"], 80)
        self.assertGreaterEqual(trecho["largura"], 0.8)
        self.assertEqual((dados["escala"][-1] - dados["escala"][0]).days, 60)


class PendenciasTests(CenarioMixin, TestCase):
    def test_pendencias_do_mes(self):
        pend = selectors.pendencias()
        self.assertEqual(pend["mes"], mes_atras(0))
        self.assertEqual(pend["sem_relatorio"], [self.carla])
        self.assertEqual(pend["documentacao"], [self.e3])
        self.assertEqual(pend["sem_projeto"], [self.carla])
        self.assertEqual(pend["aniversariantes"], [self.carla])
        self.assertEqual(pend["total"], 3)

    def test_acolhidas_sem_relatorio_do_mes(self):
        self.assertEqual(list(selectors.acolhidas_sem_relatorio_do_mes()), [self.carla])
        self.assertEqual(list(selectors.acolhidas_sem_relatorio_do_mes(mes_atras(1, dia=20))), [self.ana])
        # Quem já saiu (Bia, Dora) não entra na lista.
        criar_relatorio_simples(self.carla, hoje(), self.usuario)
        self.assertEqual(list(selectors.acolhidas_sem_relatorio_do_mes()), [])

    def test_presentes_hoje_marca_pendencia_do_relatorio(self):
        presentes = {p["acolhida"]: p for p in selectors.presentes_hoje()}
        self.assertEqual(set(presentes), {self.ana, self.carla})
        self.assertFalse(presentes[self.ana]["pendente"])
        self.assertTrue(presentes[self.carla]["pendente"])

    def test_acolhida_sem_nenhum_acolhimento_nao_esta_na_casa(self):
        # Regressão: um filtro pelo relacionamento (LEFT JOIN) fazia a acolhida sem nenhum
        # acolhimento satisfazer "data_saida IS NULL" e aparecer como "na Casa".
        eva = criar_acolhida("Eva Prado")
        self.assertNotIn(eva, list(selectors.acolhidas_sem_relatorio_do_mes()))
        self.assertNotIn(eva, selectors.pendencias()["sem_relatorio"])
        self.assertNotIn(eva, list(Acolhida.objects.acolhidas_agora()))

    def test_projeto_em_rascunho_com_objetivos_nao_e_pendencia(self):
        # Decisão da spec: rascunho é o estado normal até a conclusão manual; só o projeto
        # sem objetivos é pendência. Ana tem projeto em rascunho com objetivo.
        pend = selectors.pendencias()
        self.assertNotIn(self.ana, pend["sem_projeto"])


class FuncoesDeAgrupamentoTests(TestCase):
    def test_faixa_etaria(self):
        casos = {None: "Não informado", 16: "Até 17 anos", 18: "18 a 24 anos", 30: "25 a 34 anos",
                 44: "35 a 44 anos", 59: "45 a 59 anos", 60: "60 anos ou mais"}
        for idade, faixa in casos.items():
            with self.subTest(idade=idade):
                self.assertEqual(selectors.faixa_etaria(idade), faixa)

    def test_faixa_filhos(self):
        casos = {None: "Não informado", 0: "Sem filhos", 1: "1 filho(a)", 2: "2 filhos(as)", 5: "3 ou mais filhos(as)"}
        for filhos, faixa in casos.items():
            with self.subTest(filhos=filhos):
                self.assertEqual(selectors.faixa_filhos(filhos), faixa)

    def test_distribuicao_agrupa_excedentes_em_outros(self):
        valores = ["CRAS"] * 3 + ["creas"] * 2 + ["UBS", "Igreja", "", None]
        dist = selectors.Distribuicao.de_valores("Encaminhamento", "acolhimentos", valores, limite=2)
        self.assertEqual([(i["rotulo"], i["quantidade"]) for i in dist.itens], [("CRAS", 3), ("Creas", 2), ("Outros", 4)])
        self.assertEqual(dist.total, 9)
        self.assertEqual(dist.itens[0]["percentual"], 33.3)
        self.assertEqual(dist.itens[0]["largura"], 75.0)

    def test_distribuicao_vazia(self):
        dist = selectors.Distribuicao.de_valores("Vazia", "acolhidas", [])
        self.assertEqual((dist.itens, dist.total), ([], 0))

    def test_relatorio_do_mes(self):
        usuario = criar_usuario("assistente")
        acolhida = criar_acolhida()
        self.assertIsNone(selectors.relatorio_do_mes(acolhida))
        relatorio = criar_relatorio_simples(acolhida, mes_atras(1), usuario)
        self.assertEqual(selectors.relatorio_do_mes(acolhida, mes_atras(1, dia=20)), relatorio)
