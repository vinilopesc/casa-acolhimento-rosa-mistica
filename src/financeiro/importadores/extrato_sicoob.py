"""Leitura do extrato de conta corrente no layout de planilha usado pela Casa (Sicoob).

Colunas esperadas no cabeçalho: Data, Histórico, Forma, Pagador / Favorecido, CPF/CNPJ,
Remetente (REM.), Documento, Observação, Crédito (R$), Débito (R$), Saldo (R$).
A linha "SALDO ANTERIOR" informa o saldo de abertura; "TOTAIS" encerra os movimentos.
"""

import re
import warnings
from io import BytesIO

from openpyxl import load_workbook

from .comum import (
    ArquivoInvalido,
    ExtratoLido,
    MovimentoLido,
    gerar_identificadores,
    normalizar,
    para_data,
    para_decimal,
    texto,
    verificar_xlsx,
)

COLUNAS = {
    "data": ("data",),
    "historico": ("historico",),
    "forma": ("forma",),
    "contraparte": ("pagador / favorecido", "pagador/favorecido", "favorecido", "pagador"),
    "documento_contraparte": ("cpf/cnpj", "cpf / cnpj"),
    "remetente": ("remetente (rem.)", "remetente"),
    "documento": ("documento",),
    "observacao": ("observacao",),
    "credito": ("credito (r$)", "credito"),
    "debito": ("debito (r$)", "debito"),
    "saldo": ("saldo (r$)", "saldo"),
}
LIMITE_LINHAS = 20000


def _mapear_cabecalho(linha):
    nomes = [normalizar(celula) for celula in linha]
    mapa = {}
    for chave, aceitos in COLUNAS.items():
        for indice, nome in enumerate(nomes):
            if nome in aceitos and chave not in mapa:
                mapa[chave] = indice
    return mapa


def ler_extrato_planilha(conteudo):
    verificar_xlsx(conteudo)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            livro = load_workbook(BytesIO(conteudo), data_only=True, read_only=True)
        except Exception as erro:  # arquivo corrompido ou não-xlsx
            raise ArquivoInvalido("Não foi possível abrir a planilha. Envie o arquivo .xlsx do extrato.") from erro

    extrato = ExtratoLido(formato="planilha")
    planilha_movimentos = None
    for planilha in livro.worksheets:
        linhas = list(planilha.iter_rows(max_row=LIMITE_LINHAS, values_only=True))
        for indice, linha in enumerate(linhas):
            mapa = _mapear_cabecalho(linha)
            if {"data", "historico", "credito", "debito"} <= mapa.keys():
                planilha_movimentos = (linhas, indice, mapa)
                break
        # Resumo: saldo final informado pelo banco
        for linha in linhas:
            if linha and normalizar(linha[0]).startswith("saldo final informado"):
                extrato.saldo_final_informado = para_decimal(linha[1] if len(linha) > 1 else None)
        if planilha_movimentos and planilha_movimentos[0] is linhas:
            for linha in linhas[: planilha_movimentos[1]]:
                if not linha or linha[0] is None:
                    continue
                rotulo = normalizar(linha[0])
                valor = texto(linha[1]) if len(linha) > 1 else ""
                if rotulo == "conta":
                    extrato.conta_descricao = valor
                elif rotulo == "periodo":
                    datas = re.findall(r"\d{2}/\d{2}/\d{4}", valor)
                    if len(datas) == 2:
                        extrato.periodo_inicio, extrato.periodo_fim = para_data(datas[0]), para_data(datas[1])
    livro.close()

    if not planilha_movimentos:
        raise ArquivoInvalido(
            "Não encontramos o cabeçalho do extrato (Data, Histórico, Crédito, Débito). "
            "Confira se é a planilha do extrato Sicoob."
        )
    linhas, indice_cabecalho, mapa = planilha_movimentos

    def celula(linha, chave):
        posicao = mapa.get(chave)
        return linha[posicao] if posicao is not None and posicao < len(linha) else None

    for linha in linhas[indice_cabecalho + 1:]:
        if not linha or all(valor is None for valor in linha):
            continue
        historico = texto(celula(linha, "historico"))
        if normalizar(historico) in {"totais", "total"}:
            break
        data = para_data(celula(linha, "data"))
        if normalizar(historico) == "saldo anterior":
            extrato.saldo_anterior = para_decimal(celula(linha, "saldo"))
            continue
        if data is None:
            continue
        credito = para_decimal(celula(linha, "credito")) or 0
        debito = para_decimal(celula(linha, "debito")) or 0
        valor = credito - abs(debito)
        if not valor:
            continue
        extrato.movimentos.append(
            MovimentoLido(
                data=data,
                historico=historico[:120] or "Movimento",
                valor=valor,
                forma=texto(celula(linha, "forma"))[:80],
                contraparte=texto(celula(linha, "contraparte"))[:160],
                documento_contraparte=texto(celula(linha, "documento_contraparte"))[:30],
                remetente=texto(celula(linha, "remetente"))[:160],
                documento=texto(celula(linha, "documento"))[:60],
                observacao=texto(celula(linha, "observacao"))[:200],
            )
        )
    if not extrato.movimentos:
        raise ArquivoInvalido("A planilha não tem movimentos com crédito ou débito.")
    datas = [m.data for m in extrato.movimentos]
    extrato.periodo_inicio = extrato.periodo_inicio or min(datas)
    extrato.periodo_fim = extrato.periodo_fim or max(datas)
    gerar_identificadores(extrato.movimentos, "sicoob")
    return extrato
