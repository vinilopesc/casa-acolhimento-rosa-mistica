import time
from datetime import date

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.acesso import registrar_evento
from core.campos import data_iso
from core.models import EventoAcesso
from core.planilhas import Aba, resposta_xlsx

from .apresentacao import diferencas
from .forms import (
    SUGESTOES,
    AcolhidaForm,
    EntradaForm,
    HistoricoInicialForm,
    MotivoSaidaForm,
    ObjetivoForm,
    RelatorioMensalForm,
    SaidaForm,
)
from .models import Acolhida, Acolhimento, HistoricoInicial, MotivoSaida, Objetivo, ProjetoDeVida, RelatorioMensal
from .selectors import (
    hoje,
    indicadores as calcular_indicadores,
    pendencias as calcular_pendencias,
    presentes_hoje,
    primeiro_dia,
    prontuario_contexto,
    serie_mensal,
    ultimo_dia,
)
from .services import (
    abrir_acolhimento,
    adicionar_objetivo,
    atualizar_historico_inicial,
    concluir_objetivo as concluir_objetivo_servico,
    concluir_projeto,
    corrigir_acolhimento,
    corrigir_relatorio,
    corrigir_saida,
    criar_relatorio,
    desfazer_saida,
    obter_projeto,
    registrar_saida,
    salvar_com_auditoria,
)

ABAS = [
    ("resumo", "Resumo", "layout-dashboard"),
    ("historico", "Histórico inicial", "file-text"),
    ("acolhimentos", "Acolhimentos", "door-open"),
    ("projeto", "Projeto de vida", "target"),
    ("relatorios", "Relatórios", "notebook-pen"),
    ("alteracoes", "Alterações", "history"),
]
INTERVALO_REGISTRO_CONSULTA = 30 * 60
ROTULOS_SITUACAO = {"todas": "todas", "na-casa": "na Casa", "egressas": "egressas"}


def _mensagens_erro(erro):
    return "; ".join(getattr(erro, "messages", None) or [str(erro)])


def _periodo(request):
    """Período (início, fim) dos filtros; padrão: mês atual até hoje."""
    agora = hoje()
    try:
        inicio = data_iso(request.GET["inicio"]) if request.GET.get("inicio") else agora.replace(day=1)
        fim = data_iso(request.GET["fim"]) if request.GET.get("fim") else agora
    except ValueError:
        messages.error(request, "Informe datas válidas para o período.")
        return agora.replace(day=1), agora
    if inicio > fim:
        inicio, fim = fim, inicio
    return inicio, fim


def _acolhida_filtro(request):
    valor = request.GET.get("acolhida", "").strip().lstrip("#")
    if valor.isdigit():
        return Acolhida.objects.filter(pk=int(valor)).first()
    return None


def _registrar_consulta(request, acolhida, tipo=EventoAcesso.Tipo.PRONTUARIO_CONSULTADO, detalhe=""):
    """Registra a consulta ao prontuário, no máximo uma vez a cada 30 minutos por sessão."""
    if tipo == EventoAcesso.Tipo.PRONTUARIO_CONSULTADO:
        consultas = request.session.get("consultas_prontuario", {})
        chave = str(acolhida.pk)
        agora = time.time()
        if agora - consultas.get(chave, 0) < INTERVALO_REGISTRO_CONSULTA:
            return
        consultas[chave] = agora
        request.session["consultas_prontuario"] = consultas
    registrar_evento(request, tipo, acolhida=acolhida, detalhe=detalhe)


def _opcoes_acolhidas():
    return Acolhida.objects.only("pk", "nome_completo", "nome_social").order_by("nome_completo")


# --- Painel -------------------------------------------------------------------------


