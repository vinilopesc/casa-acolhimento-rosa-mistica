"""Importa um extrato bancário (.xlsx no layout Sicoob ou .ofx) pela linha de comando."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from financeiro.importacao import importar_extrato
from financeiro.importadores.comum import ArquivoInvalido
from financeiro.models import Conta


class Command(BaseCommand):
    help = "Importa um extrato bancário para a conciliação."

    def add_arguments(self, parser):
        parser.add_argument("arquivo")
        parser.add_argument("--conta", required=True, help="Nome da conta bancária")
        parser.add_argument("--usuario", help="Usuário registrado como autor (padrão: primeiro administrador)")
        parser.add_argument("--criar-conta", action="store_true", help="Cria a conta se ela não existir")
        parser.add_argument("--banco", default="", help="Banco/cooperativa (ao criar a conta)")
        parser.add_argument("--agencia", default="", help="Agência/cooperativa (ao criar a conta)")
        parser.add_argument("--numero", default="", help="Número da conta (ao criar a conta)")
        parser.add_argument("--saldo-inicial", help="Saldo inicial (ao criar a conta), ex.: 1500.00")
        parser.add_argument("--data-saldo", help="Data do saldo inicial (AAAA-MM-DD)")

    def handle(self, *args, **opcoes):
        caminho = Path(opcoes["arquivo"])
        if not caminho.is_file():
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        conta = Conta.objects.filter(nome__iexact=opcoes["conta"]).first()
        if conta is None:
            if not opcoes["criar_conta"]:
                raise CommandError("Conta não encontrada. Use --criar-conta para criá-la.")
            conta = Conta.objects.create(
                nome=opcoes["conta"],
                tipo=Conta.Tipo.BANCO,
                banco=opcoes["banco"],
                agencia=opcoes["agencia"],
                numero=opcoes["numero"],
                saldo_inicial=Decimal(opcoes["saldo_inicial"] or "0"),
                data_saldo_inicial=date.fromisoformat(opcoes["data_saldo"]) if opcoes["data_saldo"] else date.today(),
            )
            self.stdout.write(f"Conta criada: {conta.nome}")
        Usuario = get_user_model()
        if opcoes["usuario"]:
            autor = Usuario.objects.filter(username=opcoes["usuario"]).first()
        else:
            autor = Usuario.objects.filter(is_superuser=True, is_active=True).order_by("pk").first()
        if not autor:
            raise CommandError("Informe --usuario com uma conta existente.")
        try:
            importacao = importar_extrato(caminho.read_bytes(), caminho.name, conta, autor)
        except ArquivoInvalido as erro:
            raise CommandError(str(erro)) from erro
        self.stdout.write(
            f"{importacao.movimentos_lidos} movimentos lidos, {importacao.movimentos_novos} novos. "
            f"Créditos R$ {importacao.total_creditos} · débitos R$ {importacao.total_debitos}."
        )
        if importacao.diferenca_saldo is not None:
            if importacao.diferenca_saldo == 0:
                self.stdout.write(self.style.SUCCESS(
                    f"Saldo final confere com o banco: R$ {importacao.saldo_final_informado}."
                ))
            else:
                self.stdout.write(self.style.WARNING(f"Diferença no saldo final: R$ {importacao.diferenca_saldo}."))
