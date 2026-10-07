from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.acesso import registrar_evento
from core.campos import data_iso
from core.models import EventoAcesso
from core.planilhas import Aba, resposta_xlsx

from .forms import (
    CategoriaForm,
    ColaboradorForm,
    ContaForm,
    ContatoForm,
    IgnorarMovimentosForm,
    ImportarExtratoForm,
    LancamentoDeMovimentosForm,
    LancamentoForm,
    ParametrosFolhaForm,
)
from .importacao import importar_extrato
from .importadores.comum import ArquivoInvalido
from .models import (
    AlteracaoFinanceira,
    Categoria,
    Colaborador,
    Conta,
    Contato,
    ImportacaoExtrato,
    Lancamento,
    MovimentoBancario,
    ParametrosFolha,
    Unidade,
)
from .selectors import (
    hoje,
    mes_padrao,
    pendentes,
    proximos_vencimentos,
    resumo_mes,
    resumo_por_categoria,
    saldos_contas,
    serie_mensal,
    somar_meses,
    totais,
    ultimo_dia,
)
from .services import (
    auto_conciliar,
    conciliar,
    criar_lancamento_de_movimentos,
    duplicar_lancamento,
    excluir_lancamento,
    gerar_folha,
    ignorar_movimentos,
    marcar_como_pago,
    obter_contato,
    reabrir_movimento,
    salvar_lancamento,
    sugestoes_em_lote,
)


def _voltar(request, padrao):
    """Destino de retorno informado pelo formulário, aceito apenas se for deste site."""
    destino = request.POST.get("voltar") or request.GET.get("voltar") or ""
    if destino and url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destino
    return padrao


def _erro(erro):
    return "; ".join(getattr(erro, "messages", None) or [str(erro)])


def _periodo(request, padrao_inicio=None, padrao_fim=None):
    mes = mes_padrao()
    padrao_inicio = padrao_inicio or mes
    padrao_fim = padrao_fim or ultimo_dia(mes)
    try:
        inicio = data_iso(request.GET["inicio"]) if request.GET.get("inicio") else padrao_inicio
        fim = data_iso(request.GET["fim"]) if request.GET.get("fim") else padrao_fim
    except ValueError:
        messages.error(request, "Informe datas válidas para o período.")
        return padrao_inicio, padrao_fim
    return (fim, inicio) if inicio > fim else (inicio, fim)


def _id_param(request, nome):
    valor = request.GET.get(nome, "")
    return int(valor) if valor.isdigit() else None


def _contatos_sugeridos():
    return Contato.objects.filter(ativo=True).values_list("nome", flat=True).order_by("nome")


# --- Painel -------------------------------------------------------------------------------


def _mes_do_painel(request):
    """Mês pedido (?mes=AAAA-MM) ou, sem pedido, o mês atual — ou o último com lançamentos."""
    atual = hoje().replace(day=1)
    try:
        return data_iso(request.GET.get("mes", "") + "-01"), atual
    except ValueError:
        pass
    if not Lancamento.objects.filter(data__range=(atual, ultimo_dia(atual))).exists():
        ultimo = Lancamento.objects.filter(data__lt=atual).order_by("-data").values_list("data", flat=True).first()
        if ultimo:
            return ultimo.replace(day=1), atual
    return atual, atual


def painel(request):
    mes, atual = _mes_do_painel(request)
    do_mes = Lancamento.objects.filter(data__range=(mes, ultimo_dia(mes)))
    categorias = resumo_por_categoria(do_mes)
    a_receber = pendentes(Lancamento.Tipo.RECEITA)
    a_pagar = pendentes(Lancamento.Tipo.DESPESA)
    return render(
        request,
        "financeiro/painel.html",
        {
            "resumo": resumo_mes(mes),
            "fim_mes": ultimo_dia(mes),
            "mes_anterior": somar_meses(mes, -1),
            "mes_seguinte": somar_meses(mes, 1) if mes < atual else None,
            "mes_atual": mes == atual,
            "serie": serie_mensal(12, fim=mes),
            "contas": saldos_contas(),
            "despesas_categoria": categorias["despesas"][:6],
            "receitas_categoria": categorias["receitas"][:6],
            "a_receber_total": a_receber.aggregate(t=Sum("valor"))["t"] or Decimal("0"),
            "a_receber_quantidade": a_receber.count(),
            "a_pagar_total": a_pagar.aggregate(t=Sum("valor"))["t"] or Decimal("0"),
            "a_pagar_quantidade": a_pagar.count(),
            "vencimentos": proximos_vencimentos(),
            "recentes": Lancamento.objects.select_related("categoria", "contato", "unidade").order_by("-criado_em", "-id")[:6],
            "ultima_importacao": ImportacaoExtrato.objects.select_related("conta").first(),
        },
    )


