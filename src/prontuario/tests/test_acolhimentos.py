"""Regras de abertura, saída, retorno e correção de acolhimentos."""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.tests.fabricas import criar_admin, criar_usuario
from prontuario import services
from prontuario.forms import SaidaForm
from prontuario.models import Acolhimento, HistoricoAlteracao, HistoricoInicial, MotivoSaidaUsado

from .fabricas import (
    abrir_acolhimento_simples,
    criar_acolhida,
    criar_motivo,
    hoje,
    mes_atras,
    motivo_padrao,
    registrar_saida_simples,
)


class AberturaDeAcolhimentoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.outra = criar_usuario("outra")

    def setUp(self):
        self.acolhida = criar_acolhida()

    def test_primeira_entrada_cria_historico_inicial(self):
        acolhimento = services.abrir_acolhimento(
            self.acolhida,
            {"data_entrada": mes_atras(3), "forma_encaminhamento": "CREAS"},
            {"relato_inicial": "Chegou encaminhada pelo CREAS.", "demanda_inicial": "Moradia"},
            self.usuario,
        )
        self.assertTrue(acolhimento.aberto)
        self.assertEqual(acolhimento.criado_por, self.usuario)
        historico = HistoricoInicial.objects.get(acolhida=self.acolhida)
        self.assertEqual(historico.relato_inicial, "Chegou encaminhada pelo CREAS.")
        self.assertEqual(historico.atualizado_por, self.usuario)
        # A criação do histórico e do acolhimento ficam no histórico de alterações.
        entidades = set(HistoricoAlteracao.objects.filter(acolhida=self.acolhida).values_list("entidade", flat=True))
        self.assertEqual(entidades, {"Histórico Inicial", "Acolhimento"})

    def test_retorno_atualiza_o_mesmo_historico_inicial(self):
        primeiro = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(6), relato="Relato da 1ª passagem")
        historico_id = HistoricoInicial.objects.get(acolhida=self.acolhida).pk
        registrar_saida_simples(primeiro, self.usuario, mes_atras(4))

        segundo = services.abrir_acolhimento(
            self.acolhida,
            {"data_entrada": mes_atras(2)},
            {"relato_inicial": "Relato atualizado no retorno", "observacoes": "Retorno"},
            self.outra,
        )
        self.assertEqual(HistoricoInicial.objects.filter(acolhida=self.acolhida).count(), 1)
        historico = HistoricoInicial.objects.get(acolhida=self.acolhida)
        self.assertEqual(historico.pk, historico_id)
        self.assertEqual(historico.relato_inicial, "Relato atualizado no retorno")
        self.assertEqual(historico.atualizado_por, self.outra)
        self.assertEqual(self.acolhida.acolhimentos.count(), 2)
        self.assertTrue(segundo.aberto)
        primeiro.refresh_from_db()
        self.assertFalse(primeiro.aberto)
        # A atualização do histórico guarda o valor anterior e o novo.
        alteracao = HistoricoAlteracao.objects.filter(
            acolhida=self.acolhida, entidade="Histórico Inicial", usuario=self.outra
        ).get()
        self.assertEqual(alteracao.valores_anteriores["histórico inicial da assistente social"], "Relato da 1ª passagem")
        self.assertEqual(alteracao.valores_novos["histórico inicial da assistente social"], "Relato atualizado no retorno")

    def test_nao_permite_dois_acolhimentos_abertos(self):
        abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(2))
        with self.assertRaisesMessage(ValidationError, "já tem um acolhimento aberto"):
            abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(1))
        self.assertEqual(self.acolhida.acolhimentos.count(), 1)

    def test_restricao_do_banco_impede_dois_acolhimentos_abertos(self):
        abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(2))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Acolhimento.objects.create(acolhida=self.acolhida, data_entrada=mes_atras(1), criado_por=self.usuario)

    def test_nova_entrada_nao_pode_anteceder_a_ultima_saida(self):
        primeiro = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(6))
        registrar_saida_simples(primeiro, self.usuario, mes_atras(3, dia=15))
        with self.assertRaisesMessage(ValidationError, "não pode anteceder a saída"):
            abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(3, dia=14))
        # No mesmo dia da saída é permitido (saída e retorno no mesmo dia).
        abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(3, dia=15))
        self.assertEqual(self.acolhida.acolhimentos.count(), 2)

    def test_entrada_no_futuro_e_recusada(self):
        with self.assertRaises(ValidationError):
            abrir_acolhimento_simples(self.acolhida, self.usuario, hoje() + timedelta(days=1))
        self.assertFalse(self.acolhida.acolhimentos.exists())
        self.assertFalse(HistoricoInicial.objects.filter(acolhida=self.acolhida).exists())

    def test_relato_inicial_e_obrigatorio(self):
        with self.assertRaises(ValidationError):
            abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(1), relato="")
        self.assertFalse(self.acolhida.acolhimentos.exists())
        self.assertFalse(HistoricoInicial.objects.filter(acolhida=self.acolhida).exists())


class SaidaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")

    def setUp(self):
        self.acolhida = criar_acolhida()
        self.acolhimento = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(3))

    def test_saida_exige_ao_menos_um_motivo(self):
        with self.assertRaisesMessage(ValidationError, "pelo menos um motivo"):
            services.registrar_saida(self.acolhimento, mes_atras(1), "", [], self.usuario)
        self.acolhimento.refresh_from_db()
        self.assertTrue(self.acolhimento.aberto)

    def test_formulario_de_saida_exige_motivo(self):
        form = SaidaForm({"data_saida": mes_atras(1).isoformat(), "observacoes_saida": ""})
        self.assertFalse(form.is_valid())
        self.assertIn("motivos", form.errors)

    def test_saida_nao_aceita_motivo_desativado(self):
        desativado = criar_motivo("Motivo antigo", ativo=False)
        with self.assertRaisesMessage(ValidationError, "desativado"):
            services.registrar_saida(self.acolhimento, mes_atras(1), "", [desativado], self.usuario)
        self.acolhimento.refresh_from_db()
        self.assertTrue(self.acolhimento.aberto)
        # O formulário também não oferece o motivo desativado.
        form = SaidaForm({"data_saida": mes_atras(1).isoformat(), "motivos": [desativado.pk]})
        self.assertFalse(form.is_valid())
        self.assertIn("motivos", form.errors)

    def test_saida_nao_aceita_data_futura(self):
        amanha = hoje() + timedelta(days=1)
        with self.assertRaises(ValidationError):
            registrar_saida_simples(self.acolhimento, self.usuario, amanha)
        form = SaidaForm({"data_saida": amanha.isoformat(), "motivos": [motivo_padrao().pk]})
        self.assertFalse(form.is_valid())
        self.assertIn("data_saida", form.errors)

    def test_saida_nao_pode_ser_anterior_a_entrada(self):
        with self.assertRaisesMessage(ValidationError, "antes da entrada"):
            registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(4))
        self.acolhimento.refresh_from_db()
        self.assertTrue(self.acolhimento.aberto)

    def test_saida_registra_motivos_e_encerra(self):
        outro = criar_motivo("Mudança de cidade")
        acolhimento = services.registrar_saida(
            self.acolhimento, mes_atras(1), "Saiu com a família.", [motivo_padrao(), outro], self.usuario
        )
        self.assertFalse(acolhimento.aberto)
        self.assertEqual(acolhimento.observacoes_saida, "Saiu com a família.")
        self.assertEqual(
            sorted(acolhimento.motivos_saida_registrados.values_list("descricao_registrada", flat=True)),
            ["Mudança de cidade", "Reintegração familiar"],
        )
        alteracao = HistoricoAlteracao.objects.filter(acolhida=self.acolhida, entidade="Acolhimento").first()
        self.assertEqual(alteracao.usuario, self.usuario)
        self.assertEqual(alteracao.valores_anteriores["data de saída"], None)
        self.assertEqual(alteracao.valores_novos["data de saída"], mes_atras(1).isoformat())
        self.assertEqual(alteracao.valores_anteriores["Motivos de saída"], [])
        self.assertEqual(len(alteracao.valores_novos["Motivos de saída"]), 2)

    def test_saida_duplicada_e_recusada(self):
        registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(1))
        with self.assertRaisesMessage(ValidationError, "já foi encerrado"):
            registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(1))

    def test_texto_do_motivo_e_preservado_apos_renomear(self):
        motivo = criar_motivo("Reintegração com a família de origem")
        registrar_saida_simples(self.acolhimento, self.usuario, mes_atras(1), motivos=[motivo])
        motivo.descricao = "Retorno à família"
        motivo.save()
        uso = MotivoSaidaUsado.objects.get(acolhimento=self.acolhimento)
        self.assertEqual(uso.descricao_registrada, "Reintegração com a família de origem")
        self.assertEqual(uso.motivo.descricao, "Retorno à família")


