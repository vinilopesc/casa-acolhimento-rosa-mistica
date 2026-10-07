"""Regressões apontadas na revisão de código do prontuário."""

from django.test import TestCase
from django.urls import reverse

from core.tests.fabricas import criar_usuario
from prontuario.models import Acolhida

from .fabricas import (
    abrir_acolhimento_simples,
    criar_acolhida,
    criar_relatorio_simples,
    hoje,
    mes_atras,
    registrar_saida_simples,
)


class RegressoesBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")

    def setUp(self):
        self.client.force_login(self.usuario)


class RelatoriosDoMesNoPainelTests(RegressoesBase):
    def test_relatorio_de_quem_saiu_nao_conta_como_feito(self):
        presente = criar_acolhida("Clara Presente")
        abrir_acolhimento_simples(presente, self.usuario, mes_atras(2))
        egressa = criar_acolhida("Diana Egressa")
        acolhimento = abrir_acolhimento_simples(egressa, self.usuario, mes_atras(2))
        criar_relatorio_simples(egressa, hoje(), self.usuario)
        registrar_saida_simples(acolhimento, self.usuario, hoje())

        resposta = self.client.get(reverse("prontuario:painel"))
        self.assertEqual(resposta.context["relatorios_esperados"], 1)
        self.assertEqual(resposta.context["relatorios_mes"], 0)

        criar_relatorio_simples(presente, hoje(), self.usuario)
        resposta = self.client.get(reverse("prontuario:painel"))
        self.assertEqual(resposta.context["relatorios_mes"], 1)


class BuscaPorCpfTests(RegressoesBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.maria = criar_acolhida("Maria do CPF", cpf="529.982.247-25")
        cls.outra = criar_acolhida("Outra Pessoa")

    def test_cpf_so_com_digitos_encontra_o_cpf_formatado(self):
        for termo in ("52998224725", "529.982.247-25", "529982"):
            with self.subTest(termo=termo):
                self.assertEqual(list(Acolhida.objects.buscar(termo)), [self.maria])

    def test_lista_e_busca_geral_encontram_pelo_cpf(self):
        resposta = self.client.get(reverse("prontuario:acolhida_lista"), {"q": "52998224725"})
        self.assertEqual([a.pk for a in resposta.context["pagina"]], [self.maria.pk])
        resposta = self.client.get(reverse("busca"), {"q": "52998224725"})
        self.assertContains(resposta, "Maria do CPF")

    def test_numero_curto_continua_buscando_pelo_id(self):
        self.assertIn(self.outra, Acolhida.objects.buscar(str(self.outra.pk)))


class OrdemPorEntradaTests(RegressoesBase):
    def test_entrada_mais_recente_lista_egressas_por_ultimo(self):
        egressa = criar_acolhida("Ana Egressa")
        registrar_saida_simples(abrir_acolhimento_simples(egressa, self.usuario, mes_atras(6)), self.usuario,
                                mes_atras(4))
        antiga = criar_acolhida("Bia Antiga")
        abrir_acolhimento_simples(antiga, self.usuario, mes_atras(3))
        recente = criar_acolhida("Carla Recente")
        abrir_acolhimento_simples(recente, self.usuario, mes_atras(1))

        resposta = self.client.get(reverse("prontuario:acolhida_lista"), {"ordem": "entrada"})
        self.assertEqual([a.pk for a in resposta.context["pagina"]], [recente.pk, antiga.pk, egressa.pk])


class AnoForaDaFaixaTests(RegressoesBase):
    def test_telas_com_ano_0001_nao_quebram(self):
        acolhida = criar_acolhida("Eva Teste")
        abrir_acolhimento_simples(acolhida, self.usuario, mes_atras(2))
        urls = [
            (reverse("prontuario:indicadores"), {"fim": "0001-03-15"}),
            (reverse("prontuario:indicadores"), {"inicio": "0001-01-01"}),
            (reverse("prontuario:indicadores_exportar"), {"fim": "0001-03-15"}),
            (reverse("prontuario:relatorio_novo", args=[acolhida.pk]), {"mes": "0001-01"}),
        ]
        for url, parametros in urls:
            with self.subTest(url=url, parametros=parametros):
                self.assertEqual(self.client.get(url, parametros).status_code, 200)
