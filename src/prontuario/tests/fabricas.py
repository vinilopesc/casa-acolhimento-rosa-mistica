"""Fábricas de dados do prontuário para os testes.

As datas são sempre relativas a `timezone.localdate()` e ficam no passado (ou hoje),
para que os testes não dependam do dia em que são executados.
"""

import calendar
from datetime import date

from django.utils import timezone

from prontuario import services
from prontuario.models import Acolhida, MotivoSaida


def hoje():
    return timezone.localdate()


def mes_atras(meses, dia=1):
    """Data no mês que fica `meses` meses antes do mês atual (dia limitado ao fim do mês).

    Com `meses >= 1` a data está sempre no passado, qualquer que seja o dia de hoje.
    """
    atual = hoje()
    indice = atual.year * 12 + (atual.month - 1) - meses
    ano, mes = indice // 12, indice % 12 + 1
    return date(ano, mes, min(dia, calendar.monthrange(ano, mes)[1]))


def criar_acolhida(nome="Maria das Dores", **campos):
    acolhida = Acolhida(nome_completo=nome, **campos)
    acolhida.full_clean()
    acolhida.save()
    return acolhida


def criar_motivo(descricao="Motivo de teste", ativo=True):
    return MotivoSaida.objects.create(descricao=descricao, ativo=ativo)


def motivo_padrao():
    """Um dos motivos criados pela migração inicial."""
    return MotivoSaida.objects.get(descricao="Reintegração familiar")


def abrir_acolhimento_simples(acolhida, usuario, data_entrada=None, relato="Relato inicial da assistente social.", **campos):
    campos_entrada = {"data_entrada": data_entrada or mes_atras(6), **campos}
    return services.abrir_acolhimento(acolhida, campos_entrada, {"relato_inicial": relato}, usuario)


def registrar_saida_simples(acolhimento, usuario, data_saida, motivos=None, observacoes=""):
    return services.registrar_saida(acolhimento, data_saida, observacoes, motivos or [motivo_padrao()], usuario)


def criar_relatorio_simples(acolhida, mes, usuario, resumo="Resumo do mês."):
    return services.criar_relatorio(
        acolhida,
        mes.replace(day=1),
        {"acompanhamento_realizado": "Atendimento individual.", "encaminhamentos": "", "resumo": resumo},
        usuario,
    )
