"""Geração de planilhas .xlsx para exportações."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

COR_CABECALHO = "2D2236"
FORMATO_MOEDA = '"R$" #,##0.00;[Red]-"R$" #,##0.00'
FORMATO_DATA = "DD/MM/YYYY"


@dataclass
class Aba:
    titulo: str
    cabecalhos: list
    linhas: list
    larguras: list = field(default_factory=list)
    colunas_moeda: set = field(default_factory=set)
    descricao: str = ""
    totais: list | None = None


def _sanitizar(valor):
    # Evita injeção de fórmula ao abrir a planilha (CSV/Excel injection).
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def gerar_xlsx(abas):
    livro = Workbook()
    livro.remove(livro.active)
    borda = Border(bottom=Side(style="thin", color="E7E2EB"))
    for aba in abas:
        planilha = livro.create_sheet(title=aba.titulo[:31])
        linha_inicial = 1
        if aba.descricao:
            planilha.cell(row=1, column=1, value=aba.descricao).font = Font(bold=True, size=12, color=COR_CABECALHO)
            planilha.cell(
                row=2, column=1, value=f"Gerado em {timezone.localtime():%d/%m/%Y %H:%M}"
            ).font = Font(italic=True, size=9, color="8B8394")
            linha_inicial = 4
        for coluna, titulo in enumerate(aba.cabecalhos, start=1):
            celula = planilha.cell(row=linha_inicial, column=coluna, value=titulo)
            celula.font = Font(bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor=COR_CABECALHO)
            celula.alignment = Alignment(vertical="center", wrap_text=True)
        for indice, linha in enumerate(aba.linhas, start=linha_inicial + 1):
            for coluna, valor in enumerate(linha, start=1):
                if isinstance(valor, datetime):
                    valor = timezone.localtime(valor).replace(tzinfo=None) if timezone.is_aware(valor) else valor
                celula = planilha.cell(row=indice, column=coluna, value=_sanitizar(valor))
                celula.border = borda
                celula.alignment = Alignment(vertical="top", wrap_text=isinstance(valor, str) and len(valor) > 60)
                if isinstance(valor, (date, datetime)):
                    celula.number_format = FORMATO_DATA if not isinstance(valor, datetime) else "DD/MM/YYYY HH:MM"
                elif isinstance(valor, (Decimal, float, int)) and coluna - 1 in aba.colunas_moeda:
                    celula.number_format = FORMATO_MOEDA
        if aba.totais:
            linha_total = linha_inicial + len(aba.linhas) + 1
            for coluna, valor in enumerate(aba.totais, start=1):
                celula = planilha.cell(row=linha_total, column=coluna, value=valor)
                celula.font = Font(bold=True)
                if coluna - 1 in aba.colunas_moeda and valor not in (None, ""):
                    celula.number_format = FORMATO_MOEDA
        for coluna, largura in enumerate(aba.larguras or [18] * len(aba.cabecalhos), start=1):
            planilha.column_dimensions[get_column_letter(coluna)].width = largura
        planilha.freeze_panes = planilha.cell(row=linha_inicial + 1, column=1)
    buffer = BytesIO()
    livro.save(buffer)
    return buffer.getvalue()


def resposta_xlsx(nome_arquivo, abas):
    conteudo = gerar_xlsx(abas)
    resposta = HttpResponse(
        conteudo, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    resposta["Content-Disposition"] = f'attachment; filename="{nome_arquivo}"'
    return resposta