# --- Lançamentos ----------------------------------------------------------------------------


def _lancamentos_filtrados(request):
    inicio, fim = _periodo(request)
    filtros = {
        "inicio": inicio,
        "fim": fim,
        "tipo": request.GET.get("tipo", ""),
        "situacao": request.GET.get("situacao", ""),
        "unidade": _id_param(request, "unidade"),
        "categoria": _id_param(request, "categoria"),
        "conta": _id_param(request, "conta"),
        "contato": _id_param(request, "contato"),
        "q": request.GET.get("q", "").strip(),
    }
    lancamentos = Lancamento.objects.select_related("categoria", "contato", "unidade", "conta").filter(
        data__range=(inicio, fim)
    )
    if filtros["tipo"] in Lancamento.Tipo.values:
        lancamentos = lancamentos.filter(tipo=filtros["tipo"])
    if filtros["situacao"] == "atrasado":
        lancamentos = lancamentos.filter(situacao=Lancamento.Situacao.PENDENTE, vencimento__lt=hoje())
    elif filtros["situacao"] in Lancamento.Situacao.values:
        lancamentos = lancamentos.filter(situacao=filtros["situacao"])
    for campo in ("unidade", "categoria", "conta", "contato"):
        if filtros[campo]:
            lancamentos = lancamentos.filter(**{f"{campo}_id": filtros[campo]})
    if filtros["q"]:
        lancamentos = lancamentos.filter(
            Q(descricao__icontains=filtros["q"])
            | Q(contato__nome__icontains=filtros["q"])
            | Q(categoria__nome__icontains=filtros["q"])
            | Q(observacoes__icontains=filtros["q"])
        )
    return lancamentos, filtros


def lancamento_lista(request):
    lancamentos, filtros = _lancamentos_filtrados(request)
    pagina = Paginator(
        lancamentos.annotate(n_movimentos=Count("movimentos")).order_by("-data", "-id"), 40
    ).get_page(request.GET.get("pagina"))
    return render(
        request,
        "financeiro/lancamento_lista.html",
        {
            "pagina": pagina,
            "filtros": filtros,
            "totais": totais(lancamentos),
            "quantidade": lancamentos.count(),
            "unidades": Unidade.objects.filter(ativa=True),
            "categorias": Categoria.objects.order_by("tipo", "nome"),
            "contas": Conta.objects.all(),
            "contato_filtro": Contato.objects.filter(pk=filtros["contato"]).first() if filtros["contato"] else None,
        },
    )


def lancamento_exportar(request):
    lancamentos, filtros = _lancamentos_filtrados(request)
    lancamentos = lancamentos.order_by("data", "id")
    registrar_evento(
        request, EventoAcesso.Tipo.EXPORTACAO, detalhe=f"Lançamentos {filtros['inicio']:%d/%m/%Y}–{filtros['fim']:%d/%m/%Y}"
    )
    linhas = [
        [
            l.data,
            l.valor if l.tipo == Lancamento.Tipo.RECEITA else None,
            l.valor if l.tipo == Lancamento.Tipo.DESPESA else None,
            l.get_forma_pagamento_display() or "",
            l.contato.nome if l.contato_id else "",
            l.categoria.nome,
            l.unidade.nome,
            l.descricao,
            l.get_situacao_display(),
            l.vencimento,
            l.data_pagamento,
            l.conta.nome if l.conta_id else "",
        ]
        for l in lancamentos
    ]
    soma = totais(lancamentos)
    resumo = resumo_por_categoria(lancamentos)
    tabela = [[l["categoria__nome"], l["total"], None] for l in resumo["receitas"]] + [
        [l["categoria__nome"], None, l["total"]] for l in resumo["despesas"]
    ]
    abas = [
        Aba(
            "Lançamentos",
            ["Data", "Receita", "Despesa", "Forma pagamento", "Fornecedor", "Tipo de pagamento", "Unidade",
             "Descrição", "Situação", "Vencimento", "Pago/recebido em", "Conta"],
            linhas,
            larguras=[12, 14, 14, 18, 30, 22, 20, 36, 14, 12, 14, 24],
            colunas_moeda={1, 2},
            descricao=f"Controle financeiro — {filtros['inicio']:%d/%m/%Y} a {filtros['fim']:%d/%m/%Y}",
            totais=["Total", soma["receitas"], soma["despesas"]],
        ),
        Aba(
            "Resumo por tipo",
            ["Descrição", "Soma de Receita", "Soma de Despesa"],
            tabela,
            larguras=[30, 18, 18],
            colunas_moeda={1, 2},
            totais=["Total geral", resumo["total_receitas"], resumo["total_despesas"]],
        ),
    ]
    return resposta_xlsx(f"lancamentos-{filtros['inicio']:%Y-%m-%d}-a-{filtros['fim']:%Y-%m-%d}.xlsx", abas)