def painel(request):
    presentes = presentes_hoje()
    pend = calcular_pendencias()
    mes = primeiro_dia(hoje())
    serie = serie_mensal(12)
    entradas_mes = Acolhimento.objects.filter(data_entrada__gte=mes).count()
    saidas_mes = Acolhimento.objects.filter(data_saida__gte=mes).count()
    # Só entre as acolhidas presentes: relatório de quem já saiu não cobre pendência de ninguém.
    relatorios_mes = sum(1 for item in presentes if not item["pendente"])
    recentes = (
        RelatorioMensal.objects.select_related("acolhida", "atualizado_por").order_by("-atualizado_em")[:5]
    )
    contexto = {
        "presentes": presentes,
        "total_presentes": len(presentes),
        "pendencias": pend,
        "serie": serie,
        "entradas_mes": entradas_mes,
        "saidas_mes": saidas_mes,
        "relatorios_mes": relatorios_mes,
        "relatorios_esperados": len(presentes),
        "relatorios_recentes": recentes,
        "mes": mes,
        "total_acolhidas": Acolhida.objects.count(),
    }
    if request.user.tem_acesso("financeiro"):
        from financeiro.selectors import mes_padrao, resumo_mes

        contexto["financeiro"] = resumo_mes(mes_padrao())
    return render(request, "prontuario/painel.html", contexto)


# --- Acolhidas ------------------------------------------------------------------------


def _acolhidas_filtradas(request):
    termo = request.GET.get("q", "").strip()
    situacao = request.GET.get("situacao", "todas")
    ordem = request.GET.get("ordem", "nome")
    acolhidas = Acolhida.objects.buscar(termo).with_situacao()
    if situacao == "na-casa":
        acolhidas = acolhidas.filter(acolhimento_aberto_id__isnull=False)
    elif situacao == "egressas":
        acolhidas = acolhidas.filter(acolhimento_aberto_id__isnull=True, total_acolhimentos__gt=0)
    ordens = {
        "nome": ["nome_completo", "id"],
        "recentes": ["-criado_em", "-id"],
        "entrada": [F("entrada_aberta").desc(nulls_last=True), "nome_completo"],
        "id": ["id"],
    }
    return acolhidas.order_by(*ordens.get(ordem, ordens["nome"])), termo, situacao, ordem


def acolhida_exportar(request):
    acolhidas, termo, situacao, _ = _acolhidas_filtradas(request)
    registrar_evento(request, EventoAcesso.Tipo.EXPORTACAO, detalhe=f"Lista de acolhidas ({situacao})")
    linhas = [
        [
            a.pk,
            a.nome_completo,
            a.nome_social,
            a.data_nascimento,
            a.idade,
            a.estado_civil,
            a.filhos,
            a.escolaridade,
            a.naturalidade,
            "Na Casa" if a.acolhimento_aberto_id else ("Egressa" if a.total_acolhimentos else "Sem acolhimento"),
            a.entrada_aberta,
            a.ultima_saida,
            a.total_acolhimentos,
        ]
        for a in acolhidas
    ]
    aba = Aba(
        "Acolhidas",
        ["ID", "Nome completo", "Nome social", "Nascimento", "Idade", "Estado civil", "Filhos", "Escolaridade",
         "Naturalidade", "Situação", "Na Casa desde", "Última saída", "Passagens"],
        linhas,
        larguras=[8, 34, 20, 13, 8, 15, 8, 22, 22, 15, 14, 14, 10],
        descricao=f"Acolhidas — {ROTULOS_SITUACAO.get(situacao, 'todas')}",
    )
    return resposta_xlsx(f"acolhidas-{hoje():%Y-%m-%d}.xlsx", [aba])


def acolhida_lista(request):
    acolhidas, termo, situacao, ordem = _acolhidas_filtradas(request)
    pagina = Paginator(acolhidas, 25).get_page(request.GET.get("pagina"))
    contagens = {
        "todas": Acolhida.objects.count(),
        "na_casa": Acolhida.objects.acolhidas_agora().count(),
    }
    contagens["egressas"] = (
        Acolhida.objects.filter(acolhimentos__isnull=False).distinct().count() - contagens["na_casa"]
    )
    return render(
        request,
        "prontuario/acolhida_lista.html",
        {"pagina": pagina, "termo": termo, "situacao": situacao, "ordem": ordem, "contagens": contagens},
    )


