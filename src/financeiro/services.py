"""Operações do financeiro. Toda gravação de lançamento passa por aqui para ficar auditada."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from .models import (
    AlteracaoFinanceira,
    Categoria,
    Colaborador,
    Contato,
    Lancamento,
    MovimentoBancario,
    ParametrosFolha,
)

JANELA_CONCILIACAO_DIAS = 5
CAMPOS_AUDITADOS = [
    "tipo", "unidade_id", "categoria_id", "data", "descricao", "valor", "forma_pagamento", "contato_id",
    "conta_id", "situacao", "vencimento", "data_pagamento", "observacoes",
]


def _valor_json(valor):
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return str(valor)
    return valor


def _snapshot(lancamento):
    return {campo: _valor_json(getattr(lancamento, campo)) for campo in CAMPOS_AUDITADOS}


def _registrar(lancamento_id, acao, actor, antes, depois):
    if acao == AlteracaoFinanceira.Acao.CRIACAO:
        anteriores, novos = {}, depois
    elif acao == AlteracaoFinanceira.Acao.EXCLUSAO:
        anteriores, novos = antes, {}
    else:
        alterados = [campo for campo in dict.fromkeys([*antes, *depois]) if antes.get(campo) != depois.get(campo)]
        if not alterados:
            return None
        anteriores = {campo: antes.get(campo) for campo in alterados}
        novos = {campo: depois.get(campo) for campo in alterados}
    return AlteracaoFinanceira.objects.create(
        lancamento_id_registrado=lancamento_id,
        acao=acao,
        usuario=actor,
        valores_anteriores=anteriores,
        valores_novos=novos,
    )


def obter_contato(nome, tipo=Contato.Tipo.FORNECEDOR):
    """Localiza contato pelo nome (sem diferenciar maiúsculas) ou cria um novo."""
    nome = " ".join((nome or "").split())
    if not nome:
        return None
    contato = Contato.objects.filter(nome__iexact=nome).first()
    if contato:
        return contato
    return Contato.objects.create(nome=nome[:160], tipo=tipo)


@transaction.atomic
def salvar_lancamento(lancamento, actor):
    antes = {}
    if lancamento.pk:
        antes = _snapshot(Lancamento.objects.select_for_update().get(pk=lancamento.pk))
    else:
        lancamento.criado_por = actor
    lancamento.atualizado_por = actor
    lancamento.full_clean()
    lancamento.save()
    acao = AlteracaoFinanceira.Acao.ALTERACAO if antes else AlteracaoFinanceira.Acao.CRIACAO
    _registrar(lancamento.pk, acao, actor, antes, _snapshot(lancamento))
    return lancamento


@transaction.atomic
def excluir_lancamento(lancamento, actor):
    lancamento = Lancamento.objects.select_for_update().get(pk=lancamento.pk)
    antes = _snapshot(lancamento)
    antes["referencia"] = lancamento.referencia
    lancamento.movimentos.update(
        situacao=MovimentoBancario.Situacao.PENDENTE, lancamento=None, conciliado_por=None, conciliado_em=None
    )
    pk = lancamento.pk
    lancamento.delete()
    _registrar(pk, AlteracaoFinanceira.Acao.EXCLUSAO, actor, antes, {})


@transaction.atomic
def marcar_como_pago(lancamento, data_pagamento, actor, conta=None):
    lancamento = Lancamento.objects.select_for_update().get(pk=lancamento.pk)
    lancamento.situacao = Lancamento.Situacao.PAGO
    lancamento.data_pagamento = data_pagamento
    if conta is not None:
        lancamento.conta = conta
    return salvar_lancamento(lancamento, actor)


def duplicar_lancamento(lancamento, actor, meses=1):
    """Cria um novo lançamento igual, deslocado em meses (contas recorrentes)."""

    def deslocar(data):
        if data is None:
            return None
        indice = data.year * 12 + data.month - 1 + meses
        ano, mes = indice // 12, indice % 12 + 1
        return date(ano, mes, min(data.day, calendar.monthrange(ano, mes)[1]))

    novo = Lancamento(
        tipo=lancamento.tipo,
        unidade=lancamento.unidade,
        categoria=lancamento.categoria,
        data=deslocar(lancamento.data),
        descricao=lancamento.descricao,
        valor=lancamento.valor,
        forma_pagamento=lancamento.forma_pagamento,
        contato=lancamento.contato,
        conta=lancamento.conta,
        situacao=Lancamento.Situacao.PENDENTE,
        vencimento=deslocar(lancamento.vencimento or lancamento.data),
        observacoes=lancamento.observacoes,
    )
    return novo


# --- Conciliação bancária ---------------------------------------------------------------


def _janela(movimento):
    """Período em que um lançamento pode corresponder ao movimento: ±5 dias ou o mesmo mês."""
    folga = timedelta(days=JANELA_CONCILIACAO_DIAS)
    primeiro = movimento.data.replace(day=1)
    ultimo = movimento.data.replace(day=calendar.monthrange(movimento.data.year, movimento.data.month)[1])
    return min(primeiro, movimento.data - folga), max(ultimo, movimento.data + folga)


def _compativel(lancamento, movimento):
    if lancamento.tipo != movimento.tipo_lancamento or lancamento.valor != movimento.valor_absoluto:
        return False
    if lancamento.conta_id not in (None, movimento.conta_id):
        return False
    inicio, fim = _janela(movimento)
    return any(d is not None and inicio <= d <= fim for d in (lancamento.data, lancamento.data_pagamento, lancamento.vencimento))


def sugestoes_em_lote(movimentos, limite=2):
    """Lançamentos de mesmo tipo e valor, sem movimento vinculado, até 5 dias de distância
    ou no mesmo mês do movimento — os mais próximos primeiro. Uma consulta para todos."""
    pendentes = [m for m in movimentos if m.situacao == MovimentoBancario.Situacao.PENDENTE]
    if not pendentes:
        return {}
    janelas = [_janela(m) for m in pendentes]
    inicio = min(j[0] for j in janelas)
    fim = max(j[1] for j in janelas)
    candidatos = list(
        Lancamento.objects.select_related("categoria", "contato", "unidade")
        .filter(valor__in={m.valor_absoluto for m in pendentes})
        .filter(Q(data__range=(inicio, fim)) | Q(data_pagamento__range=(inicio, fim)) | Q(vencimento__range=(inicio, fim)))
        .annotate(vinculos=Count("movimentos"))
        .filter(vinculos=0)
    )
    resultado = {}
    for movimento in pendentes:
        compativeis = [c for c in candidatos if _compativel(c, movimento)]
        if compativeis:
            resultado[movimento.pk] = sorted(
                compativeis, key=lambda l: (abs((l.data - movimento.data).days), l.pk)
            )[:limite]
    return resultado


def sugestoes_para(movimento, limite=3):
    return sugestoes_em_lote([movimento], limite=limite).get(movimento.pk, [])


def _validar_mesmo_sentido(movimentos):
    sentidos = {m.valor > 0 for m in movimentos}
    if len(sentidos) > 1:
        raise ValidationError("Selecione apenas créditos ou apenas débitos para tratar juntos.")


@transaction.atomic
def conciliar(movimentos, lancamento, actor, separar_diferenca=False):
    """Vincula movimentos do extrato a um lançamento.

    Com `separar_diferenca`, se o lançamento for maior que a soma dos movimentos (venda
    recebida parte em PIX e parte em dinheiro), a diferença vira um lançamento à parte, sem
    conta bancária — assim o saldo calculado da conta continua igual ao do banco.
    Retorna o lançamento conciliado; o separado fica em `lancamento.lancamento_separado`.
    """
    movimentos = list(MovimentoBancario.objects.select_for_update().filter(pk__in=[m.pk for m in movimentos]))
    if not movimentos:
        raise ValidationError("Selecione pelo menos um movimento do extrato.")
    _validar_mesmo_sentido(movimentos)
    if any(m.situacao == MovimentoBancario.Situacao.CONCILIADO and m.lancamento_id != lancamento.pk for m in movimentos):
        raise ValidationError("Há movimentos selecionados que já estão conciliados com outro lançamento.")
    if movimentos[0].tipo_lancamento != lancamento.tipo:
        raise ValidationError(
            "O lançamento escolhido é de outro tipo: créditos se vinculam a receitas e débitos a despesas."
        )
    contas = {m.conta_id for m in movimentos}
    if len(contas) > 1:
        raise ValidationError("Os movimentos selecionados são de contas diferentes.")
    if lancamento.conta_id and lancamento.conta_id != movimentos[0].conta_id:
        raise ValidationError(
            f"O lançamento está registrado em outra conta ({lancamento.conta}). "
            "Corrija a conta do lançamento ou escolha outro para vincular a este extrato."
        )
    separado = None
    reincorporado = _reincorporar_partes(movimentos, lancamento, actor)
    if separar_diferenca and not reincorporado:
        separado = _separar_diferenca(movimentos, lancamento, actor)
    agora = timezone.now()
    for movimento in movimentos:
        movimento.situacao = MovimentoBancario.Situacao.CONCILIADO
        movimento.lancamento = lancamento
        movimento.motivo_ignorado = ""
        movimento.conciliado_por = actor
        movimento.conciliado_em = agora
        movimento.save(update_fields=["situacao", "lancamento", "motivo_ignorado", "conciliado_por", "conciliado_em"])
    # O lançamento conciliado passa a pertencer à conta do extrato e fica pago na data do banco.
    lancamento = Lancamento.objects.select_for_update().get(pk=lancamento.pk)
    # Estado antes da conciliação: restaurado se todos os movimentos voltarem a pendentes.
    estado_anterior = {
        "situacao": lancamento.situacao,
        "conta_id": lancamento.conta_id,
        "data_pagamento": _valor_json(lancamento.data_pagamento),
        "vencimento": _valor_json(lancamento.vencimento),
    }
    alterado = False
    if lancamento.conta_id is None:
        lancamento.conta_id = movimentos[0].conta_id
        alterado = True
    if lancamento.situacao == Lancamento.Situacao.PENDENTE:
        lancamento.situacao = Lancamento.Situacao.PAGO
        lancamento.data_pagamento = max(m.data for m in movimentos)
        alterado = True
    if alterado:
        salvar_lancamento(lancamento, actor)
    AlteracaoFinanceira.objects.create(
        lancamento_id_registrado=lancamento.pk,
        acao=AlteracaoFinanceira.Acao.CONCILIACAO,
        usuario=actor,
        valores_anteriores={"estado_lancamento": estado_anterior} if alterado else {},
        valores_novos={"movimentos": [m.pk for m in movimentos]},
    )
    lancamento.lancamento_separado = separado
    lancamento.valor_reincorporado = reincorporado
    return lancamento


def _total_vinculado(movimentos, lancamento):
    """Soma dos movimentos do lançamento depois de vincular os movimentos informados."""
    ja_vinculados = sum(
        (m.valor_absoluto for m in lancamento.movimentos.exclude(pk__in=[m.pk for m in movimentos])), Decimal("0")
    )
    return ja_vinculados + sum((m.valor_absoluto for m in movimentos), Decimal("0"))


def _reincorporar_partes(movimentos, lancamento, actor):
    """Se chegam mais movimentos de um lançamento que já teve diferença separada (ex.: PIX
    da mesma venda em outro dia), devolve ao lançamento o valor necessário das partes
    separadas. Retorna o valor reincorporado."""
    lancamento = Lancamento.objects.select_for_update().get(pk=lancamento.pk)
    excesso = _total_vinculado(movimentos, lancamento) - lancamento.valor
    if excesso <= 0:
        return Decimal("0")
    reincorporado = Decimal("0")
    for parte in lancamento.partes_separadas.select_for_update().order_by("-pk"):
        if excesso <= 0:
            break
        mover = min(excesso, parte.valor)
        if mover == parte.valor:
            excluir_lancamento(parte, actor)
        else:
            parte.valor -= mover
            salvar_lancamento(parte, actor)
        excesso -= mover
        reincorporado += mover
    if reincorporado:
        lancamento.valor += reincorporado
        nota = f"R$ {reincorporado} reincorporados da parte separada na conciliação."
        lancamento.observacoes = f"{lancamento.observacoes} {nota}".strip()
        salvar_lancamento(lancamento, actor)
    return reincorporado


def _separar_diferenca(movimentos, lancamento, actor):
    lancamento = Lancamento.objects.select_for_update().get(pk=lancamento.pk)
    total = _total_vinculado(movimentos, lancamento)
    if total <= 0 or lancamento.valor <= total:
        return None
    diferenca = lancamento.valor - total
    forma_restante = lancamento.forma_pagamento
    if forma_restante == Lancamento.FormaPagamento.DINHEIRO_PIX:
        forma_restante = Lancamento.FormaPagamento.DINHEIRO
    conta = movimentos[0].conta
    separado = Lancamento(
        tipo=lancamento.tipo,
        unidade=lancamento.unidade,
        categoria=lancamento.categoria,
        data=lancamento.data,
        descricao=(f"{lancamento.titulo} — parte fora da conta bancária")[:200],
        valor=diferenca,
        forma_pagamento=forma_restante,
        contato=lancamento.contato,
        conta=None,
        situacao=lancamento.situacao,
        vencimento=lancamento.vencimento,
        data_pagamento=lancamento.data_pagamento,
        observacoes=(
            f"Separado na conciliação: do lançamento original de R$ {lancamento.valor}, "
            f"R$ {total} entraram na conta {conta.nome} e R$ {diferenca} não passaram pelo banco."
        ),
        origem=lancamento.origem,
        separado_de=lancamento,
    )
    salvar_lancamento(separado, actor)
    if lancamento.forma_pagamento == Lancamento.FormaPagamento.DINHEIRO_PIX:
        lancamento.forma_pagamento = Lancamento.FormaPagamento.PIX
    nota = f"Valor original R$ {lancamento.valor}; R$ {diferenca} separados no lançamento #{separado.pk}."
    lancamento.observacoes = f"{lancamento.observacoes} {nota}".strip()
    lancamento.valor = total
    salvar_lancamento(lancamento, actor)
    return separado


@transaction.atomic
def criar_lancamento_de_movimentos(movimentos, dados, actor, agrupar=True):
    """Cria lançamento(s) a partir de movimentos do extrato e já os concilia."""
    movimentos = list(
        MovimentoBancario.objects.select_for_update().filter(pk__in=[m.pk for m in movimentos]).order_by("data", "ordem")
    )
    if not movimentos:
        raise ValidationError("Selecione pelo menos um movimento do extrato.")
    _validar_mesmo_sentido(movimentos)
    if any(m.situacao != MovimentoBancario.Situacao.PENDENTE for m in movimentos):
        raise ValidationError("Há movimentos selecionados que já foram tratados. Atualize a página.")
    tipo = movimentos[0].tipo_lancamento
    categoria = dados["categoria"]
    if categoria.tipo != tipo:
        raise ValidationError(f"Escolha uma categoria de {'receita' if tipo == 'receita' else 'despesa'}.")
    grupos = [movimentos] if agrupar else [[m] for m in movimentos]
    criados = []
    for grupo in grupos:
        total = sum((m.valor_absoluto for m in grupo), Decimal("0"))
        primeiro = grupo[0]
        descricao = dados.get("descricao") or ""
        if not descricao and len(grupo) == 1:
            descricao = (primeiro.contraparte or primeiro.historico)[:200]
        contato = dados.get("contato")
        if contato is None and len(grupo) == 1 and primeiro.contraparte and dados.get("criar_contato"):
            contato = obter_contato(
                primeiro.contraparte, Contato.Tipo.FORNECEDOR if tipo == Lancamento.Tipo.DESPESA else Contato.Tipo.DOADOR
            )
            if contato and not contato.documento and primeiro.documento_contraparte and "*" not in primeiro.documento_contraparte:
                contato.documento = primeiro.documento_contraparte
                contato.save(update_fields=["documento"])
        data_final = max(m.data for m in grupo)
        lancamento = Lancamento(
            tipo=tipo,
            unidade=dados["unidade"],
            categoria=categoria,
            data=data_final if len(grupo) > 1 else primeiro.data,
            descricao=descricao,
            valor=total,
            forma_pagamento=dados.get("forma_pagamento") or "",
            contato=contato,
            conta=primeiro.conta,
            situacao=Lancamento.Situacao.PAGO,
            data_pagamento=data_final,
            observacoes=(
                f"Criado a partir de {len(grupo)} movimentos do extrato de "
                f"{grupo[0].data:%d/%m/%Y} a {data_final:%d/%m/%Y}." if len(grupo) > 1 else ""
            ),
            origem=Lancamento.Origem.EXTRATO,
        )
        salvar_lancamento(lancamento, actor)
        conciliar(grupo, lancamento, actor)
        criados.append(lancamento)
    return criados


@transaction.atomic
def ignorar_movimentos(movimentos, motivo, actor):
    agora = timezone.now()
    quantidade = (
        MovimentoBancario.objects.filter(pk__in=[m.pk for m in movimentos], situacao=MovimentoBancario.Situacao.PENDENTE)
        .update(
            situacao=MovimentoBancario.Situacao.IGNORADO,
            motivo_ignorado=(motivo or "Não é receita nem despesa")[:200],
            conciliado_por=actor,
            conciliado_em=agora,
        )
    )
    return quantidade


@transaction.atomic
def reabrir_movimento(movimento, actor):
    """Devolve o movimento para pendente e desfaz o efeito da conciliação no lançamento.

    Se o lançamento ficar sem nenhum movimento: o que foi criado a partir do extrato é
    excluído (existia só por causa dele); os demais voltam à situação, conta e datas que
    tinham antes de serem conciliados. Retorna uma frase com o que foi desfeito (ou "").
    """
    movimento = MovimentoBancario.objects.select_for_update().get(pk=movimento.pk)
    lancamento_id = movimento.lancamento_id
    movimento.situacao = MovimentoBancario.Situacao.PENDENTE
    movimento.lancamento = None
    movimento.motivo_ignorado = ""
    movimento.conciliado_por = None
    movimento.conciliado_em = None
    movimento.save()
    if not lancamento_id:
        return ""
    AlteracaoFinanceira.objects.create(
        lancamento_id_registrado=lancamento_id,
        acao=AlteracaoFinanceira.Acao.CONCILIACAO,
        usuario=actor,
        valores_anteriores={"movimentos": [movimento.pk]},
        valores_novos={},
    )
    lancamento = Lancamento.objects.select_for_update().filter(pk=lancamento_id).first()
    if lancamento is None or lancamento.movimentos.exists():
        return ""
    if lancamento.origem == Lancamento.Origem.EXTRATO and not lancamento.partes_separadas.exists():
        excluir_lancamento(lancamento, actor)
        return "O lançamento criado a partir deste movimento foi excluído."
    partes = list(lancamento.partes_separadas.select_for_update())
    if partes:
        # Sem movimentos, a separação perde o sentido: o valor volta inteiro ao original.
        lancamento.valor += sum((parte.valor for parte in partes), Decimal("0"))
        for parte in partes:
            excluir_lancamento(parte, actor)
    registro = (
        AlteracaoFinanceira.objects.filter(
            lancamento_id_registrado=lancamento.pk,
            acao=AlteracaoFinanceira.Acao.CONCILIACAO,
            valores_anteriores__has_key="estado_lancamento",
        )
        .order_by("-ocorrido_em", "-id")
        .first()
    )
    if registro is None and not partes:
        return ""
    if registro is not None:
        estado = registro.valores_anteriores["estado_lancamento"]
        lancamento.situacao = estado["situacao"]
        lancamento.conta_id = estado["conta_id"]
        lancamento.data_pagamento = date.fromisoformat(estado["data_pagamento"]) if estado["data_pagamento"] else None
        lancamento.vencimento = date.fromisoformat(estado["vencimento"]) if estado.get("vencimento") else None
    salvar_lancamento(lancamento, actor)
    return "O lançamento voltou ao que era antes da conciliação."


def auto_conciliar(conta, actor):
    """Concilia movimentos pendentes que têm exatamente um lançamento compatível."""
    usados = set()
    conciliados = 0
    pendentes = MovimentoBancario.objects.filter(conta=conta, situacao=MovimentoBancario.Situacao.PENDENTE).order_by(
        "data", "ordem"
    )
    for movimento in pendentes:
        candidatos = [c for c in sugestoes_para(movimento, limite=5) if c.pk not in usados]
        if len(candidatos) == 1:
            conciliar([movimento], candidatos[0], actor)
            usados.add(candidatos[0].pk)
            conciliados += 1
    return conciliados


# --- Folha ------------------------------------------------------------------------------------


@transaction.atomic
def gerar_folha(mes, actor, unidade_categoria=None):
    """Gera um lançamento pendente por colaborador ativo para o mês (sem duplicar)."""
    mes = mes.replace(day=1)
    fim_mes = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
    categoria, _ = Categoria.objects.get_or_create(nome="Folha de pagamento", tipo=Categoria.Tipo.DESPESA)
    parametros = ParametrosFolha.atual()
    criados, existentes = [], []
    for colaborador in Colaborador.objects.filter(ativo=True).select_related("unidade", "contato"):
        referencia = f"folha:{colaborador.pk}:{mes:%Y-%m}"
        if Lancamento.objects.filter(referencia=referencia).exists():
            existentes.append(colaborador)
            continue
        custo = colaborador.custo(parametros)
        contato = colaborador.contato or obter_contato(colaborador.nome, Contato.Tipo.COLABORADOR)
        if colaborador.contato_id is None and contato:
            colaborador.contato = contato
            colaborador.save(update_fields=["contato"])
        lancamento = Lancamento(
            tipo=Lancamento.Tipo.DESPESA,
            unidade=colaborador.unidade,
            categoria=categoria,
            data=fim_mes,
            descricao=f"Salário com encargos — {colaborador.nome} ({mes:%m/%Y})",
            valor=custo["total"],
            contato=contato,
            situacao=Lancamento.Situacao.PENDENTE,
            vencimento=fim_mes,
            observacoes=(
                f"Salário-base R$ {custo['salario']} + FGTS R$ {custo['fgts']} + 13º R$ {custo['decimo_terceiro']} "
                f"+ férias R$ {custo['ferias']} (fórmula da planilha FOPAG)."
            ),
            origem=Lancamento.Origem.FOLHA,
            referencia=referencia,
        )
        salvar_lancamento(lancamento, actor)
        criados.append(lancamento)
    return criados, existentes