def _historico_lancamento(lancamento):
    return AlteracaoFinanceira.objects.filter(lancamento_id_registrado=lancamento.pk).select_related("usuario")[:12]


def lancamento_novo(request):
    tipo = request.GET.get("tipo") if request.GET.get("tipo") in Lancamento.Tipo.values else Lancamento.Tipo.DESPESA
    inicial = {"tipo": tipo}
    duplicar_id = _id_param(request, "duplicar")
    if duplicar_id and request.method == "GET":
        original = get_object_or_404(Lancamento, pk=duplicar_id)
        copia = duplicar_lancamento(original, request.user)
        tipo = copia.tipo
        inicial.update(
            {
                "tipo": copia.tipo, "data": copia.data, "valor": copia.valor, "categoria": copia.categoria_id,
                "unidade": copia.unidade_id, "descricao": copia.descricao, "forma_pagamento": copia.forma_pagamento,
                "conta": copia.conta_id, "situacao": copia.situacao, "vencimento": copia.vencimento,
                "observacoes": copia.observacoes, "contato_nome": copia.contato.nome if copia.contato_id else "",
            }
        )
    unidade_id = _id_param(request, "unidade")
    if unidade_id:
        inicial["unidade"] = unidade_id
    if request.method == "POST":
        tipo = request.POST.get("tipo") if request.POST.get("tipo") in Lancamento.Tipo.values else tipo
    form = LancamentoForm(request.POST or None, initial=inicial, tipo=tipo)
    if request.method == "POST" and form.is_valid():
        try:
            lancamento = salvar_lancamento(form.save(commit=False), request.user)
            messages.success(request, f"{lancamento.get_tipo_display()} de {_brl(lancamento.valor)} registrada.")
            if "salvar_e_novo" in request.POST:
                return redirect(
                    f"{reverse('financeiro:lancamento_novo')}?tipo={lancamento.tipo}&unidade={lancamento.unidade_id}"
                )
            return redirect("financeiro:lancamento_lista")
        except ValidationError as erro:
            form.add_error(None, _erro(erro))
    return render(
        request,
        "financeiro/lancamento_form.html",
        {"form": form, "tipo": tipo, "contatos": _contatos_sugeridos(), "duplicando": bool(duplicar_id)},
    )


def lancamento_editar(request, pk):
    lancamento = get_object_or_404(Lancamento.objects.select_related("contato", "categoria", "unidade"), pk=pk)
    tipo_pedido = request.POST.get("tipo") or request.GET.get("tipo")
    tipo = tipo_pedido if tipo_pedido in Lancamento.Tipo.values else lancamento.tipo
    form = LancamentoForm(request.POST or None, instance=lancamento, tipo=tipo, initial={"tipo": tipo})
    if request.method == "POST" and form.is_valid():
        try:
            salvar_lancamento(form.save(commit=False), request.user)
            messages.success(request, "Lançamento atualizado.")
            return redirect("financeiro:lancamento_lista")
        except ValidationError as erro:
            form.add_error(None, _erro(erro))
    return render(
        request,
        "financeiro/lancamento_form.html",
        {
            "form": form,
            "tipo": tipo,
            "lancamento": lancamento,
            "contatos": _contatos_sugeridos(),
            "historico": _historico_lancamento(lancamento),
            "movimentos": lancamento.movimentos.select_related("conta"),
        },
    )


@require_POST
def lancamento_excluir(request, pk):
    lancamento = get_object_or_404(Lancamento, pk=pk)
    excluir_lancamento(lancamento, request.user)
    messages.success(request, "Lançamento excluído. A exclusão ficou registrada na trilha de auditoria.")
    return redirect("financeiro:lancamento_lista")


@require_POST
def lancamento_pagar(request, pk):
    lancamento = get_object_or_404(Lancamento, pk=pk)
    try:
        marcar_como_pago(lancamento, hoje(), request.user)
        verbo = "recebido" if lancamento.tipo == Lancamento.Tipo.RECEITA else "pago"
        messages.success(request, f"Lançamento marcado como {verbo} hoje.")
    except ValidationError as erro:
        messages.error(request, _erro(erro))
    return redirect(_voltar(request, reverse("financeiro:lancamento_lista")))


