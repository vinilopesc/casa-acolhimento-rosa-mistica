"""Importação de extratos bancários para a conciliação."""

from collections import Counter
from decimal import Decimal

from django.db import transaction

from .importadores.comum import ArquivoInvalido
from .importadores.extrato_sicoob import ler_extrato_planilha
from .importadores.ofx import ler_extrato_ofx
from .models import ImportacaoExtrato, MovimentoBancario

TAMANHO_MAXIMO = 5 * 1024 * 1024


def ler_extrato(conteudo, nome_arquivo):
    nome = (nome_arquivo or "").lower()
    if len(conteudo) > TAMANHO_MAXIMO:
        raise ArquivoInvalido("O arquivo passa de 5 MB. Exporte apenas o período desejado.")
    if nome.endswith(".ofx") or conteudo[:200].lstrip().upper().startswith((b"OFXHEADER", b"<?XML", b"<OFX")):
        return ler_extrato_ofx(conteudo)
    if nome.endswith(".xlsx") or conteudo[:2] == b"PK":
        return ler_extrato_planilha(conteudo)
    raise ArquivoInvalido("Formato não reconhecido. Envie a planilha .xlsx do extrato ou um arquivo .ofx.")


def _garantir_identificadores_unicos(movimentos):
    """Alguns bancos repetem o FITID no mesmo arquivo; a ordem de ocorrência desempata
    (o mesmo arquivo reimportado gera os mesmos identificadores)."""
    ocorrencias = Counter()
    for movimento in movimentos:
        ocorrencias[movimento.identificador] += 1
        if ocorrencias[movimento.identificador] > 1:
            sufixo = f"#{ocorrencias[movimento.identificador]}"
            movimento.identificador = movimento.identificador[: 80 - len(sufixo)] + sufixo


@transaction.atomic
def importar_extrato(conteudo, nome_arquivo, conta, actor):
    extrato = ler_extrato(conteudo, nome_arquivo)
    _garantir_identificadores_unicos(extrato.movimentos)
    existentes = set(
        MovimentoBancario.objects.filter(
            conta=conta, identificador__in=[m.identificador for m in extrato.movimentos]
        ).values_list("identificador", flat=True)
    )
    total_creditos = sum((m.valor for m in extrato.movimentos if m.valor > 0), Decimal("0"))
    total_debitos = sum((-m.valor for m in extrato.movimentos if m.valor < 0), Decimal("0"))
    importacao = ImportacaoExtrato.objects.create(
        conta=conta,
        formato=extrato.formato,
        arquivo_nome=(nome_arquivo or "extrato")[:200],
        periodo_inicio=extrato.periodo_inicio,
        periodo_fim=extrato.periodo_fim,
        saldo_anterior=extrato.saldo_anterior,
        saldo_final_informado=extrato.saldo_final_informado,
        total_creditos=total_creditos,
        total_debitos=total_debitos,
        movimentos_lidos=len(extrato.movimentos),
        importado_por=actor,
    )
    saldo = extrato.saldo_anterior
    ultima_ordem = (
        MovimentoBancario.objects.filter(conta=conta).order_by("-ordem").values_list("ordem", flat=True).first() or 0
    )
    novos = []
    for posicao, lido in enumerate(extrato.movimentos, start=1):
        if saldo is not None:
            saldo += lido.valor
        if lido.identificador in existentes:
            continue
        novos.append(
            MovimentoBancario(
                conta=conta,
                importacao=importacao,
                data=lido.data,
                ordem=ultima_ordem + posicao,
                historico=lido.historico,
                forma=lido.forma,
                contraparte=lido.contraparte,
                documento_contraparte=lido.documento_contraparte,
                remetente=lido.remetente,
                documento=lido.documento,
                observacao=lido.observacao,
                valor=lido.valor,
                saldo=saldo,
                identificador=lido.identificador,
            )
        )
    MovimentoBancario.objects.bulk_create(novos)
    importacao.movimentos_novos = len(novos)
    importacao.save(update_fields=["movimentos_novos"])
    return importacao