class CorrecaoDeAcolhimentoTests(TestCase):
    """Correções de entrada e saída respeitando a cronologia dos acolhimentos."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente")
        cls.admin = criar_admin()

    def setUp(self):
        self.acolhida = criar_acolhida()
        # 1ª passagem: M-6/01 a M-4/10; 2ª passagem: M-3/01 a M-2/10; 3ª: M-1/01, aberta.
        self.a1 = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(6))
        registrar_saida_simples(self.a1, self.usuario, mes_atras(4, dia=10))
        self.a2 = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(3))
        registrar_saida_simples(self.a2, self.usuario, mes_atras(2, dia=10))
        self.a3 = abrir_acolhimento_simples(self.acolhida, self.usuario, mes_atras(1))

    def test_corrigir_acolhimento_impede_sobreposicao(self):
        with self.assertRaisesMessage(ValidationError, "sobrepor"):
            services.corrigir_acolhimento(self.a3, {"data_entrada": mes_atras(2, dia=5)}, self.usuario)
        with self.assertRaisesMessage(ValidationError, "sobrepor"):
            # A 2ª passagem não pode começar antes da saída da 1ª.
            services.corrigir_acolhimento(self.a2, {"data_entrada": mes_atras(4, dia=1)}, self.usuario)
        self.a3.refresh_from_db()
        self.assertEqual(self.a3.data_entrada, mes_atras(1))

    def test_corrigir_acolhimento_sem_sobreposicao_registra_alteracao(self):
        nova_data = mes_atras(2, dia=20)
        services.corrigir_acolhimento(
            self.a3, {"data_entrada": nova_data, "situacao_documentacao": "parcial"}, self.usuario
        )
        self.a3.refresh_from_db()
        self.assertEqual(self.a3.data_entrada, nova_data)
        alteracao = HistoricoAlteracao.objects.filter(entidade="Acolhimento", entidade_id=self.a3.pk).first()
        self.assertEqual(alteracao.valores_anteriores["data de entrada"], mes_atras(1).isoformat())
        self.assertEqual(alteracao.valores_novos["data de entrada"], nova_data.isoformat())
        self.assertEqual(alteracao.valores_novos["documentação disponível"], "parcial")

    def test_corrigir_entrada_no_mesmo_dia_da_saida_anterior_e_permitido(self):
        services.corrigir_acolhimento(self.a3, {"data_entrada": mes_atras(2, dia=10)}, self.usuario)
        self.a3.refresh_from_db()
        self.assertEqual(self.a3.data_entrada, mes_atras(2, dia=10))

    def test_corrigir_entrada_depois_da_propria_saida_e_recusado(self):
        with self.assertRaises(ValidationError):
            services.corrigir_acolhimento(self.a2, {"data_entrada": mes_atras(2, dia=20)}, self.usuario)

    def test_corrigir_saida_respeita_entrada_do_acolhimento_seguinte(self):
        motivos = [motivo_padrao()]
        with self.assertRaisesMessage(ValidationError, "posterior à entrada do acolhimento seguinte"):
            services.corrigir_saida(self.a2, mes_atras(1, dia=2), "", motivos, self.usuario)
        # Igual à entrada seguinte é aceito.
        services.corrigir_saida(self.a2, mes_atras(1), "Corrigida", motivos, self.usuario)
        self.a2.refresh_from_db()
        self.assertEqual(self.a2.data_saida, mes_atras(1))
        self.assertEqual(self.a2.observacoes_saida, "Corrigida")

    def test_corrigir_saida_nao_pode_ficar_antes_da_entrada(self):
        with self.assertRaises(ValidationError):
            services.corrigir_saida(self.a2, mes_atras(4, dia=20), "", [motivo_padrao()], self.usuario)

    def test_corrigir_saida_troca_motivos_preservando_texto_dos_mantidos(self):
        motivo = motivo_padrao()
        motivo.descricao = "Reintegração familiar (renomeado)"
        motivo.save()
        novo = criar_motivo("Encaminhada para república")
        services.corrigir_saida(self.a2, mes_atras(2, dia=10), "", [motivo, novo], self.usuario)
        textos = sorted(self.a2.motivos_saida_registrados.values_list("descricao_registrada", flat=True))
        # O motivo mantido conserva o texto da época; o novo copia o texto atual.
        self.assertEqual(textos, ["Encaminhada para república", "Reintegração familiar"])

    def test_corrigir_saida_exige_motivo_e_saida_registrada(self):
        with self.assertRaisesMessage(ValidationError, "pelo menos um motivo"):
            services.corrigir_saida(self.a2, mes_atras(2, dia=10), "", [], self.usuario)
        with self.assertRaisesMessage(ValidationError, "ainda não tem saída"):
            services.corrigir_saida(self.a3, mes_atras(1, dia=2), "", [motivo_padrao()], self.usuario)

    def test_corrigir_saida_nao_aceita_novo_motivo_desativado(self):
        desativado = criar_motivo("Desativado", ativo=False)
        with self.assertRaisesMessage(ValidationError, "desativado"):
            services.corrigir_saida(self.a2, mes_atras(2, dia=10), "", [motivo_padrao(), desativado], self.usuario)
        self.assertEqual(self.a2.motivos_saida_registrados.count(), 1)

    def test_desfazer_saida_somente_superusuario(self):
        services.registrar_saida(self.a3, mes_atras(1, dia=5), "", [motivo_padrao()], self.usuario)
        with self.assertRaises(PermissionDenied):
            services.desfazer_saida(self.a3, self.usuario)
        self.a3.refresh_from_db()
        self.assertFalse(self.a3.aberto)

    def test_desfazer_saida_somente_no_acolhimento_mais_recente(self):
        with self.assertRaisesMessage(ValidationError, "mais recente"):
            services.desfazer_saida(self.a2, self.admin)
        # Também não reabre se já houver um acolhimento aberto.
        with self.assertRaisesMessage(ValidationError, "já está aberto"):
            services.desfazer_saida(self.a3, self.admin)

    def test_desfazer_saida_reabre_o_mais_recente(self):
        services.registrar_saida(self.a3, mes_atras(1, dia=5), "Engano", [motivo_padrao()], self.usuario)
        services.desfazer_saida(self.a3, self.admin)
        self.a3.refresh_from_db()
        self.assertTrue(self.a3.aberto)
        self.assertEqual(self.a3.observacoes_saida, "")
        self.assertFalse(self.a3.motivos_saida_registrados.exists())
        alteracao = HistoricoAlteracao.objects.filter(entidade_id=self.a3.pk, usuario=self.admin).get()
        self.assertEqual(alteracao.valores_novos["data de saída"], None)
        self.assertEqual(alteracao.valores_novos["Motivos de saída"], [])