def _brl(valor):
    inteiro, centavos = f"{valor:.2f}".split(".")
    return f"R$ {int(inteiro):,}".replace(",", ".") + f",{centavos}"


# --- Conciliação bancária ---------------------------------------------------------------------------


def conciliacao(request):
    contas = list(Conta.objects.filter(ativa=True, tipo=Conta.Tipo.BANCO))
    if not contas:
        return render(request, "financeiro/conciliacao.html", {"sem_conta": True})
    conta_id = _id_param(request, "conta")
    conta = next((c for c in contas if c.pk == conta_id), contas[0])
    situacao = request.GET.get("situacao", MovimentoBancario.Situacao.PENDENTE)
    sentido = request.GET.get("sentido", "")
    movimentos = MovimentoBancario.objects.select_related("lancamento__categoria", "conciliado_por").filter(conta=conta)
    contagens = dict(movimentos.values_list("situacao").annotate(n=Count("id")))
    if situacao in MovimentoBancario.Situacao.values:
        movimentos = movimentos.filter(situacao=situacao)
    if sentido == "creditos":
        movimentos = movimentos.filter(valor__gt=0)
    elif sentido == "debitos":
        movimentos = movimentos.filter(valor__lt=0)
    termo = request.GET.get("q", "").strip()
    if termo:
        movimentos = movimentos.filter(
            Q(contraparte__icontains=termo) | Q(historico__icontains=termo) | Q(observacao__icontains=termo)
        )
    data = request.GET.get("data", "")
    if data:
        try:
            movimentos = movimentos.filter(data=data_iso(data))
        except ValueError:
            pass
    movimentos = movimentos.order_by("data", "ordem")
    # Filtrando um dia, mostra o dia inteiro para permitir selecionar todos os PIX de uma venda.
    pagina = Paginator(movimentos, 500 if data else 60).get_page(request.GET.get("pagina"))
    sugestoes = sugestoes_em_lote(list(pagina.object_list))
    for movimento in pagina.object_list:
        movimento.sugestoes = sugestoes.get(movimento.pk, [])
    saldo_extrato, data_extrato = conta.saldo_extrato()
    return render(
        request,
        "financeiro/conciliacao.html",
        {
            "contas": contas,
            "conta": conta,
            "pagina": pagina,
            "situacao": situacao,
            "sentido": sentido,
            "termo": termo,
            "data": data,
            "contagens": contagens,
            "saldo_sistema": conta.saldo_calculado(),
            "saldo_extrato": saldo_extrato,
            "data_extrato": data_extrato,
            "ultima_importacao": conta.importacoes.first(),
            "total_filtrado": movimentos.aggregate(t=Sum("valor"))["t"] or Decimal("0"),
            "dias_pendentes": (
                MovimentoBancario.objects.filter(conta=conta, situacao=MovimentoBancario.Situacao.PENDENTE)
                .values("data")
                .annotate(n=Count("id"), total=Sum("valor"))
                .order_by("data")[:40]
            ),
        },
    )


def _url_conciliacao(conta_id, extra=""):
    return f"{reverse('financeiro:conciliacao')}?conta={conta_id}{extra}"


def _movimentos_do_post(request):
    ids = [int(v) for v in request.POST.getlist("movimentos") if v.isdigit()]
    return list(MovimentoBancario.objects.filter(pk__in=ids).select_related("conta").order_by("data", "ordem"))


def extrato_importar(request):
    form = ImportarExtratoForm(request.POST or None, request.FILES or None)
    if not Conta.objects.filter(ativa=True, tipo=Conta.Tipo.BANCO).exists():
        messages.info(request, "Cadastre a conta bancária antes de importar o extrato.")
        return redirect(f"{reverse('financeiro:conta_nova')}?tipo=banco")
    if request.method == "POST" and form.is_valid():
        arquivo = form.cleaned_data["arquivo"]
        try:
            importacao = importar_extrato(arquivo.read(), arquivo.name, form.cleaned_data["conta"], request.user)
        except ArquivoInvalido as erro:
            form.add_error("arquivo", str(erro))
        else:
            if importacao.movimentos_novos:
                messages.success(
                    request,
                    f"{importacao.movimentos_novos} movimento(s) importado(s). "
                    f"{importacao.movimentos_repetidos} já existiam e foram ignorados.",
                )
            else:
                messages.info(request, "Todos os movimentos deste arquivo já tinham sido importados.")
            return redirect("financeiro:extrato_detalhe", pk=importacao.pk)
    return render(
        request,
        "financeiro/extrato_importar.html",
        {"form": form, "importacoes": ImportacaoExtrato.objects.select_related("conta", "importado_por")[:10]},
    )


