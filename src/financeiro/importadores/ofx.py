"""Leitura de extratos OFX (1.x SGML ou 2.x XML), formato exportado pelo internet banking."""

import re
from datetime import date

from .comum import ArquivoInvalido, ExtratoLido, MovimentoLido, gerar_identificadores, para_decimal, texto


def _decodificar(conteudo):
    cabecalho = conteudo[:400].decode("ascii", "ignore").upper()
    codificacoes = ["utf-8", "cp1252", "latin-1"]
    if "CHARSET:1252" in cabecalho or "ENCODING:USASCII" in cabecalho:
        codificacoes = ["cp1252", "utf-8", "latin-1"]
    for codificacao in codificacoes:
        try:
            return conteudo.decode(codificacao)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1", "ignore")


def _tag(bloco, nome):
    achado = re.search(rf"<{nome}>([^<\r\n]*)", bloco, re.IGNORECASE)
    return texto(achado.group(1)) if achado else ""


def _data_ofx(valor):
    digitos = re.sub(r"\D", "", valor or "")[:8]
    if len(digitos) != 8:
        return None
    try:
        return date(int(digitos[:4]), int(digitos[4:6]), int(digitos[6:8]))
    except ValueError:
        return None


def ler_extrato_ofx(conteudo):
    corpo = _decodificar(conteudo)
    if "<OFX>" not in corpo.upper():
        raise ArquivoInvalido("O arquivo não parece ser um OFX válido.")
    extrato = ExtratoLido(formato="ofx")
    blocos = re.split(r"<STMTTRN>", corpo, flags=re.IGNORECASE)[1:]
    for bloco in blocos:
        bloco = re.split(r"</STMTTRN>|</BANKTRANLIST>", bloco, flags=re.IGNORECASE)[0]
        data = _data_ofx(_tag(bloco, "DTPOSTED"))
        valor = para_decimal(_tag(bloco, "TRNAMT"))
        if data is None or not valor:
            continue
        fitid = _tag(bloco, "FITID")
        memo = _tag(bloco, "MEMO")
        nome = _tag(bloco, "NAME")
        extrato.movimentos.append(
            MovimentoLido(
                data=data,
                historico=(memo or nome or _tag(bloco, "TRNTYPE") or "Movimento")[:120],
                valor=valor,
                forma=_tag(bloco, "TRNTYPE")[:80],
                contraparte=(nome if nome and nome != memo else "")[:160],
                documento=(_tag(bloco, "CHECKNUM") or _tag(bloco, "REFNUM"))[:60],
                identificador=f"ofx:{fitid}"[:80] if fitid else "",
            )
        )
    if not extrato.movimentos:
        raise ArquivoInvalido("O arquivo OFX não tem movimentos.")
    # Busca linear com janela limitada (uma regex com .*? e DOTALL tinha custo quadrático
    # e permitia travar o processo com um arquivo montado para isso).
    posicao = corpo.upper().rfind("<LEDGERBAL>")
    if posicao >= 0:
        saldo = re.search(r"<BALAMT>([^<\r\n]+)", corpo[posicao:posicao + 2000], re.IGNORECASE)
        if saldo:
            extrato.saldo_final_informado = para_decimal(saldo.group(1))
    extrato.periodo_inicio = _data_ofx(_tag(corpo, "DTSTART")) or min(m.data for m in extrato.movimentos)
    extrato.periodo_fim = _data_ofx(_tag(corpo, "DTEND")) or max(m.data for m in extrato.movimentos)
    extrato.movimentos.sort(key=lambda m: m.data)
    gerar_identificadores(extrato.movimentos, "ofx")
    return extrato