def acolhida_nova(request):
    inicial = {"nome_completo": request.GET.get("nome", "")[:200]} if request.method == "GET" else None
    acolhida_form = AcolhidaForm(request.POST or None, initial=inicial)
    entrada_form = EntradaForm(request.POST or None)
    historico_form = HistoricoInicialForm(request.POST or None)
    homonimas = []
    if request.method == "POST":
        valido = all([acolhida_form.is_valid(), entrada_form.is_valid(), historico_form.is_valid()])
        if valido:
            try:
                with transaction.atomic():
                    acolhida = acolhida_form.save(commit=False)
                    salvar_com_auditoria(acolhida, request.user)
                    abrir_acolhimento(acolhida, entrada_form.cleaned_data, historico_form.cleaned_data, request.user)
                messages.success(request, f"Prontuário de {acolhida.nome_exibicao} criado e acolhimento aberto.")
                return redirect("prontuario:acolhida_detalhe", pk=acolhida.pk)
            except (ValidationError, IntegrityError) as erro:
                acolhida_form.add_error(None, _mensagens_erro(erro))
    nome = (request.POST.get("nome_completo") or request.GET.get("nome") or "").strip()
    if len(nome) >= 4:
        primeiro_nome = nome.split()[0]
        homonimas = list(
            Acolhida.objects.with_situacao().filter(
                Q(nome_completo__icontains=primeiro_nome) & Q(nome_completo__icontains=nome.split()[-1])
            )[:5]
        )
    return render(
        request,
        "prontuario/acolhida_nova.html",
        {
            "acolhida_form": acolhida_form,
            "entrada_form": entrada_form,
            "historico_form": historico_form,
            "sugestoes": SUGESTOES,
            "homonimas": homonimas,
        },
    )


def acolhida_editar(request, pk):
    acolhida = get_object_or_404(Acolhida, pk=pk)
    _registrar_consulta(request, acolhida)
    form = AcolhidaForm(request.POST or None, instance=acolhida)
    if request.method == "POST" and form.is_valid():
        try:
            salvar_com_auditoria(form.save(commit=False), request.user)
            messages.success(request, "Identificação atualizada. A alteração foi registrada no histórico.")
            return redirect("prontuario:acolhida_detalhe", pk=acolhida.pk)
        except ValidationError as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(
        request, "prontuario/acolhida_editar.html", {"form": form, "acolhida": acolhida, "sugestoes": SUGESTOES}
    )


def acolhida_detalhe(request, pk):
    acolhida = get_object_or_404(Acolhida.objects.select_related("historico_inicial__atualizado_por"), pk=pk)
    aba = request.GET.get("aba", "resumo")
    if aba not in {chave for chave, _, _ in ABAS}:
        aba = "resumo"
    _registrar_consulta(request, acolhida)
    contexto = {"acolhida": acolhida, "aba": aba, "abas": ABAS, **prontuario_contexto(acolhida)}
    try:
        contexto["historico_inicial"] = acolhida.historico_inicial
    except HistoricoInicial.DoesNotExist:
        contexto["historico_inicial"] = None
    relatorios = acolhida.relatorios.select_related("atualizado_por", "acolhimento").order_by("-mes")
    contexto["total_relatorios"] = relatorios.count()
    contexto["total_alteracoes"] = acolhida.historico_alteracoes.count()
    contexto["relatorio_mes"] = relatorios.filter(mes=primeiro_dia(hoje())).first()

    if aba == "resumo":
        contexto["relatorios"] = relatorios[:3]
        contexto["alteracoes"] = diferencas(acolhida.historico_alteracoes.select_related("usuario")[:4])
    elif aba == "relatorios":
        contexto["relatorios"] = relatorios
    elif aba == "projeto":
        contexto["objetivo_form"] = ObjetivoForm()
    elif aba == "alteracoes":
        pagina = Paginator(acolhida.historico_alteracoes.select_related("usuario"), 30).get_page(
            request.GET.get("pagina")
        )
        pagina.object_list = diferencas(pagina.object_list)
        contexto["pagina"] = pagina
    return render(request, "prontuario/acolhida_detalhe.html", contexto)