def extrato_detalhe(request, pk):
    importacao = get_object_or_404(ImportacaoExtrato.objects.select_related("conta", "importado_por"), pk=pk)
    situacoes = dict(importacao.movimentos.values_list("situacao").annotate(n=Count("id")))
    return render(request, "financeiro/extrato_detalhe.html", {"importacao": importacao, "situacoes": situacoes})


@require_POST
def movimento_vincular(request):
    movimentos = _movimentos_do_post(request)
    lancamento_id = request.POST.get("lancamento", "")
    conta_id = movimentos[0].conta_id if movimentos else request.POST.get("conta", "")
    if not movimentos or not lancamento_id.isdigit():
        messages.error(request, "Selecione os movimentos e o lançamento a vincular.")
        return redirect(_url_conciliacao(conta_id))
    lancamento = get_object_or_404(Lancamento, pk=int(lancamento_id))
    try:
        conciliado = conciliar(
            movimentos, lancamento, request.user, separar_diferenca=request.POST.get("separar_diferenca") == "1"
        )
        mensagem = f"{len(movimentos)} movimento(s) conciliado(s) com “{conciliado.titulo}”."
        if conciliado.valor_reincorporado:
            mensagem += (
                f" {_brl(conciliado.valor_reincorporado)} voltaram da parte separada anteriormente para este lançamento."
            )
        if conciliado.lancamento_separado:
            mensagem += (
                f" A diferença de {_brl(conciliado.lancamento_separado.valor)}, que não passou pelo banco, "
                "ficou em um lançamento separado."
            )
        messages.success(request, mensagem)
        vinculado = sum((m.valor_absoluto for m in conciliado.movimentos.all()), Decimal("0"))
        if vinculado > conciliado.valor:
            messages.warning(
                request,
                f"Os movimentos vinculados a “{conciliado.titulo}” somam {_brl(vinculado)}, mais que o lançamento "
                f"({_brl(conciliado.valor)}). Confira se todos são da mesma venda ou pagamento.",
            )
    except ValidationError as erro:
        messages.error(request, _erro(erro))
    return redirect(_voltar(request, _url_conciliacao(conta_id)))


def movimento_escolher_lancamento(request):
    """Passo intermediário: escolher o lançamento existente para os movimentos selecionados."""
    if request.method != "POST":
        return redirect("financeiro:conciliacao")
    movimentos = _movimentos_do_post(request)
    if not movimentos:
        messages.error(request, "Selecione pelo menos um movimento.")
        return redirect("financeiro:conciliacao")
    tipo = movimentos[0].tipo_lancamento
    total = sum((m.valor_absoluto for m in movimentos), Decimal("0"))
    inicio = min(m.data for m in movimentos)
    fim = max(m.data for m in movimentos)
    termo = request.POST.get("q", "").strip()
    candidatos = (
        Lancamento.objects.select_related("categoria", "contato", "unidade")
        .filter(tipo=tipo)
        .filter(Q(conta__isnull=True) | Q(conta=movimentos[0].conta))
        .annotate(vinculos=Count("movimentos"))
    )
    if termo:
        candidatos = candidatos.filter(Q(descricao__icontains=termo) | Q(contato__nome__icontains=termo) | Q(categoria__nome__icontains=termo))
    else:
        candidatos = candidatos.filter(data__range=(date.fromordinal(inicio.toordinal() - 15), date.fromordinal(fim.toordinal() + 15)))
    candidatos = sorted(candidatos[:80], key=lambda l: (abs(l.valor - total), abs((l.data - inicio).days)))[:30]
    return render(
        request,
        "financeiro/movimento_vincular.html",
        {"movimentos": movimentos, "total": total, "candidatos": candidatos, "tipo": tipo, "termo": termo},
    )


