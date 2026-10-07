import calendar

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Acolhida,
    Acolhimento,
    HistoricoAlteracao,
    HistoricoInicial,
    MotivoSaidaUsado,
    Objetivo,
    ProjetoDeVida,
    RelatorioMensal,
    RelatorioVersao,
)


def _json_value(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _snapshot(instance):
    return {
        str(field.verbose_name): _json_value(getattr(instance, field.attname))
        for field in instance._meta.concrete_fields
        if field.name not in {"id", "criado_em", "atualizado_em"}
    }


def _person_for(instance):
    if isinstance(instance, Acolhida):
        return instance
    if isinstance(instance, Objetivo):
        return instance.projeto.acolhida
    return getattr(instance, "acolhida", None)


def _audit(actor, instance, before, after, acolhida=None):
    changed_before = {}
    changed_after = {}
    for key in before.keys() | after.keys():
        if before.get(key) != after.get(key):
            changed_before[key] = before.get(key)
            changed_after[key] = after.get(key)
    if not changed_after:
        return None
    person = acolhida or _person_for(instance)
    if not person:
        return None
    return HistoricoAlteracao.objects.create(
        acolhida=person,
        entidade=instance._meta.verbose_name.title(),
        entidade_id=instance.pk,
        usuario=actor,
        valores_anteriores=changed_before,
        valores_novos=changed_after,
    )


@transaction.atomic
def salvar_com_auditoria(instance, actor, *, acolhida=None):
    """Validate, save, and record the changed fields in the same transaction."""
    model = type(instance)
    before = _snapshot(model.objects.get(pk=instance.pk)) if instance.pk else {}
    instance.full_clean()
    instance.save()
    _audit(actor, instance, before, _snapshot(instance), acolhida=acolhida)
    return instance


@transaction.atomic
def abrir_acolhimento(acolhida, campos_entrada, campos_historico, actor):
    acolhida = Acolhida.objects.select_for_update().get(pk=acolhida.pk)
    if Acolhimento.objects.filter(acolhida=acolhida, data_saida__isnull=True).exists():
        raise ValidationError("Esta acolhida já tem um acolhimento aberto.")
    entrada = campos_entrada["data_entrada"]
    ultima_saida = (
        Acolhimento.objects.filter(acolhida=acolhida, data_saida__isnull=False)
        .order_by("-data_saida")
        .values_list("data_saida", flat=True)
        .first()
    )
    if ultima_saida and entrada < ultima_saida:
        raise ValidationError("A nova entrada não pode anteceder a saída do acolhimento anterior.")

    historico, criado = HistoricoInicial.objects.get_or_create(
        acolhida=acolhida,
        defaults={**campos_historico, "atualizado_por": actor},
    )
    if criado:
        historico.full_clean()
        historico.save()
        _audit(actor, historico, {}, _snapshot(historico), acolhida=acolhida)
    else:
        for field, value in campos_historico.items():
            setattr(historico, field, value)
        historico.atualizado_por = actor
        salvar_com_auditoria(historico, actor, acolhida=acolhida)

    episodio = Acolhimento(
        acolhida=acolhida,
        criado_por=actor,
        **campos_entrada,
    )
    salvar_com_auditoria(episodio, actor, acolhida=acolhida)
    _sincronizar_relatorios_da_acolhida(acolhida, actor)
    return episodio


@transaction.atomic
def corrigir_acolhimento(episodio, campos, actor):
    acolhida = Acolhida.objects.select_for_update().get(pk=episodio.acolhida_id)
    episodio = Acolhimento.objects.select_for_update().get(pk=episodio.pk)
    for field, value in campos.items():
        setattr(episodio, field, value)
    outros = Acolhimento.objects.filter(acolhida_id=episodio.acolhida_id).exclude(pk=episodio.pk)
    for outro in outros:
        if episodio.data_saida and episodio.data_saida <= outro.data_entrada:
            continue
        if outro.data_saida and outro.data_saida <= episodio.data_entrada:
            continue
        raise ValidationError("As datas deste acolhimento não podem se sobrepor a outro acolhimento.")
    salvar_com_auditoria(episodio, actor, acolhida=acolhida)
    _sincronizar_relatorios_da_acolhida(acolhida, actor)
    return episodio


@transaction.atomic
def registrar_saida(episodio, data_saida, observacoes, motivos, actor):
    acolhida = Acolhida.objects.select_for_update().get(pk=episodio.acolhida_id)
    episodio = Acolhimento.objects.select_for_update().get(pk=episodio.pk)
    if not episodio.aberto:
        raise ValidationError("Este acolhimento já foi encerrado.")
    motivos = list(motivos)
    if not motivos:
        raise ValidationError("Selecione pelo menos um motivo de saída.")
    if any(not motivo.ativo for motivo in motivos):
        raise ValidationError("Um dos motivos selecionados foi desativado. Atualize a página e tente novamente.")

    episodio.data_saida = data_saida
    episodio.observacoes_saida = observacoes
    episodio.full_clean()
    before = _snapshot(Acolhimento.objects.get(pk=episodio.pk))
    episodio.save()
    old_reasons = list(episodio.motivos_saida_registrados.values_list("descricao_registrada", flat=True))
    episodio.motivos_saida_registrados.all().delete()
    for motivo in motivos:
        MotivoSaidaUsado.objects.create(
            acolhimento=episodio,
            motivo=motivo,
            descricao_registrada=motivo.descricao,
        )
    after = _snapshot(episodio)
    before["Motivos de saída"] = old_reasons
    after["Motivos de saída"] = [motivo.descricao for motivo in motivos]
    _audit(actor, episodio, before, after, acolhida=acolhida)
    _sincronizar_relatorios_da_acolhida(acolhida, actor)
    return episodio


@transaction.atomic
def corrigir_saida(episodio, data_saida, observacoes, motivos, actor):
    """Corrige data, motivos e observações de uma saída já registrada, com auditoria."""
    acolhida = Acolhida.objects.select_for_update().get(pk=episodio.acolhida_id)
    episodio = Acolhimento.objects.select_for_update().get(pk=episodio.pk)
    if episodio.aberto:
        raise ValidationError("Este acolhimento ainda não tem saída registrada.")
    motivos = list(motivos)
    if not motivos:
        raise ValidationError("Selecione pelo menos um motivo de saída.")
    posterior = (
        Acolhimento.objects.filter(acolhida=acolhida, data_entrada__gt=episodio.data_entrada)
        .order_by("data_entrada")
        .values_list("data_entrada", flat=True)
        .first()
    )
    if posterior and data_saida > posterior:
        raise ValidationError("A saída não pode ser posterior à entrada do acolhimento seguinte.")

    before = _snapshot(episodio)
    before["Motivos de saída"] = sorted(episodio.motivos_saida_registrados.values_list("descricao_registrada", flat=True))
    atuais = {uso.motivo_id: uso for uso in episodio.motivos_saida_registrados.all()}
    episodio.data_saida = data_saida
    episodio.observacoes_saida = observacoes
    episodio.full_clean()
    episodio.save()
    novos_ids = {motivo.pk for motivo in motivos}
    for motivo_id, uso in atuais.items():
        if motivo_id not in novos_ids:
            uso.delete()
    for motivo in motivos:
        # Motivo mantido conserva o texto registrado na época; motivo novo copia o texto atual.
        if motivo.pk not in atuais:
            if not motivo.ativo:
                raise ValidationError("Um dos motivos selecionados foi desativado. Atualize a página e tente novamente.")
            MotivoSaidaUsado.objects.create(acolhimento=episodio, motivo=motivo, descricao_registrada=motivo.descricao)
    after = _snapshot(episodio)
    after["Motivos de saída"] = sorted(episodio.motivos_saida_registrados.values_list("descricao_registrada", flat=True))
    _audit(actor, episodio, before, after, acolhida=acolhida)
    _sincronizar_relatorios_da_acolhida(acolhida, actor)
    return episodio


@transaction.atomic
def desfazer_saida(episodio, actor):
    """Reabre o acolhimento mais recente quando a saída foi registrada por engano."""
    if not actor.is_superuser:
        raise PermissionDenied("Somente administradores podem desfazer uma saída.")
    acolhida = Acolhida.objects.select_for_update().get(pk=episodio.acolhida_id)
    episodio = Acolhimento.objects.select_for_update().get(pk=episodio.pk)
    if episodio.aberto:
        raise ValidationError("Este acolhimento já está aberto.")
    if Acolhimento.objects.filter(acolhida=acolhida).exclude(pk=episodio.pk).filter(
        Q(data_entrada__gt=episodio.data_entrada) | Q(data_saida__isnull=True)
    ).exists():
        raise ValidationError("Só é possível desfazer a saída do acolhimento mais recente, sem outro acolhimento aberto.")
    before = _snapshot(episodio)
    before["Motivos de saída"] = sorted(episodio.motivos_saida_registrados.values_list("descricao_registrada", flat=True))
    episodio.motivos_saida_registrados.all().delete()
    episodio.data_saida = None
    episodio.observacoes_saida = ""
    episodio.full_clean()
    episodio.save()
    after = _snapshot(episodio)
    after["Motivos de saída"] = []
    _audit(actor, episodio, before, after, acolhida=acolhida)
    _sincronizar_relatorios_da_acolhida(acolhida, actor)
    return episodio


@transaction.atomic
def atualizar_historico_inicial(acolhida, campos, actor):
    """Atualiza o histórico inicial (registro longitudinal, ADR 0002) com auditoria."""
    acolhida = Acolhida.objects.select_for_update().get(pk=acolhida.pk)
    historico = HistoricoInicial.objects.select_for_update().filter(acolhida=acolhida).first()
    if historico is None:
        historico = HistoricoInicial(acolhida=acolhida, atualizado_por=actor)
    for field, value in campos.items():
        setattr(historico, field, value)
    historico.atualizado_por = actor
    return salvar_com_auditoria(historico, actor, acolhida=acolhida)


@transaction.atomic
def obter_projeto(acolhida, actor):
    projeto, criado = ProjetoDeVida.objects.get_or_create(acolhida=acolhida)
    if criado:
        _audit(actor, projeto, {}, _snapshot(projeto), acolhida=acolhida)
    return projeto


@transaction.atomic
def adicionar_objetivo(projeto, descricao, actor):
    objetivo = Objetivo(projeto=projeto, descricao=descricao, criado_por=actor)
    objetivo.full_clean()
    objetivo.save()
    _audit(actor, objetivo, {}, _snapshot(objetivo), acolhida=projeto.acolhida)
    return objetivo


@transaction.atomic
def concluir_objetivo(objetivo, actor):
    objetivo = Objetivo.objects.select_for_update().select_related("projeto__acolhida").get(pk=objetivo.pk)
    if objetivo.concluido:
        return objetivo
    before = _snapshot(objetivo)
    objetivo.concluido = True
    objetivo.concluido_em = timezone.now()
    objetivo.concluido_por = actor
    objetivo.full_clean()
    objetivo.save()
    _audit(actor, objetivo, before, _snapshot(objetivo), acolhida=objetivo.projeto.acolhida)
    return objetivo


@transaction.atomic
def concluir_projeto(projeto, actor):
    if not actor.is_superuser:
        raise PermissionDenied("Somente administradores podem marcar o projeto como completo.")
    projeto = ProjetoDeVida.objects.select_for_update().get(pk=projeto.pk)
    if projeto.status == ProjetoDeVida.Status.COMPLETO:
        return projeto
    projeto.status = ProjetoDeVida.Status.COMPLETO
    projeto.concluido_em = timezone.now()
    projeto.concluido_por = actor
    salvar_com_auditoria(projeto, actor)
    return projeto


def _dados_relatorio(relatorio):
    return {
        "Mês de referência": relatorio.mes.isoformat(),
        "Acolhimento": relatorio.acolhimento_id,
        "Acompanhamento realizado": relatorio.acompanhamento_realizado,
        "Encaminhamentos": relatorio.encaminhamentos,
        "Resumo": relatorio.resumo,
    }


def acolhimento_do_mes(acolhida, mes):
    primeiro_dia = mes.replace(day=1)
    ultimo_dia = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
    return (
        Acolhimento.objects.filter(acolhida=acolhida, data_entrada__lte=ultimo_dia)
        .filter(Q(data_saida__isnull=True) | Q(data_saida__gte=primeiro_dia))
        .order_by("-data_entrada", "-id")
        .first()
    )


def _sincronizar_relatorios_da_acolhida(acolhida, actor):
    episodios = list(Acolhimento.objects.filter(acolhida=acolhida).order_by("-data_entrada", "-id"))
    relatorios = RelatorioMensal.objects.select_for_update().filter(acolhida=acolhida).order_by("mes")
    for relatorio in relatorios:
        primeiro_dia = relatorio.mes.replace(day=1)
        ultimo_dia = relatorio.mes.replace(day=calendar.monthrange(relatorio.mes.year, relatorio.mes.month)[1])
        ativo_no_mes = next(
            (
                episodio
                for episodio in episodios
                if episodio.data_entrada <= ultimo_dia
                and (episodio.data_saida is None or episodio.data_saida >= primeiro_dia)
            ),
            None,
        )
        if relatorio.acolhimento_id == (ativo_no_mes.pk if ativo_no_mes else None):
            continue

        before_data = _dados_relatorio(relatorio)
        before = _snapshot(relatorio)
        relatorio.acolhimento = ativo_no_mes
        relatorio.atualizado_por = actor
        relatorio.versao += 1
        after_data = _dados_relatorio(relatorio)
        RelatorioVersao.objects.create(
            relatorio=relatorio,
            numero=relatorio.versao,
            alterado_por=actor,
            valores_anteriores=before_data,
            valores_novos=after_data,
        )
        relatorio.full_clean()
        relatorio.save()
        _audit(actor, relatorio, before, _snapshot(relatorio), acolhida=acolhida)


@transaction.atomic
def criar_relatorio(acolhida, mes, campos, actor):
    acolhida = Acolhida.objects.select_for_update().get(pk=acolhida.pk)
    relatorio = RelatorioMensal(
        acolhida=acolhida,
        acolhimento=acolhimento_do_mes(acolhida, mes),
        mes=mes,
        criado_por=actor,
        atualizado_por=actor,
        **campos,
    )
    salvar_com_auditoria(relatorio, actor, acolhida=acolhida)
    return relatorio


@transaction.atomic
def corrigir_relatorio(relatorio, mes, campos, actor):
    Acolhida.objects.select_for_update().get(pk=relatorio.acolhida_id)
    relatorio = RelatorioMensal.objects.select_for_update().select_related("acolhida").get(pk=relatorio.pk)
    before_data = _dados_relatorio(relatorio)
    before = _snapshot(relatorio)
    relatorio.mes = mes
    relatorio.acolhimento = acolhimento_do_mes(relatorio.acolhida, mes)
    relatorio.acompanhamento_realizado = campos["acompanhamento_realizado"]
    relatorio.encaminhamentos = campos["encaminhamentos"]
    relatorio.resumo = campos["resumo"]
    relatorio.atualizado_por = actor
    after_data = _dados_relatorio(relatorio)
    if before_data != after_data:
        next_version = relatorio.versao + 1
        RelatorioVersao.objects.create(
            relatorio=relatorio,
            numero=next_version,
            alterado_por=actor,
            valores_anteriores=before_data,
            valores_novos=after_data,
        )
        relatorio.versao = next_version
    relatorio.full_clean()
    relatorio.save()
    _audit(actor, relatorio, before, _snapshot(relatorio), acolhida=relatorio.acolhida)
    return relatorio
