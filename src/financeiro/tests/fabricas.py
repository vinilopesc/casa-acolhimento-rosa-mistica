"""Fábricas de dados do financeiro e geradores de arquivos (extrato Sicoob, OFX, planilha de controle).

Os arquivos são gerados em memória com openpyxl, no mesmo layout dos arquivos reais,
mas com dados fictícios.
"""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from financeiro.models import Categoria, Conta, Lancamento, MovimentoBancario, Unidade
from financeiro.services import salvar_lancamento

CABECALHO_SICOOB = [
    "Data",
    "Histórico",
    "Forma",
    "Pagador / Favorecido",
    "CPF/CNPJ",
    "Remetente (REM.)",
    "Documento",
    "Observação",
    "Crédito (R$)",
    "Débito (R$)",
    "Saldo (R$)",
]


def casa():
    return Unidade.objects.get(nome="Casa de Acolhimento")


def confeitaria():
    return Unidade.objects.get(nome="Confeitaria")


def categoria(nome, tipo=None):
    """Categoria criada pela migração inicial (ou criada aqui, se ainda não existir)."""
    filtro = {"nome": nome}
    if tipo:
        filtro["tipo"] = tipo
    existente = Categoria.objects.filter(**filtro).first()
    if existente:
        return existente
    return Categoria.objects.create(nome=nome, tipo=tipo or Categoria.Tipo.DESPESA)


def criar_conta(nome="Banco c/c 12.345-6", tipo=Conta.Tipo.BANCO, saldo_inicial="0", data_saldo_inicial=None, **extra):
    return Conta.objects.create(
        nome=nome,
        tipo=tipo,
        saldo_inicial=Decimal(saldo_inicial),
        data_saldo_inicial=data_saldo_inicial or date(2020, 1, 1),
        **extra,
    )


def criar_lancamento(
    usuario,
    *,
    tipo=Lancamento.Tipo.DESPESA,
    valor="100.00",
    data,
    categoria_lancamento=None,
    unidade=None,
    situacao=Lancamento.Situacao.PAGO,
    **extra,
):
    if categoria_lancamento is None:
        categoria_lancamento = categoria("Matéria-prima" if tipo == Lancamento.Tipo.DESPESA else "Vendas no varejo")
    lancamento = Lancamento(
        tipo=tipo,
        valor=Decimal(valor),
        data=data,
        categoria=categoria_lancamento,
        unidade=unidade or casa(),
        situacao=situacao,
        **extra,
    )
    if situacao == Lancamento.Situacao.PENDENTE and "vencimento" not in extra:
        lancamento.vencimento = data
    return salvar_lancamento(lancamento, usuario)


_contador_movimentos = {"n": 0}


def criar_movimento(conta, data, valor, *, historico="PIX RECEBIDO", contraparte="", **extra):
    _contador_movimentos["n"] += 1
    extra.setdefault("identificador", f"teste:{_contador_movimentos['n']}")
    return MovimentoBancario.objects.create(
        conta=conta, data=data, valor=Decimal(valor), historico=historico, contraparte=contraparte, **extra
    )


def _xlsx(livro):
    buffer = BytesIO()
    livro.save(buffer)
    return buffer.getvalue()


