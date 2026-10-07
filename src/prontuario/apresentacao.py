"""Apresentação legível do histórico de alterações (valores anterior e novo)."""

from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.utils import timezone

ICONES_ENTIDADE = {
    "acolhida": "user-round",
    "acolhimento": "door-open",
    "histórico inicial": "file-text",
    "projeto de vida": "target",
    "objetivo": "flag",
    "relatório mensal": "notebook-pen",
}
CAMPOS_USUARIO = {"atualizado por", "criado por", "concluído por", "alterado por"}
CAMPOS_OCULTOS = {"acolhida", "projeto"}
ROTULOS = {
    "status": {"rascunho": "Rascunho", "completo": "Completo"},
    "documentação disponível": {"completa": "Completa", "parcial": "Parcial", "ausente": "Ausente", "": "Não informada"},
}


def entidade_legivel(nome):
    texto = (nome or "").strip()
    return texto[:1].upper() + texto[1:].lower() if texto else ""


def _formatar(campo, valor, usuarios):
    if valor is None or valor == "":
        if campo in ROTULOS and "" in ROTULOS[campo]:
            return ROTULOS[campo][""]
        return "—"
    if campo in CAMPOS_USUARIO and isinstance(valor, int):
        return usuarios.get(valor, f"Usuário {valor}")
    if campo in ROTULOS and valor in ROTULOS[campo]:
        return ROTULOS[campo][valor]
    if campo == "acolhimento" and isinstance(valor, int):
        return f"Acolhimento #{valor}"
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, list):
        return ", ".join(str(item) for item in valor) or "—"
    if isinstance(valor, str):
        try:
            if len(valor) == 10:
                return date.fromisoformat(valor).strftime("%d/%m/%Y")
            if len(valor) > 18 and valor[10] == "T":
                momento = datetime.fromisoformat(valor)
                if timezone.is_aware(momento):
                    momento = timezone.localtime(momento)
                return momento.strftime("%d/%m/%Y %H:%M")
        except ValueError:
            pass
    return str(valor)


def diferencas(alteracoes):
    """Anota cada alteração com `linhas` (campo, antes, depois), `icone` e `titulo`."""
    alteracoes = list(alteracoes)
    ids = set()
    for item in alteracoes:
        for valores in (item.valores_anteriores, item.valores_novos):
            for campo, valor in (valores or {}).items():
                if campo.lower() in CAMPOS_USUARIO and isinstance(valor, int):
                    ids.add(valor)
    Usuario = get_user_model()
    usuarios = {u.pk: u.nome_exibicao for u in Usuario.objects.filter(pk__in=ids)}
    primeiros = _primeiros_registros(alteracoes)
    for item in alteracoes:
        antes = item.valores_anteriores or {}
        depois = item.valores_novos or {}
        # Criação: primeiro registro da entidade, sem nenhum valor anterior preenchido.
        criacao = item.pk in primeiros and all(valor in (None, "", []) for valor in antes.values())
        linhas = []
        for campo in list(dict.fromkeys(list(depois.keys()) + list(antes.keys()))):
            chave = campo.lower()
            if chave in CAMPOS_OCULTOS:
                continue
            if criacao and depois.get(campo) in (None, "", []):
                continue
            linhas.append(
                {
                    "campo": campo[:1].upper() + campo[1:],
                    "antes": _formatar(chave, antes.get(campo), usuarios),
                    "depois": _formatar(chave, depois.get(campo), usuarios),
                }
            )
        nome = entidade_legivel(item.entidade)
        item.titulo = nome
        item.icone = ICONES_ENTIDADE.get(nome.lower(), "history")
        item.criacao = criacao
        item.linhas = linhas
    return alteracoes


def _primeiros_registros(alteracoes):
    """IDs do primeiro registro de cada entidade (entidade, id) presente na lista."""
    from django.db.models import Min

    from .models import HistoricoAlteracao

    chaves = {(item.entidade, item.entidade_id) for item in alteracoes}
    if not chaves:
        return set()
    acolhidas = {item.acolhida_id for item in alteracoes}
    consulta = (
        HistoricoAlteracao.objects.filter(acolhida_id__in=acolhidas)
        .values("entidade", "entidade_id")
        .annotate(primeiro=Min("id"))
    )
    return {linha["primeiro"] for linha in consulta if (linha["entidade"], linha["entidade_id"]) in chaves}