def movimento_criar_lancamento(request):
    if request.method != "POST":
        return redirect("financeiro:conciliacao")
    movimentos = _movimentos_do_post(request)
    if not movimentos:
        messages.error(request, "Selecione pelo menos um movimento.")
        return redirect("financeiro:conciliacao")
    tipo = movimentos[0].tipo_lancamento
    if len({m.valor > 0 for m in movimentos}) > 1:
        messages.error(request, "Selecione apenas créditos ou apenas débitos para criar o lançamento.")
        return redirect(_url_conciliacao(movimentos[0].conta_id))
    confirmar = "confirmar" in request.POST
    inicial = {"agrupar": len(movimentos) > 1, "criar_contato": len(movimentos) == 1}
    if len(movimentos) == 1 and "pix" in (movimentos[0].forma + movimentos[0].historico).lower():
        inicial["forma_pagamento"] = Lancamento.FormaPagamento.PIX
    form = LancamentoDeMovimentosForm(request.POST if confirmar else None, initial=inicial, tipo=tipo)
    if confirmar and form.is_valid():
        dados = dict(form.cleaned_data)
        dados["contato"] = obter_contato(dados.pop("contato_nome", ""))
        try:
            criados = criar_lancamento_de_movimentos(movimentos, dados, request.user, agrupar=dados["agrupar"])
            total = sum((l.valor for l in criados), Decimal("0"))
            messages.success(request, f"{len(criados)} lançamento(s) criado(s) e conciliado(s), total {_brl(total)}.")
            return redirect(_url_conciliacao(movimentos[0].conta_id))
        except ValidationError as erro:
            form.add_error(None, _erro(erro))
    return render(
        request,
        "financeiro/movimento_criar.html",
        {
            "form": form,
            "movimentos": movimentos,
            "tipo": tipo,
            "total": sum((m.valor_absoluto for m in movimentos), Decimal("0")),
            "contatos": _contatos_sugeridos(),
        },
    )


@require_POST
def movimento_ignorar(request):
    movimentos = _movimentos_do_post(request)
    form = IgnorarMovimentosForm(request.POST)
    if not movimentos:
        messages.error(request, "Selecione pelo menos um movimento.")
        return redirect("financeiro:conciliacao")
    motivo = form.cleaned_data["motivo"] if form.is_valid() else ""
    quantidade = ignorar_movimentos(movimentos, motivo, request.user)
    messages.success(request, f"{quantidade} movimento(s) marcado(s) como ignorado(s).")
    return redirect(_url_conciliacao(movimentos[0].conta_id))


@require_POST
def movimento_reabrir(request, pk):
    movimento = get_object_or_404(MovimentoBancario, pk=pk)
    desfeito = reabrir_movimento(movimento, request.user)
    messages.success(request, f"Movimento voltou para a lista de pendentes. {desfeito}".strip())
    return redirect(_voltar(request, _url_conciliacao(movimento.conta_id)))


@require_POST
def conciliacao_automatica(request, pk):
    conta = get_object_or_404(Conta, pk=pk)
    quantidade = auto_conciliar(conta, request.user)
    if quantidade:
        messages.success(request, f"{quantidade} movimento(s) conciliado(s) automaticamente com lançamentos de mesmo valor.")
    else:
        messages.info(request, "Nenhum movimento tinha um único lançamento correspondente para conciliar automaticamente.")
    return redirect(_url_conciliacao(conta.pk))


# --- Relatórios -----------------------------------------------------------------------------------------


def relatorio(request):
    inicio, fim = _periodo(request)
    unidade_id = _id_param(request, "unidade")
    lancamentos = Lancamento.objects.filter(data__range=(inicio, fim))
    unidade = Unidade.objects.filter(pk=unidade_id).first() if unidade_id else None
    if unidade:
        lancamentos = lancamentos.filter(unidade=unidade)
    formas = (
        lancamentos.values("forma_pagamento", "tipo").annotate(total=Sum("valor"), quantidade=Count("id")).order_by("tipo", "-total")
    )
    rotulos_forma = dict(Lancamento.FormaPagamento.choices)
    for linha in formas:
        linha["rotulo"] = rotulos_forma.get(linha["forma_pagamento"], "Não informada")
    por_unidade = [
        {"unidade": u, **totais(lancamentos.filter(unidade=u))} for u in Unidade.objects.filter(ativa=True)
    ] if not unidade else []
    return render(
        request,
        "financeiro/relatorio.html",
        {
            "inicio": inicio,
            "fim": fim,
            "unidade": unidade,
            "unidades": Unidade.objects.filter(ativa=True),
            "resumo": resumo_por_categoria(lancamentos),
            "formas": formas,
            "por_unidade": por_unidade,
            "serie": serie_mensal(12, unidade=unidade, fim=fim),
            "a_receber": pendentes(Lancamento.Tipo.RECEITA),
            "a_pagar": pendentes(Lancamento.Tipo.DESPESA),
            "quantidade": lancamentos.count(),
        },
    )


# --- Cadastros -------------------------------------------------------------------------------------------