def planilha_sicoob(movimentos, *, saldo_anterior="1000.00", saldo_final_informado=None, inicio=date(2026, 9, 1),
                    fim=date(2026, 9, 30)):
    """Extrato no layout Sicoob.

    `movimentos`: dicionários com data, historico, credito/debito (positivos) e campos opcionais
    forma, contraparte, documento_contraparte, documento, observacao.
    """
    saldo = Decimal(saldo_anterior)
    livro = Workbook()
    aba = livro.active
    aba.title = "Extrato"
    aba.append(["SICOOB — Extrato de conta corrente"])
    aba.append(["Associação de Teste", "CNPJ 00.000.000/0001-00"])
    aba.append(["Conta", "12.345-6 · Cooperativa 0001-9"])
    aba.append(["Período", f"{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"])
    aba.append(["Emitido em", "01/10/2026 08:00"])
    aba.append([])
    aba.append(CABECALHO_SICOOB)
    aba.append([datetime.combine(inicio, datetime.min.time()), "SALDO ANTERIOR", None, None, None, None, None, None,
                None, None, float(saldo)])
    total_creditos = total_debitos = Decimal("0")
    for movimento in movimentos:
        credito = Decimal(str(movimento.get("credito") or 0))
        debito = Decimal(str(movimento.get("debito") or 0))
        total_creditos += credito
        total_debitos += debito
        saldo += credito - debito
        aba.append(
            [
                datetime.combine(movimento["data"], datetime.min.time()),
                movimento["historico"],
                movimento.get("forma"),
                movimento.get("contraparte"),
                movimento.get("documento_contraparte"),
                None,
                movimento.get("documento"),
                movimento.get("observacao"),
                float(credito) if credito else None,
                float(debito) if debito else None,
                float(saldo),
            ]
        )
    aba.append([None, "TOTAIS", None, None, None, None, None, None, float(total_creditos), float(total_debitos),
                float(saldo)])
    aba.append([])
    aba.append(["Documento gerado para conferência."])

    resumo = livro.create_sheet("Resumo")
    resumo.append([f"Resumo – {inicio:%m/%Y}"])
    resumo.append([])
    resumo.append(["Saldo anterior", float(saldo_anterior)])
    resumo.append(["(+) Total de créditos", float(total_creditos)])
    resumo.append(["(−) Total de débitos", float(total_debitos)])
    resumo.append(["(=) Saldo final calculado", float(saldo)])
    final = saldo if saldo_final_informado is None else Decimal(saldo_final_informado)
    resumo.append(["Saldo final informado pelo banco", float(final)])
    return _xlsx(livro)


OFX_EXEMPLO = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<SIGNONMSGSRSV1>
<SONRS>
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<DTSERVER>20260930120000[-3:BRT]
<LANGUAGE>POR
</SONRS>
</SIGNONMSGSRSV1>
<BANKMSGSRSV1>
<STMTTRNRS>
<TRNUID>1
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS>
<CURDEF>BRL
<BANKACCTFROM><BANKID>756<ACCTID>123456<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST>
<DTSTART>20260901000000[-3:BRT]
<DTEND>20260930000000[-3:BRT]
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>20260910120000[-3:BRT]
<TRNAMT>250.00
<FITID>202609100001
<NAME>Joana Doadora
<MEMO>PIX RECEBIDO
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20260905
<TRNAMT>-89.90
<FITID>202609050001
<CHECKNUM>4471
<MEMO>COMPRA CARTAO MERCADO
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20260930
<TRNAMT>-12.50
<FITID>202609300001
<MEMO>TARIFA PACOTE SERVICOS
</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL>
<BALAMT>1147.60
<DTASOF>20260930
</LEDGERBAL>
</STMTRS>
</STMTTRNRS>
</BANKMSGSRSV1>
</OFX>
"""


def ofx_exemplo():
    return OFX_EXEMPLO.replace("\n", "\r\n").encode("cp1252")


TITULO_CONTROLE = "CONTROLE FINANCEIRO CONFEITARIA ROSA MISTICA — SETEMBRO / 2026"
CABECALHO_CONTROLE = ["Data", "Receita", "Despesa", "Forma pagamento", "Fornedor", "Tipo de pagamento"]


def planilha_controle(linhas, *, titulo=TITULO_CONTROLE, nome_aba="Lançam set2026"):
    """Planilha "CONTROLE FINANCEIRO" com título, cabeçalho, lançamentos e linha Total."""
    livro = Workbook()
    aba = livro.active
    aba.title = nome_aba
    aba.append([titulo])
    aba.append([])
    aba.append(CABECALHO_CONTROLE)
    total_receitas = total_despesas = 0
    for linha in linhas:
        data, receita, despesa, forma, fornecedor, tipo = linha
        total_receitas += receita or 0
        total_despesas += despesa or 0
        aba.append([datetime.combine(data, datetime.min.time()) if data else None, receita, despesa, forma, fornecedor,
                    tipo])
    aba.append(["Total", total_receitas, total_despesas])
    # Aba auxiliar sem cabeçalho de lançamentos (como a "Planilha2" com a lista de tipos): é ignorada.
    tipos = livro.create_sheet("Planilha2")
    for nome in ("Vendas na igreja", "Matéria-prima", "Energia elétrica"):
        tipos.append([nome])
    return _xlsx(livro)
