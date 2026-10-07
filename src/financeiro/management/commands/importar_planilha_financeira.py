"""Importa a planilha "CONTROLE FINANCEIRO" (Casa ou Confeitaria) para os lançamentos.

Por padrão só simula e mostra os totais por aba; use --confirmar para gravar.
Reimportar a mesma planilha na mesma unidade não duplica: cada linha tem uma referência única.
"""

import re
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from financeiro.importadores.comum import ArquivoInvalido, normalizar
from financeiro.importadores.planilha_controle import ler_planilha_controle
from financeiro.models import Categoria, Contato, Lancamento, Unidade
from financeiro.services import obter_contato, salvar_lancamento

FORMAS = {
    "cartao credito": Lancamento.FormaPagamento.CARTAO_CREDITO,
    "cartao de credito": Lancamento.FormaPagamento.CARTAO_CREDITO,
    "cartao debito": Lancamento.FormaPagamento.CARTAO_DEBITO,
    "dinheiro e pix": Lancamento.FormaPagamento.DINHEIRO_PIX,
    "dinheiro": Lancamento.FormaPagamento.DINHEIRO,
    "pix": Lancamento.FormaPagamento.PIX,
    "boleto": Lancamento.FormaPagamento.BOLETO,
    "transferencia": Lancamento.FormaPagamento.TRANSFERENCIA,
}
FORMAS_PENDENTES = {"debito a receber", "a receber", "a pagar"}

# Textos da coluna "Fornedor" da planilha misturam contato e descrição:
# "Nome (detalhe)" e "Nome com encargos" (salário) são separados; o resto vira só o contato.
ENCARGOS = re.compile(r"(?P<nome>.+?)\s+com\s+encargos", re.IGNORECASE)
DETALHE = re.compile(r"(?P<nome>[^()]+?)\s*\((?P<detalhe>[^()]*)\)?")


def interpretar_fornecedor(texto):
    """Separa contato e descrição a partir do texto da coluna de fornecedor."""
    limpo = " ".join(texto.split())
    chave = normalizar(limpo)
    if chave.startswith("confeitaria"):
        detalhe = re.search(r"\((.*?)\)?\s*$", texto.strip())
        if detalhe and detalhe.group(1).strip():
            descricao = detalhe.group(1).strip()
            return None, descricao[:1].upper() + descricao[1:]
        return None, "Vendas da Confeitaria"
    encargos = ENCARGOS.fullmatch(limpo)
    if encargos:
        return encargos["nome"].strip(), "Salário com encargos"
    detalhe = DETALHE.fullmatch(limpo)
    if detalhe and detalhe["detalhe"].strip():
        descricao = detalhe["detalhe"].strip()
        return detalhe["nome"].strip(), descricao[:1].upper() + descricao[1:]
    return limpo, ""


class Command(BaseCommand):
    help = "Importa a planilha de controle financeiro para uma unidade (simula por padrão)."

    def add_arguments(self, parser):
        parser.add_argument("arquivo", help="Caminho da planilha .xlsx")
        parser.add_argument("--unidade", required=True, help='Nome da unidade, ex.: "Confeitaria"')
        parser.add_argument("--aba", action="append", help="Importar apenas esta aba (pode repetir)")
        parser.add_argument("--usuario", help="Usuário registrado como autor (padrão: primeiro administrador)")
        parser.add_argument("--confirmar", action="store_true", help="Grava os lançamentos (sem isto, só simula)")

    def handle(self, *args, **opcoes):
        caminho = Path(opcoes["arquivo"])
        if not caminho.is_file():
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        unidade = Unidade.objects.filter(nome__iexact=opcoes["unidade"]).first()
        if not unidade:
            nomes = ", ".join(Unidade.objects.values_list("nome", flat=True))
            raise CommandError(f"Unidade não encontrada. Unidades cadastradas: {nomes}")
        Usuario = get_user_model()
        if opcoes["usuario"]:
            autor = Usuario.objects.filter(username=opcoes["usuario"]).first()
        else:
            autor = Usuario.objects.filter(is_superuser=True, is_active=True).order_by("pk").first()
        if not autor:
            raise CommandError("Informe --usuario com uma conta existente (ou crie um administrador antes).")
        try:
            abas = ler_planilha_controle(caminho.read_bytes(), abas=opcoes["aba"])
        except ArquivoInvalido as erro:
            raise CommandError(str(erro)) from erro

        total_criados = 0
        with transaction.atomic():
            for aba in abas:
                criados, existentes = self._importar_aba(aba, unidade, autor)
                total_criados += criados
                self.stdout.write(
                    f"{aba.nome}: {len(aba.linhas)} linhas · receitas R$ {aba.total_receitas:.2f} · "
                    f"despesas R$ {aba.total_despesas:.2f} · {criados} novos · {existentes} já importados"
                )
            if not opcoes["confirmar"]:
                transaction.set_rollback(True)
        if opcoes["confirmar"]:
            self.stdout.write(self.style.SUCCESS(f"{total_criados} lançamento(s) gravado(s) em {unidade.nome}."))
        else:
            self.stdout.write(self.style.WARNING("Simulação: nada foi gravado. Use --confirmar para importar."))

    def _importar_aba(self, aba, unidade, autor):
        criados = existentes = 0
        for linha in aba.linhas:
            referencia = f"planilha:u{unidade.pk}:{slugify(aba.nome)[:30]}:L{linha.linha}"
            if Lancamento.objects.filter(referencia=referencia).exists():
                existentes += 1
                continue
            tipo = Lancamento.Tipo.RECEITA if linha.receita else Lancamento.Tipo.DESPESA
            valor = linha.receita or linha.despesa
            nome_categoria = linha.tipo or ("Receitas diversas" if tipo == Lancamento.Tipo.RECEITA else "Despesas diversas")
            nome_categoria = nome_categoria[:1].upper() + nome_categoria[1:]
            categoria = Categoria.objects.filter(nome__iexact=nome_categoria, tipo=tipo).first()
            if categoria is None:
                categoria = Categoria.objects.create(nome=nome_categoria, tipo=tipo)
            forma_texto = normalizar(linha.forma)
            pendente = forma_texto in FORMAS_PENDENTES
            observacoes = []
            data = linha.data
            if data is None:
                data = aba.ultimo_dia
                observacoes.append("Data não informada na planilha; considerado o último dia do mês.")
            if pendente:
                observacoes.append(f"Forma na planilha: {linha.forma}.")
            nome_contato, descricao = interpretar_fornecedor(linha.fornecedor) if linha.fornecedor else (None, "")
            tipo_contato = Contato.Tipo.FORNECEDOR if tipo == Lancamento.Tipo.DESPESA else Contato.Tipo.CLIENTE
            lancamento = Lancamento(
                tipo=tipo,
                unidade=unidade,
                categoria=categoria,
                data=data,
                descricao=descricao,
                valor=Decimal(valor),
                forma_pagamento=FORMAS.get(forma_texto, ""),
                contato=obter_contato(nome_contato, tipo_contato) if nome_contato else None,
                situacao=Lancamento.Situacao.PENDENTE if pendente else Lancamento.Situacao.PAGO,
                vencimento=data if pendente else None,
                data_pagamento=None if pendente else data,
                observacoes=" ".join(observacoes),
                origem=Lancamento.Origem.PLANILHA,
                referencia=referencia,
            )
            salvar_lancamento(lancamento, autor)
            criados += 1
        return criados, existentes