def acolhida_imprimir(request, pk):
    acolhida = get_object_or_404(Acolhida.objects.select_related("historico_inicial__atualizado_por"), pk=pk)
    _registrar_consulta(request, acolhida, EventoAcesso.Tipo.PRONTUARIO_IMPRESSO)
    contexto = {"acolhida": acolhida, **prontuario_contexto(acolhida)}
    try:
        contexto["historico_inicial"] = acolhida.historico_inicial
    except HistoricoInicial.DoesNotExist:
        contexto["historico_inicial"] = None
    contexto["relatorios"] = acolhida.relatorios.select_related("atualizado_por").order_by("-mes")
    contexto["emitido_em"] = timezone.localtime()
    return render(request, "prontuario/acolhida_imprimir.html", contexto)


def historico_inicial_editar(request, pk):
    acolhida = get_object_or_404(Acolhida, pk=pk)
    _registrar_consulta(request, acolhida)
    try:
        historico = acolhida.historico_inicial
    except HistoricoInicial.DoesNotExist:
        historico = None
    form = HistoricoInicialForm(request.POST or None, instance=historico)
    if request.method == "POST" and form.is_valid():
        try:
            atualizar_historico_inicial(acolhida, form.cleaned_data, request.user)
            messages.success(request, "Histórico inicial atualizado. A versão anterior ficou registrada nas alterações.")
            return redirect(reverse("prontuario:acolhida_detalhe", args=[acolhida.pk]) + "?aba=historico")
        except ValidationError as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(request, "prontuario/historico_inicial_form.html", {"form": form, "acolhida": acolhida})


# --- Acolhimentos ------------------------------------------------------------------------


def acolhimento_entrada(request, pk):
    acolhida = get_object_or_404(Acolhida, pk=pk)
    _registrar_consulta(request, acolhida)
    if Acolhimento.objects.filter(acolhida=acolhida, data_saida__isnull=True).exists():
        messages.info(request, "Esta acolhida já tem um acolhimento aberto.")
        return redirect("prontuario:acolhida_detalhe", pk=acolhida.pk)
    try:
        historico_atual = acolhida.historico_inicial
    except HistoricoInicial.DoesNotExist:
        historico_atual = None
    entrada_form = EntradaForm(request.POST or None)
    historico_form = HistoricoInicialForm(request.POST or None, instance=historico_atual)
    if request.method == "POST" and entrada_form.is_valid() and historico_form.is_valid():
        try:
            abrir_acolhimento(acolhida, entrada_form.cleaned_data, historico_form.cleaned_data, request.user)
            messages.success(request, "Retorno registrado: novo acolhimento aberto e histórico inicial atualizado.")
            return redirect("prontuario:acolhida_detalhe", pk=acolhida.pk)
        except (ValidationError, IntegrityError) as erro:
            entrada_form.add_error(None, _mensagens_erro(erro))
    ultimo = acolhida.acolhimentos.order_by("-data_entrada").first()
    return render(
        request,
        "prontuario/acolhimento_entrada.html",
        {
            "acolhida": acolhida,
            "entrada_form": entrada_form,
            "historico_form": historico_form,
            "ultimo": ultimo,
            "sugestoes": SUGESTOES,
        },
    )


