"""Leitura da planilha "CONTROLE FINANCEIRO" usada pela Casa e pela Confeitaria.

Cada aba "Lançam <mês><ano>" tem o título com o mês ("... SETEMBRO / 2026") e as colunas
Data, Receita, Despesa, Forma pagamento, Fornedor (sic) e Tipo de pagamento.
"""

import calendar
import re
import warnings
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from .comum import ArquivoInvalido, normalizar, para_data, para_decimal, texto, verificar_xlsx

MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}


@dataclass
class LinhaControle:
    aba: str
    linha: int
    data: date | None
    receita: Decimal | None
    despesa: Decimal | None
    forma: str
    fornecedor: str
    tipo: str


@dataclass
class AbaControle:
    nome: str
    mes: date | None
    linhas: list

    @property
    def total_receitas(self):
        return sum((l.receita or Decimal("0") for l in self.linhas), Decimal("0"))

    @property
    def total_despesas(self):
        return sum((l.despesa or Decimal("0") for l in self.linhas), Decimal("0"))

    @property
    def ultimo_dia(self):
        if not self.mes:
            return None
        return self.mes.replace(day=calendar.monthrange(self.mes.year, self.mes.month)[1])


def _mes_do_titulo(titulo):
    achado = re.search(r"([a-z]+)\s*/\s*(\d{4})", normalizar(titulo))
    if achado and achado.group(1) in MESES:
        return date(int(achado.group(2)), MESES[achado.group(1)], 1)
    return None


def ler_planilha_controle(conteudo, abas=None):
    verificar_xlsx(conteudo)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            livro = load_workbook(BytesIO(conteudo), data_only=True, read_only=True)
        except Exception as erro:
            raise ArquivoInvalido("Não foi possível abrir a planilha de controle.") from erro
    resultado = []
    for planilha in livro.worksheets:
        if abas and planilha.title not in abas:
            continue
        linhas = list(planilha.iter_rows(max_row=2000, max_col=8, values_only=True))
        cabecalho = None
        mes = None
        for indice, linha in enumerate(linhas):
            primeira = normalizar(linha[0]) if linha else ""
            if "controle financeiro" in primeira:
                mes = _mes_do_titulo(linha[0])
            nomes = [normalizar(c) for c in linha]
            if "data" in nomes and "receita" in nomes and "despesa" in nomes:
                cabecalho = (indice, {nome: posicao for posicao, nome in enumerate(nomes) if nome})
                break
        if not cabecalho:
            continue
        inicio, colunas = cabecalho

        def valor(linha, *nomes):
            for nome in nomes:
                if nome in colunas and colunas[nome] < len(linha):
                    return linha[colunas[nome]]
            return None

        itens = []
        for deslocamento, linha in enumerate(linhas[inicio + 1:], start=inicio + 2):
            if not linha or all(c is None for c in linha):
                continue
            if normalizar(linha[0]) == "total":
                break
            receita = para_decimal(valor(linha, "receita"))
            despesa = para_decimal(valor(linha, "despesa"))
            if not receita and not despesa:
                continue
            itens.append(
                LinhaControle(
                    aba=planilha.title,
                    linha=deslocamento,
                    data=para_data(valor(linha, "data")),
                    receita=receita,
                    despesa=despesa,
                    forma=texto(valor(linha, "forma pagamento", "forma de pagamento")),
                    fornecedor=texto(valor(linha, "fornedor", "fornecedor")),
                    tipo=texto(valor(linha, "tipo de pagamento", "tipo", "categoria")),
                )
            )
        if itens:
            resultado.append(AbaControle(nome=planilha.title, mes=mes, linhas=itens))
    livro.close()
    if not resultado:
        raise ArquivoInvalido("Nenhuma aba de lançamentos foi encontrada na planilha.")
    return resultado