def categoria_lista(request):
    form = CategoriaForm(request.POST or None, initial={"tipo": request.GET.get("tipo", Categoria.Tipo.DESPESA)})
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoria cadastrada.")
        return redirect("financeiro:categoria_lista")
    ano = hoje().year
    categorias = Categoria.objects.annotate(
        quantidade=Count("lancamentos", filter=Q(lancamentos__data__year=ano)),
        total=Sum("lancamentos__valor", filter=Q(lancamentos__data__year=ano)),
    ).order_by("-ativa", "nome")
    return render(
        request,
        "financeiro/categoria_lista.html",
        {
            "form": form,
            "receitas": [c for c in categorias if c.tipo == Categoria.Tipo.RECEITA],
            "despesas": [c for c in categorias if c.tipo == Categoria.Tipo.DESPESA],
            "ano": ano,
        },
    )


def categoria_editar(request, pk):
    categoria = get_object_or_404(Categoria, pk=pk)
    form = CategoriaForm(request.POST or None, instance=categoria)
    if categoria.lancamentos.exists():
        form.fields["tipo"].disabled = True
        form.fields["tipo"].help_text = "O tipo não pode mudar porque a categoria já tem lançamentos."
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoria atualizada.")
        return redirect("financeiro:categoria_lista")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": f"Categoria “{categoria.nome}”", "voltar": reverse("financeiro:categoria_lista"),
        "sobretitulo": "Cadastros · Categorias",
    })


@require_POST
def categoria_alternar(request, pk):
    categoria = get_object_or_404(Categoria, pk=pk)
    categoria.ativa = not categoria.ativa
    categoria.save(update_fields=["ativa"])
    messages.success(request, f"Categoria “{categoria.nome}” {'reativada' if categoria.ativa else 'desativada'}.")
    return redirect("financeiro:categoria_lista")


def conta_lista(request):
    return render(request, "financeiro/conta_lista.html", {"contas": saldos_contas(), "inativas": Conta.objects.filter(ativa=False)})


def conta_nova(request):
    tipo = request.GET.get("tipo") if request.GET.get("tipo") in Conta.Tipo.values else Conta.Tipo.BANCO
    form = ContaForm(request.POST or None, initial={"tipo": tipo, "data_saldo_inicial": hoje()})
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Conta cadastrada.")
        return redirect("financeiro:conta_lista")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": "Nova conta", "voltar": reverse("financeiro:conta_lista"), "sobretitulo": "Cadastros · Contas",
        "explicacao": "Cadastre a conta bancária, o caixa em dinheiro e o cartão de crédito usados pela Casa.",
    })


def conta_editar(request, pk):
    conta = get_object_or_404(Conta, pk=pk)
    form = ContaForm(request.POST or None, instance=conta)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Conta atualizada.")
        return redirect("financeiro:conta_lista")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": conta.nome, "voltar": reverse("financeiro:conta_lista"), "sobretitulo": "Cadastros · Contas",
    })


@require_POST
def conta_alternar(request, pk):
    conta = get_object_or_404(Conta, pk=pk)
    conta.ativa = not conta.ativa
    conta.save(update_fields=["ativa"])
    messages.success(request, f"Conta “{conta.nome}” {'reativada' if conta.ativa else 'arquivada'}.")
    return redirect("financeiro:conta_lista")


def contato_lista(request):
    termo = request.GET.get("q", "").strip()
    tipo = request.GET.get("tipo", "")
    contatos = Contato.objects.annotate(
        quantidade=Count("lancamentos"),
        total_despesas=Sum("lancamentos__valor", filter=Q(lancamentos__tipo=Lancamento.Tipo.DESPESA)),
        total_receitas=Sum("lancamentos__valor", filter=Q(lancamentos__tipo=Lancamento.Tipo.RECEITA)),
    )
    if termo:
        contatos = contatos.filter(Q(nome__icontains=termo) | Q(documento__icontains=termo))
    if tipo in Contato.Tipo.values:
        contatos = contatos.filter(tipo=tipo)
    pagina = Paginator(contatos.order_by("-ativo", "nome"), 40).get_page(request.GET.get("pagina"))
    return render(
        request, "financeiro/contato_lista.html", {"pagina": pagina, "termo": termo, "tipo": tipo, "tipos": Contato.Tipo.choices}
    )


def contato_novo(request):
    form = ContatoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Contato cadastrado.")
        return redirect("financeiro:contato_lista")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": "Novo contato", "voltar": reverse("financeiro:contato_lista"),
        "sobretitulo": "Cadastros · Fornecedores e contatos",
    })


