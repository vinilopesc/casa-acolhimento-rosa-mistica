"""Consultas de leitura do financeiro."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Categoria, Conta, Lancamento, MovimentoBancario, Unidade

ZERO = Decimal("0")
MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def hoje():
    return timezone.localdate()


def ultimo_dia(data):
    return data.replace(day=calendar.monthrange(data.year, data.month)[1])


def somar_meses(data, meses):
    indice = data.year * 12 + (data.month - 1) + meses
    return date(indice // 12, indice % 12 + 1, 1)


def mes_padrao():
    """Mês atual; se ainda não houver lançamentos nele, o último mês que tem lançamentos."""
    atual = hoje().replace(day=1)
    if Lancamento.objects.filter(data__range=(atual, ultimo_dia(atual))).exists():
        return atual
    ultimo = Lancamento.objects.filter(data__lt=atual).order_by("-data").values_list("data", flat=True).first()
    return ultimo.replace(day=1) if ultimo else atual


def _soma(queryset):
    return queryset.aggregate(total=Sum("valor"))["total"] or ZERO


def totais(lancamentos):
    receitas = _soma(lancamentos.filter(tipo=Lancamento.Tipo.RECEITA))
    despesas = _soma(lancamentos.filter(tipo=Lancamento.Tipo.DESPESA))
    return {"receitas": receitas, "despesas": despesas, "resultado": receitas - despesas}


def resumo_mes(mes=None):
    """Resumo usado no painel inicial: resultado do mês por unidade e pendências."""
    mes = (mes or hoje()).replace(day=1)
    do_mes = Lancamento.objects.filter(data__range=(mes, ultimo_dia(mes)))
    por_unidade = []
    for unidade in Unidade.objects.filter(ativa=True):
        por_unidade.append({"unidade": unidade, **totais(do_mes.filter(unidade=unidade))})
    return {
        "mes": mes,
        **totais(do_mes),
        "por_unidade": por_unidade,
        "movimentos_pendentes": MovimentoBancario.objects.filter(situacao=MovimentoBancario.Situacao.PENDENTE).count(),
        "a_pagar_vencidos": Lancamento.objects.filter(
            tipo=Lancamento.Tipo.DESPESA, situacao=Lancamento.Situacao.PENDENTE, vencimento__lt=hoje()
        ).count(),
    }


def resumo_por_categoria(lancamentos):
    """Equivalente à tabela dinâmica da planilha: soma de receita e de despesa por tipo."""
    linhas = (
        lancamentos.values("categoria__nome", "tipo")
        .annotate(total=Sum("valor"), quantidade=Count("id"))
        .order_by("tipo", "-total")
    )
    receitas = [l for l in linhas if l["tipo"] == Lancamento.Tipo.RECEITA]
    despesas = [l for l in linhas if l["tipo"] == Lancamento.Tipo.DESPESA]
    total_receitas = sum((l["total"] for l in receitas), ZERO)
    total_despesas = sum((l["total"] for l in despesas), ZERO)
    maior = max([l["total"] for l in linhas] + [Decimal("1")])
    for grupo, total in ((receitas, total_receitas), (despesas, total_despesas)):
        for linha in grupo:
            linha["percentual"] = round(linha["total"] / total * 100, 1) if total else 0
            linha["largura"] = round(linha["total"] / maior * 100, 1)
    return {
        "receitas": receitas,
        "despesas": despesas,
        "total_receitas": total_receitas,
        "total_despesas": total_despesas,
        "resultado": total_receitas - total_despesas,
    }


def serie_mensal(meses=12, unidade=None, fim=None):
    fim = (fim or hoje()).replace(day=1)
    inicio = somar_meses(fim, -(meses - 1))
    lancamentos = Lancamento.objects.filter(data__range=(inicio, ultimo_dia(fim)))
    if unidade:
        lancamentos = lancamentos.filter(unidade=unidade)
    agregados = {}
    for linha in lancamentos.values("data__year", "data__month", "tipo").annotate(total=Sum("valor")):
        agregados[(linha["data__year"], linha["data__month"], linha["tipo"])] = linha["total"]
    pontos = []
    for i in range(meses):
        mes = somar_meses(inicio, i)
        receitas = agregados.get((mes.year, mes.month, Lancamento.Tipo.RECEITA), ZERO)
        despesas = agregados.get((mes.year, mes.month, Lancamento.Tipo.DESPESA), ZERO)
        pontos.append(
            {
                "mes": mes,
                "rotulo": MESES_CURTOS[mes.month - 1],
                "rotulo_ano": f"{MESES_CURTOS[mes.month - 1]}/{mes:%y}",
                "receitas": receitas,
                "despesas": despesas,
                "resultado": receitas - despesas,
            }
        )
    maximo = max([max(p["receitas"], p["despesas"]) for p in pontos] + [Decimal("1")])
    for p in pontos:
        p["altura_receitas"] = round(p["receitas"] / maximo * 100, 1)
        p["altura_despesas"] = round(p["despesas"] / maximo * 100, 1)
    return pontos


def pendentes(tipo, limite=None):
    consulta = (
        Lancamento.objects.select_related("categoria", "contato", "unidade")
        .filter(tipo=tipo, situacao=Lancamento.Situacao.PENDENTE)
        .order_by("vencimento", "data", "id")
    )
    return consulta[:limite] if limite else consulta


def saldos_contas():
    contas = []
    for conta in Conta.objects.filter(ativa=True):
        saldo_extrato, data_extrato = conta.saldo_extrato()
        contas.append(
            {
                "conta": conta,
                "saldo": conta.saldo_calculado(),
                "saldo_extrato": saldo_extrato,
                "data_extrato": data_extrato,
                "pendentes": conta.movimentos.filter(situacao=MovimentoBancario.Situacao.PENDENTE).count(),
            }
        )
    return contas


def proximos_vencimentos(dias=15):
    limite = hoje() + timedelta(days=dias)
    return (
        Lancamento.objects.select_related("categoria", "contato", "unidade")
        .filter(situacao=Lancamento.Situacao.PENDENTE)
        .filter(Q(vencimento__lte=limite) | Q(vencimento__isnull=True, data__lte=limite))
        .order_by("vencimento", "data")[:8]
    )


def categorias_por_tipo():
    return {
        "receita": Categoria.objects.filter(tipo=Categoria.Tipo.RECEITA, ativa=True),
        "despesa": Categoria.objects.filter(tipo=Categoria.Tipo.DESPESA, ativa=True),
    }
