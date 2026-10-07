"""Rastreabilidade: histórico de alterações, imutabilidade e apresentação das diferenças."""

from datetime import datetime, timezone as dt_timezone

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from core.tests.fabricas import criar_usuario
from prontuario import services
from prontuario.apresentacao import _formatar, diferencas, entidade_legivel
from prontuario.models import Acolhida, HistoricoAlteracao, RelatorioVersao

from .fabricas import abrir_acolhimento_simples, criar_acolhida, criar_relatorio_simples, mes_atras


class HistoricoAlteracaoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = criar_usuario("assistente", first_name="Paula", last_name="Lima")
        cls.outra = criar_usuario("outra")

    def test_criacao_e_edicao_da_acolhida_registram_usuario_e_valores(self):
        acolhida = Acolhida(nome_completo="Joana Silva", cpf="")
        services.salvar_com_auditoria(acolhida, self.usuario)
        criacao = HistoricoAlteracao.objects.get(acolhida=acolhida)
        self.assertEqual(criacao.usuario, self.usuario)
        self.assertEqual(criacao.entidade, "Acolhida")
        self.assertEqual(criacao.entidade_id, acolhida.pk)
        # Na criação não há valor anterior; campos que continuam nulos não aparecem.
        self.assertTrue(all(valor is None for valor in criacao.valores_anteriores.values()))
        self.assertEqual(criacao.valores_novos["nome completo"], "Joana Silva")
        self.assertEqual(criacao.valores_novos["CPF"], "")
        self.assertNotIn("data de nascimento", criacao.valores_novos)
        self.assertEqual(set(criacao.valores_anteriores), set(criacao.valores_novos))

        acolhida.nome_social = "Jô"
        acolhida.escolaridade = "Médio completo"
        services.salvar_com_auditoria(acolhida, self.outra)
        edicao = HistoricoAlteracao.objects.filter(acolhida=acolhida).first()
        self.assertEqual(edicao.usuario, self.outra)
        self.assertEqual(edicao.valores_anteriores, {"nome social": "", "escolaridade": ""})
        self.assertEqual(edicao.valores_novos, {"nome social": "Jô", "escolaridade": "Médio completo"})

    def test_salvar_sem_mudanca_nao_registra(self):
        acolhida = criar_acolhida()
        services.salvar_com_auditoria(acolhida, self.usuario)
        self.assertFalse(HistoricoAlteracao.objects.filter(acolhida=acolhida).exists())

    def test_salvar_invalido_nao_grava_nem_registra(self):
        acolhida = criar_acolhida()
        acolhida.data_nascimento = mes_atras(400)
        acolhida.idade_informada = 30
        with self.assertRaises(ValidationError):
            services.salvar_com_auditoria(acolhida, self.usuario)
        self.assertFalse(HistoricoAlteracao.objects.filter(acolhida=acolhida).exists())
        self.assertIsNone(Acolhida.objects.get(pk=acolhida.pk).data_nascimento)

    def test_atualizar_historico_inicial_registra_alteracao(self):
        acolhida = criar_acolhida()
        abrir_acolhimento_simples(acolhida, self.usuario, mes_atras(2), relato="Relato antigo")
        services.atualizar_historico_inicial(
            acolhida, {"relato_inicial": "Relato revisado", "situacao_social": "Sem vínculos"}, self.outra
        )
        alteracao = HistoricoAlteracao.objects.filter(acolhida=acolhida, entidade="Histórico Inicial").first()
        self.assertEqual(alteracao.usuario, self.outra)
        self.assertEqual(alteracao.valores_anteriores["histórico inicial da assistente social"], "Relato antigo")
        self.assertEqual(alteracao.valores_novos["situação social"], "Sem vínculos")
        self.assertEqual(alteracao.valores_anteriores["atualizado por"], self.usuario.pk)
        self.assertEqual(alteracao.valores_novos["atualizado por"], self.outra.pk)

    def test_historico_de_alteracoes_e_imutavel(self):
        acolhida = Acolhida(nome_completo="Imutável")
        services.salvar_com_auditoria(acolhida, self.usuario)
        alteracao = HistoricoAlteracao.objects.get(acolhida=acolhida)
        alteracao.valores_novos = {"nome completo": "Adulterado"}
        with self.assertRaisesMessage(ValidationError, "imutável"):
            alteracao.save()
        with self.assertRaisesMessage(ValidationError, "imutável"):
            alteracao.delete()
        self.assertEqual(HistoricoAlteracao.objects.get(pk=alteracao.pk).valores_novos["nome completo"], "Imutável")

    def test_versao_de_relatorio_e_imutavel(self):
        acolhida = criar_acolhida()
        relatorio = criar_relatorio_simples(acolhida, mes_atras(1), self.usuario, resumo="A")
        services.corrigir_relatorio(
            relatorio, mes_atras(1), {"acompanhamento_realizado": "", "encaminhamentos": "", "resumo": "B"}, self.usuario
        )
        versao = RelatorioVersao.objects.get(relatorio=relatorio)
        versao.valores_novos = {}
        with self.assertRaisesMessage(ValidationError, "imutáveis"):
            versao.save()
        with self.assertRaisesMessage(ValidationError, "imutáveis"):
            versao.delete()
        self.assertEqual(RelatorioVersao.objects.get(pk=versao.pk).valores_novos["Resumo"], "B")


class ApresentacaoDiferencasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.paula = criar_usuario("paula", first_name="Paula", last_name="Lima")
        cls.rita = criar_usuario("rita", first_name="Rita", last_name="Alves")

    def test_distingue_criacao_de_alteracao_e_formata_datas_e_usuarios(self):
        acolhida = criar_acolhida("Ana Souza")
        abrir_acolhimento_simples(acolhida, self.paula, mes_atras(3), relato="Primeiro relato")
        services.corrigir_acolhimento(acolhida.acolhimentos.get(), {"data_entrada": mes_atras(2)}, self.rita)
        services.atualizar_historico_inicial(acolhida, {"relato_inicial": "Relato revisado"}, self.rita)

        itens = diferencas(HistoricoAlteracao.objects.filter(acolhida=acolhida).order_by("id"))
        por_titulo = {}
        for item in itens:
            por_titulo.setdefault(item.titulo, []).append(item)

        criacao_acolhimento, correcao = por_titulo["Acolhimento"]
        self.assertTrue(criacao_acolhimento.criacao)
        self.assertFalse(correcao.criacao)
        self.assertEqual(criacao_acolhimento.icone, "door-open")
        # Na criação, campos vazios não aparecem e o campo oculto "acolhida" é omitido.
        campos_criacao = {linha["campo"] for linha in criacao_acolhimento.linhas}
        self.assertIn("Data de entrada", campos_criacao)
        self.assertNotIn("Acolhida", campos_criacao)
        self.assertNotIn("Data de saída", campos_criacao)
        # Datas no formato dd/mm/aaaa.
        linha_data = next(l for l in correcao.linhas if l["campo"] == "Data de entrada")
        self.assertEqual(linha_data["antes"], mes_atras(3).strftime("%d/%m/%Y"))
        self.assertEqual(linha_data["depois"], mes_atras(2).strftime("%d/%m/%Y"))

        criacao_historico, atualizacao_historico = por_titulo["Histórico inicial"]
        self.assertTrue(criacao_historico.criacao)
        self.assertFalse(atualizacao_historico.criacao)
        self.assertEqual(atualizacao_historico.icone, "file-text")
        linha_usuario = next(l for l in atualizacao_historico.linhas if l["campo"] == "Atualizado por")
        self.assertEqual(linha_usuario["antes"], "Paula Lima")
        self.assertEqual(linha_usuario["depois"], "Rita Alves")
        linha_relato = next(
            l for l in atualizacao_historico.linhas if l["campo"] == "Histórico inicial da assistente social"
        )
        self.assertEqual((linha_relato["antes"], linha_relato["depois"]), ("Primeiro relato", "Relato revisado"))

    def test_lista_vazia(self):
        self.assertEqual(diferencas([]), [])

    def test_formatacao_de_valores(self):
        self.assertEqual(_formatar("status", "completo", {}), "Completo")
        self.assertEqual(_formatar("documentação disponível", "", {}), "Não informada")
        self.assertEqual(_formatar("documentação disponível", "parcial", {}), "Parcial")
        self.assertEqual(_formatar("observações", "", {}), "—")
        self.assertEqual(_formatar("observações", None, {}), "—")
        self.assertEqual(_formatar("acolhimento", 7, {}), "Acolhimento #7")
        self.assertEqual(_formatar("concluído", True, {}), "Sim")
        self.assertEqual(_formatar("concluído", False, {}), "Não")
        self.assertEqual(_formatar("motivos de saída", ["A", "B"], {}), "A, B")
        self.assertEqual(_formatar("motivos de saída", [], {}), "—")
        self.assertEqual(_formatar("criado por", 99, {}), "Usuário 99")
        self.assertEqual(_formatar("criado por", 5, {5: "Fulana"}), "Fulana")
        self.assertEqual(_formatar("data de entrada", "2026-09-01", {}), "01/09/2026")
        self.assertEqual(_formatar("nome completo", "Maria Lima", {}), "Maria Lima")
        self.assertEqual(entidade_legivel("RELATÓRIO MENSAL"), "Relatório mensal")
        self.assertEqual(entidade_legivel(""), "")

    @override_settings(TIME_ZONE="America/Sao_Paulo")
    def test_data_e_hora_aparecem_no_fuso_local(self):
        # Regressão: datas/horas gravadas em UTC (ex.: "concluído em") eram exibidas sem
        # conversão. 15:00 UTC deve aparecer como 12:00 em São Paulo.
        valor_utc = datetime(2026, 9, 1, 15, 0, tzinfo=dt_timezone.utc).isoformat()
        self.assertEqual(_formatar("concluído em", valor_utc, {}), "01/09/2026 12:00")