def acolhimento_saida(request, pk):
    episodio = get_object_or_404(Acolhimento.objects.select_related("acolhida"), pk=pk)
    _registrar_consulta(request, episodio.acolhida)
    if not episodio.aberto:
        messages.info(request, "Este acolhimento já foi encerrado.")
        return redirect("prontuario:acolhida_detalhe", pk=episodio.acolhida_id)
    form = SaidaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            registrar_saida(
                episodio,
                form.cleaned_data["data_saida"],
                form.cleaned_data["observacoes_saida"],
                form.cleaned_data["motivos"],
                request.user,
            )
            messages.success(request, f"Saída de {episodio.acolhida.nome_exibicao} registrada. Acolhimento encerrado.")
            return redirect("prontuario:acolhida_detalhe", pk=episodio.acolhida_id)
        except (ValidationError, IntegrityError) as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(request, "prontuario/acolhimento_saida.html", {"form": form, "episodio": episodio})


def acolhimento_saida_editar(request, pk):
    episodio = get_object_or_404(Acolhimento.objects.select_related("acolhida"), pk=pk)
    _registrar_consulta(request, episodio.acolhida)
    if episodio.aberto:
        return redirect("prontuario:acolhimento_saida", pk=episodio.pk)
    usados = [uso.motivo for uso in episodio.motivos_saida_registrados.select_related("motivo")]
    form = SaidaForm(
        request.POST or None,
        motivos_atuais=usados,
        initial={
            "data_saida": episodio.data_saida,
            "observacoes_saida": episodio.observacoes_saida,
            "motivos": [m.pk for m in usados],
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            corrigir_saida(
                episodio,
                form.cleaned_data["data_saida"],
                form.cleaned_data["observacoes_saida"],
                form.cleaned_data["motivos"],
                request.user,
            )
            messages.success(request, "Saída corrigida. A alteração foi registrada no histórico.")
            return redirect(reverse("prontuario:acolhida_detalhe", args=[episodio.acolhida_id]) + "?aba=acolhimentos")
        except (ValidationError, IntegrityError) as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(
        request, "prontuario/acolhimento_saida.html", {"form": form, "episodio": episodio, "correcao": True}
    )


@require_POST
def acolhimento_desfazer_saida(request, pk):
    episodio = get_object_or_404(Acolhimento, pk=pk)
    try:
        desfazer_saida(episodio, request.user)
        messages.success(request, "Saída desfeita. O acolhimento voltou a ficar aberto.")
    except PermissionDenied as erro:
        messages.error(request, str(erro))
    except ValidationError as erro:
        messages.error(request, _mensagens_erro(erro))
    return redirect(reverse("prontuario:acolhida_detalhe", args=[episodio.acolhida_id]) + "?aba=acolhimentos")


def acolhimento_editar(request, pk):
    episodio = get_object_or_404(Acolhimento.objects.select_related("acolhida"), pk=pk)
    _registrar_consulta(request, episodio.acolhida)
    form = EntradaForm(request.POST or None, instance=episodio)
    if request.method == "POST" and form.is_valid():
        try:
            corrigir_acolhimento(episodio, form.cleaned_data, request.user)
            messages.success(request, "Dados da entrada corrigidos. A alteração foi registrada no histórico.")
            return redirect(reverse("prontuario:acolhida_detalhe", args=[episodio.acolhida_id]) + "?aba=acolhimentos")
        except (ValidationError, IntegrityError) as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(
        request, "prontuario/acolhimento_editar.html", {"form": form, "episodio": episodio, "sugestoes": SUGESTOES}
    )


# --- Projeto de vida ---------------------------------------------------------------------


def _url_projeto(acolhida_id):
    return reverse("prontuario:acolhida_detalhe", args=[acolhida_id]) + "?aba=projeto"


@require_POST
def objetivo_adicionar(request, pk):
    acolhida = get_object_or_404(Acolhida, pk=pk)
    form = ObjetivoForm(request.POST)
    if form.is_valid():
        projeto = obter_projeto(acolhida, request.user)
        try:
            adicionar_objetivo(projeto, form.cleaned_data["descricao"].strip(), request.user)
            messages.success(request, "Objetivo adicionado ao projeto de vida.")
        except ValidationError as erro:
            messages.error(request, _mensagens_erro(erro))
    else:
        messages.error(request, "Descreva o objetivo antes de adicionar.")
    return redirect(_url_projeto(acolhida.pk))


@require_POST
def objetivo_concluir(request, pk):
    objetivo = get_object_or_404(Objetivo.objects.select_related("projeto__acolhida"), pk=pk)
    concluir_objetivo_servico(objetivo, request.user)
    messages.success(request, "Objetivo marcado como concluído.")
    return redirect(_url_projeto(objetivo.projeto.acolhida_id))


@require_POST
def projeto_concluir(request, pk):
    projeto = get_object_or_404(ProjetoDeVida.objects.select_related("acolhida"), pk=pk)
    try:
        concluir_projeto(projeto, request.user)
        messages.success(request, "Projeto de vida marcado como completo. Novos objetivos continuam permitidos.")
    except PermissionDenied as erro:
        messages.error(request, str(erro))
    return redirect(_url_projeto(projeto.acolhida_id))


# --- Relatórios mensais --------------------------------------------------------------------


def _relatorios_filtrados(request):
    inicio, fim = _periodo(request)
    acolhida = _acolhida_filtro(request)
    inicio_mes = primeiro_dia(inicio)
    fim_mes = primeiro_dia(fim)
    fim_calendario = ultimo_dia(fim_mes)
    lista = RelatorioMensal.objects.select_related("acolhida", "atualizado_por", "criado_por").filter(
        mes__gte=inicio_mes, mes__lte=fim_mes
    )
    movimentos = Acolhimento.objects.select_related("acolhida").filter(
        Q(data_entrada__range=(inicio_mes, fim_calendario)) | Q(data_saida__range=(inicio_mes, fim_calendario))
    )
    if acolhida:
        lista = lista.filter(acolhida=acolhida)
        movimentos = movimentos.filter(acolhida=acolhida)
    return {
        "inicio_periodo": inicio,
        "fim_periodo": fim,
        "inicio_mes": inicio_mes,
        "fim_calendario": fim_calendario,
        "acolhida_selecionada": acolhida,
        "lista": lista.order_by("-mes", "acolhida__nome_completo"),
        "movimentos": movimentos.order_by("-data_entrada"),
    }


def relatorio_lista(request):
    mes_atual = primeiro_dia(hoje())
    if request.GET.get("pendentes"):
        presentes = presentes_hoje()
        pendentes = [p for p in presentes if p["pendente"]]
        return render(
            request,
            "prontuario/relatorio_pendentes.html",
            {
                "presentes": presentes,
                "mes": mes_atual,
                "pendentes": pendentes,
                "registrados": len(presentes) - len(pendentes),
            },
        )
    dados = _relatorios_filtrados(request)
    pagina = Paginator(dados["lista"], 25).get_page(request.GET.get("pagina"))
    return render(
        request,
        "prontuario/relatorio_lista.html",
        {**dados, "pagina": pagina, "acolhidas": _opcoes_acolhidas(), "mes_atual": mes_atual},
    )


def relatorio_exportar(request):
    dados = _relatorios_filtrados(request)
    registrar_evento(
        request,
        EventoAcesso.Tipo.EXPORTACAO,
        acolhida=dados["acolhida_selecionada"],
        detalhe=f"Relatórios mensais {dados['inicio_mes']:%m/%Y} a {dados['fim_calendario']:%m/%Y}",
    )
    linhas = [
        [
            r.mes,
            r.acolhida_id,
            r.acolhida.nome_exibicao,
            r.acompanhamento_realizado,
            r.encaminhamentos,
            r.resumo,
            r.versao,
            r.atualizado_por.nome_exibicao,
            r.atualizado_em,
        ]
        for r in dados["lista"]
    ]
    movimentos = [
        [
            m.acolhida_id,
            m.acolhida.nome_exibicao,
            m.pk,
            m.data_entrada,
            m.data_saida,
            ", ".join(m.motivos_saida_registrados.values_list("descricao_registrada", flat=True)),
        ]
        for m in dados["movimentos"]
    ]
    abas = [
        Aba(
            "Relatórios",
            ["Mês", "ID", "Acolhida", "Acompanhamento realizado", "Encaminhamentos", "Resumo", "Versão",
             "Atualizado por", "Atualizado em"],
            linhas,
            larguras=[12, 8, 30, 50, 40, 60, 8, 22, 18],
            descricao=f"Relatórios mensais — {dados['inicio_mes']:%m/%Y} a {dados['fim_calendario']:%m/%Y}",
        ),
        Aba(
            "Entradas e saídas",
            ["ID", "Acolhida", "Acolhimento", "Entrada", "Saída", "Motivos de saída"],
            movimentos,
            larguras=[8, 30, 12, 14, 14, 50],
        ),
    ]
    return resposta_xlsx(f"relatorios-mensais-{dados['inicio_mes']:%Y-%m}-a-{dados['fim_calendario']:%Y-%m}.xlsx", abas)


def relatorio_novo(request, pk):
    acolhida = get_object_or_404(Acolhida, pk=pk)
    _registrar_consulta(request, acolhida)
    mes_inicial = request.GET.get("mes", "")
    try:
        mes_inicial = data_iso(mes_inicial + "-01") if len(mes_inicial) == 7 else primeiro_dia(hoje())
    except ValueError:
        mes_inicial = primeiro_dia(hoje())
    existente = RelatorioMensal.objects.filter(acolhida=acolhida, mes=mes_inicial).first()
    if existente and request.method == "GET":
        messages.info(request, "Já existe relatório deste mês. Você pode revisá-lo ou corrigi-lo aqui.")
        return redirect("prontuario:relatorio_editar", pk=existente.pk)
    form = RelatorioMensalForm(request.POST or None, initial={"mes": mes_inicial}, acolhida=acolhida)
    if request.method == "POST" and form.is_valid():
        try:
            relatorio = criar_relatorio(
                acolhida,
                form.cleaned_data["mes"],
                {campo: form.cleaned_data[campo] for campo in ("acompanhamento_realizado", "encaminhamentos", "resumo")},
                request.user,
            )
            messages.success(request, "Relatório mensal registrado.")
            return redirect("prontuario:relatorio_detalhe", pk=relatorio.pk)
        except (ValidationError, IntegrityError) as erro:
            form.add_error(None, _mensagens_erro(erro))
    anterior = acolhida.relatorios.order_by("-mes").first()
    return render(
        request, "prontuario/relatorio_form.html", {"form": form, "acolhida": acolhida, "anterior": anterior}
    )


def relatorio_detalhe(request, pk):
    relatorio = get_object_or_404(
        RelatorioMensal.objects.select_related("acolhida", "acolhimento", "criado_por", "atualizado_por"), pk=pk
    )
    _registrar_consulta(request, relatorio.acolhida)
    versoes = relatorio.historico_versoes.select_related("alterado_por")
    return render(request, "prontuario/relatorio_detalhe.html", {"relatorio": relatorio, "versoes": versoes})


def relatorio_editar(request, pk):
    relatorio = get_object_or_404(RelatorioMensal.objects.select_related("acolhida"), pk=pk)
    _registrar_consulta(request, relatorio.acolhida)
    form = RelatorioMensalForm(request.POST or None, instance=relatorio, acolhida=relatorio.acolhida)
    if request.method == "POST" and form.is_valid():
        try:
            corrigir_relatorio(
                relatorio,
                form.cleaned_data["mes"],
                {campo: form.cleaned_data[campo] for campo in ("acompanhamento_realizado", "encaminhamentos", "resumo")},
                request.user,
            )
            messages.success(request, "Relatório corrigido. A versão anterior foi preservada.")
            return redirect("prontuario:relatorio_detalhe", pk=relatorio.pk)
        except (ValidationError, IntegrityError) as erro:
            form.add_error(None, _mensagens_erro(erro))
    return render(
        request,
        "prontuario/relatorio_form.html",
        {"form": form, "acolhida": relatorio.acolhida, "relatorio": relatorio},
    )


# --- Indicadores ----------------------------------------------------------------------------


def indicadores(request):
    inicio, fim = _periodo(request)
    acolhida = _acolhida_filtro(request)
    dados = calcular_indicadores(inicio, fim, acolhida=acolhida)
    return render(
        request,
        "prontuario/indicadores.html",
        {
            **dados,
            "inicio_periodo": inicio,
            "fim_periodo": fim,
            "acolhida_selecionada": acolhida,
            "acolhidas": _opcoes_acolhidas(),
            "serie": serie_mensal(12, acolhida=acolhida, fim=fim),
        },
    )


def indicadores_exportar(request):
    inicio, fim = _periodo(request)
    acolhida = _acolhida_filtro(request)
    dados = calcular_indicadores(inicio, fim, acolhida=acolhida)
    registrar_evento(
        request, EventoAcesso.Tipo.EXPORTACAO, acolhida=acolhida, detalhe=f"Indicadores {inicio:%d/%m/%Y}–{fim:%d/%m/%Y}"
    )
    resumo = [[n["rotulo"], n["valor"] if n["valor"] is not None else "—", n["unidade"], n["contexto"]]
              for n in dados["numeros"]]
    perfil = []
    for dist in dados["perfil"] + [dados["motivos_saida"]]:
        for item in dist.itens:
            perfil.append([dist.titulo, item["rotulo"], item["quantidade"], item["percentual"], dist.unidade])
    serie = [[p["mes"], p["entradas"], p["saidas"], p["presentes"]] for p in serie_mensal(12, acolhida=acolhida, fim=fim)]
    escopo = f" — {acolhida.nome_exibicao}" if acolhida else ""
    abas = [
        Aba("Indicadores", ["Indicador", "Valor", "Unidade", "Observação"], resumo, larguras=[32, 12, 16, 60],
            descricao=f"Indicadores de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}{escopo}"),
        Aba("Perfil", ["Dimensão", "Categoria", "Quantidade", "Percentual (%)", "Unidade"], perfil,
            larguras=[30, 40, 12, 14, 20]),
        Aba("Série mensal", ["Mês", "Entradas", "Saídas", "Acolhidas no fim do mês"], serie, larguras=[14, 12, 12, 24]),
    ]
    return resposta_xlsx(f"indicadores-{inicio:%Y-%m-%d}-a-{fim:%Y-%m-%d}.xlsx", abas)


# --- Motivos de saída --------------------------------------------------------------------------


def motivo_lista(request):
    form = MotivoSaidaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Motivo de saída cadastrado.")
        return redirect("prontuario:motivo_lista")
    motivos = MotivoSaida.objects.annotate(
        quantidade_usos=Count("usos"), ultimo_uso=Max("usos__acolhimento__data_saida")
    )
    return render(
        request,
        "prontuario/motivo_lista.html",
        {"form": form, "motivos": motivos.order_by("-ativo", "descricao")},
    )


def motivo_editar(request, pk):
    motivo = get_object_or_404(MotivoSaida, pk=pk)
    form = MotivoSaidaForm(request.POST or None, instance=motivo)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Motivo atualizado. As saídas anteriores mantêm o texto usado na época.")
        return redirect("prontuario:motivo_lista")
    return render(request, "prontuario/motivo_editar.html", {"form": form, "motivo": motivo})


@require_POST
def motivo_alternar(request, pk):
    motivo = get_object_or_404(MotivoSaida, pk=pk)
    motivo.ativo = not motivo.ativo
    motivo.save(update_fields=["ativo", "atualizado_em"])
    messages.success(request, f"Motivo “{motivo.descricao}” {'reativado' if motivo.ativo else 'desativado'}.")
    return redirect("prontuario:motivo_lista")