def contato_editar(request, pk):
    contato = get_object_or_404(Contato, pk=pk)
    form = ContatoForm(request.POST or None, instance=contato)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Contato atualizado.")
        return redirect("financeiro:contato_lista")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": contato.nome, "voltar": reverse("financeiro:contato_lista"),
        "sobretitulo": "Cadastros · Fornecedores e contatos",
        "link_extra": (f"{reverse('financeiro:lancamento_lista')}?contato={contato.pk}&inicio=2000-01-01", "Ver lançamentos deste contato"),
    })


@require_POST
def contato_excluir(request, pk):
    contato = get_object_or_404(Contato, pk=pk)
    try:
        contato.delete()
        messages.success(request, "Contato excluído.")
    except ProtectedError:
        contato.ativo = False
        contato.save(update_fields=["ativo"])
        messages.info(request, "O contato tem lançamentos; ele foi arquivado em vez de excluído.")
    return redirect("financeiro:contato_lista")


# --- Folha de pagamento -----------------------------------------------------------------------------------


def folha(request):
    parametros = ParametrosFolha.atual()
    colaboradores = list(Colaborador.objects.select_related("unidade"))
    linhas = [{"colaborador": c, **c.custo(parametros)} for c in colaboradores]
    ativos = [l for l in linhas if l["colaborador"].ativo]
    mes = hoje().replace(day=1)
    gerados = set(
        Lancamento.objects.filter(referencia__startswith="folha:", referencia__endswith=f":{mes:%Y-%m}").values_list(
            "referencia", flat=True
        )
    )
    for linha in linhas:
        linha["gerado_mes"] = f"folha:{linha['colaborador'].pk}:{mes:%Y-%m}" in gerados
    return render(
        request,
        "financeiro/folha.html",
        {
            "linhas": linhas,
            "parametros": parametros,
            "parametros_form": ParametrosFolhaForm(instance=parametros),
            "total": sum((l["total"] for l in ativos), Decimal("0")),
            "total_ativos": len(ativos),
            "total_salarios": sum((l["salario"] for l in ativos), Decimal("0")),
            "mes": mes,
            "historico": Lancamento.objects.filter(origem=Lancamento.Origem.FOLHA)
            .values("data").annotate(total=Sum("valor"), n=Count("id")).order_by("-data")[:6],
        },
    )


@require_POST
def folha_gerar(request):
    try:
        mes = data_iso(request.POST.get("mes", "") + "-01")
    except ValueError:
        mes = hoje().replace(day=1)
    criados, existentes = gerar_folha(mes, request.user)
    if criados:
        messages.success(request, f"{len(criados)} lançamento(s) da folha de {mes:%m/%Y} criado(s) como a pagar.")
    if existentes:
        messages.info(request, f"{len(existentes)} colaborador(es) já tinham a folha de {mes:%m/%Y} lançada.")
    if not criados and not existentes:
        messages.info(request, "Cadastre colaboradores ativos para gerar a folha.")
    return redirect("financeiro:folha")


@require_POST
def folha_parametros(request):
    if not request.user.is_superuser:
        messages.error(request, "Somente administradores alteram os parâmetros da folha.")
        return redirect("financeiro:folha")
    form = ParametrosFolhaForm(request.POST, instance=ParametrosFolha.atual())
    if form.is_valid():
        form.save()
        messages.success(request, "Parâmetros da folha atualizados.")
    else:
        messages.error(request, "Revise os parâmetros informados.")
    return redirect("financeiro:folha")


def colaborador_novo(request):
    form = ColaboradorForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Colaborador(a) cadastrado(a).")
        return redirect("financeiro:folha")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": "Novo(a) colaborador(a)", "voltar": reverse("financeiro:folha"),
        "sobretitulo": "Folha de pagamento",
    })


def colaborador_editar(request, pk):
    colaborador = get_object_or_404(Colaborador, pk=pk)
    form = ColaboradorForm(request.POST or None, instance=colaborador)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Cadastro atualizado.")
        return redirect("financeiro:folha")
    return render(request, "financeiro/cadastro_form.html", {
        "form": form, "titulo": colaborador.nome, "voltar": reverse("financeiro:folha"), "sobretitulo": "Folha de pagamento",
    })


@require_POST
def colaborador_alternar(request, pk):
    colaborador = get_object_or_404(Colaborador, pk=pk)
    colaborador.ativo = not colaborador.ativo
    colaborador.save(update_fields=["ativo"])
    messages.success(request, f"{colaborador.nome} {'reativado(a)' if colaborador.ativo else 'desligado(a) da folha'}.")
    return redirect("financeiro:folha")

