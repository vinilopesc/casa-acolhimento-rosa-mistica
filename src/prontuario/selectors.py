"""Consultas de leitura do prontuário: pendências, indicadores e trajetória."""

import calendar
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from .models import Acolhida, Acolhimento, MotivoSaidaUsado, ProjetoDeVida, RelatorioMensal

MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
NAO_INFORMADO = "Não informado"


def hoje():
    return timezone.localdate()


def primeiro_dia(data):
    return data.replace(day=1)


def ultimo_dia(data):
    return data.replace(day=calendar.monthrange(data.year, data.month)[1])


def somar_meses(data, meses):
    indice = data.year * 12 + (data.month - 1) + meses
    return date(indice // 12, indice % 12 + 1, 1)


# --- Pendências -------------------------------------------------------------------


def acolhidas_sem_relatorio_do_mes(mes=None):
    mes = primeiro_dia(mes or hoje())
    return Acolhida.objects.acolhidas_agora().exclude(relatorios__mes=mes)


def pendencias():
    agora = hoje()
    mes = primeiro_dia(agora)
    abertos = Acolhimento.objects.filter(data_saida__isnull=True).select_related("acolhida")
    sem_relatorio = list(acolhidas_sem_relatorio_do_mes(mes).order_by("nome_completo"))
    documentacao = list(
        abertos.filter(
            situacao_documentacao__in=[
                Acolhimento.SituacaoDocumentacao.PARCIAL,
                Acolhimento.SituacaoDocumentacao.AUSENTE,
            ]
        ).order_by("acolhida__nome_completo")
    )
    com_objetivos = ProjetoDeVida.objects.filter(objetivos__isnull=False).values("acolhida_id")
    sem_projeto = list(
        Acolhida.objects.acolhidas_agora().exclude(pk__in=com_objetivos).order_by("nome_completo")
    )
    aniversariantes = [
        acolhida
        for acolhida in Acolhida.objects.acolhidas_agora().filter(data_nascimento__month=agora.month)
        .order_by("data_nascimento__day")
    ]
    return {
        "mes": mes,
        "sem_relatorio": sem_relatorio,
        "documentacao": documentacao,
        "sem_projeto": sem_projeto,
        "aniversariantes": aniversariantes,
        "total": len(sem_relatorio) + len(documentacao) + len(sem_projeto),
    }


# --- Painel --------------------------------------------------------------------------


def presentes_hoje():
    """Acolhidas com acolhimento aberto, com marcação de pendência do relatório do mês."""
    mes = primeiro_dia(hoje())
    abertos = (
        Acolhimento.objects.filter(data_saida__isnull=True)
        .select_related("acolhida")
        .annotate(relatorio_mes=Count("acolhida__relatorios", filter=Q(acolhida__relatorios__mes=mes)))
        .order_by("data_entrada", "id")
    )
    limite_novas = hoje() - timedelta(days=15)
    return [
        {
            "acolhida": episodio.acolhida,
            "acolhimento": episodio,
            "nova": episodio.data_entrada >= limite_novas,
            "pendente": episodio.relatorio_mes == 0,
        }
        for episodio in abertos
    ]


def serie_mensal(meses=12, acolhida=None, fim=None):
    """Entradas e saídas por mês (acolhimentos) e acolhidas presentes no fim de cada mês."""
    fim = primeiro_dia(fim or hoje())
    inicio = somar_meses(fim, -(meses - 1))
    episodios = Acolhimento.objects.all()
    if acolhida:
        episodios = episodios.filter(acolhida=acolhida)
    episodios = list(episodios.values("acolhida_id", "data_entrada", "data_saida"))
    pontos = []
    for i in range(meses):
        mes = somar_meses(inicio, i)
        fim_mes = ultimo_dia(mes)
        entradas = sum(1 for e in episodios if mes <= e["data_entrada"] <= fim_mes)
        saidas = sum(1 for e in episodios if e["data_saida"] and mes <= e["data_saida"] <= fim_mes)
        referencia = min(fim_mes, hoje())
        presentes = len(
            {
                e["acolhida_id"]
                for e in episodios
                if e["data_entrada"] <= referencia and (e["data_saida"] is None or e["data_saida"] > referencia)
            }
        )
        pontos.append(
            {
                "mes": mes,
                "rotulo": f"{MESES_CURTOS[mes.month - 1]}",
                "rotulo_ano": f"{MESES_CURTOS[mes.month - 1]}/{mes:%y}",
                "entradas": entradas,
                "saidas": saidas,
                "presentes": presentes,
            }
        )
    maximo = max([max(p["entradas"], p["saidas"]) for p in pontos] + [1])
    maximo_presentes = max([p["presentes"] for p in pontos] + [1])
    for p in pontos:
        p["altura_entradas"] = round(p["entradas"] / maximo * 100, 1)
        p["altura_saidas"] = round(p["saidas"] / maximo * 100, 1)
        p["altura_presentes"] = round(p["presentes"] / maximo_presentes * 100, 1)
    return pontos


# --- Indicadores ------------------------------------------------------------------------


def _normalizar(texto):
    texto = " ".join(str(texto or "").split())
    if not texto:
        return ""
    return texto[0].upper() + texto[1:]


def _chave(texto):
    sem_acentos = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sem_acentos if not unicodedata.combining(c))


@dataclass
class Distribuicao:
    titulo: str
    unidade: str
    itens: list = field(default_factory=list)
    total: int = 0

    @classmethod
    def de_valores(cls, titulo, unidade, valores, ordem=None, limite=None):
        rotulos = {}
        contagem = Counter()
        for valor in valores:
            texto = _normalizar(valor) or NAO_INFORMADO
            chave = _chave(texto)
            rotulos.setdefault(chave, texto)
            contagem[chave] += 1
        if ordem:
            chaves_ordem = [_chave(o) for o in ordem]
            pares = [(k, contagem[k]) for k in chaves_ordem if contagem.get(k)]
            pares += sorted(
                ((k, v) for k, v in contagem.items() if k not in chaves_ordem), key=lambda kv: (-kv[1], kv[0])
            )
        else:
            pares = sorted(contagem.items(), key=lambda kv: (kv[0] == _chave(NAO_INFORMADO), -kv[1], kv[0]))
        if limite and len(pares) > limite:
            outros = sum(v for _, v in pares[limite:])
            pares = pares[:limite] + [("__outros__", outros)]
            rotulos["__outros__"] = "Outros"
        total = sum(contagem.values())
        maximo = max([v for _, v in pares] + [1])
        itens = [
            {
                "rotulo": rotulos[k],
                "quantidade": v,
                "percentual": round(v / total * 100, 1) if total else 0,
                "largura": round(v / maximo * 100, 1),
            }
            for k, v in pares
        ]
        return cls(titulo=titulo, unidade=unidade, itens=itens, total=total)


FAIXAS_ETARIAS = ["Até 17 anos", "18 a 24 anos", "25 a 34 anos", "35 a 44 anos", "45 a 59 anos", "60 anos ou mais"]


def faixa_etaria(idade):
    if idade is None:
        return NAO_INFORMADO
    if idade < 18:
        return FAIXAS_ETARIAS[0]
    if idade < 25:
        return FAIXAS_ETARIAS[1]
    if idade < 35:
        return FAIXAS_ETARIAS[2]
    if idade < 45:
        return FAIXAS_ETARIAS[3]
    if idade < 60:
        return FAIXAS_ETARIAS[4]
    return FAIXAS_ETARIAS[5]


def faixa_filhos(filhos):
    if filhos is None:
        return NAO_INFORMADO
    if filhos == 0:
        return "Sem filhos"
    if filhos == 1:
        return "1 filho(a)"
    if filhos == 2:
        return "2 filhos(as)"
    return "3 ou mais filhos(as)"


ESCOLARIDADES = [
    "Não alfabetizada",
    "Fundamental incompleto",
    "Fundamental completo",
    "Médio incompleto",
    "Médio completo",
    "Superior incompleto",
    "Superior completo",
    "Pós-graduação",
]
ESTADOS_CIVIS = ["Solteira", "Casada", "União estável", "Separada", "Divorciada", "Viúva"]
FORMAS_ENCAMINHAMENTO = [
    "Demanda espontânea",
    "CRAS",
    "CREAS",
    "Centro POP",
    "Abordagem social",
    "Saúde (UBS, CAPS ou hospital)",
    "Conselho Tutelar",
    "Delegacia da Mulher",
    "Sistema de Justiça",
    "Igreja ou comunidade",
    "Família",
]


def indicadores(inicio, fim, acolhida=None):
    """Indicadores calculados automaticamente a partir dos registros.

    Cada indicador informa a unidade: acolhidas (pessoas) ou acolhimentos (passagens).
    """
    episodios = Acolhimento.objects.select_related("acolhida")
    if acolhida:
        episodios = episodios.filter(acolhida=acolhida)
    abertos = episodios.filter(data_saida__isnull=True)
    entradas = episodios.filter(data_entrada__range=(inicio, fim))
    saidas = episodios.filter(data_saida__range=(inicio, fim))
    no_periodo = episodios.filter(data_entrada__lte=fim).filter(Q(data_saida__isnull=True) | Q(data_saida__gte=inicio))

    # Retorno: entrada que não é a primeira passagem da acolhida.
    primeiras = {}
    for acolhida_id, data_entrada, pk in Acolhimento.objects.order_by("data_entrada", "id").values_list(
        "acolhida_id", "data_entrada", "pk"
    ):
        primeiras.setdefault(acolhida_id, pk)
    lista_entradas = list(entradas.values_list("pk", "acolhida_id"))
    retornos = sum(1 for pk, acolhida_id in lista_entradas if primeiras.get(acolhida_id) != pk)

    duracoes = [(e.data_saida - e.data_entrada).days for e in saidas]
    permanencia_media = round(sum(duracoes) / len(duracoes)) if duracoes else None

    pendentes_doc = abertos.filter(
        situacao_documentacao__in=[Acolhimento.SituacaoDocumentacao.PARCIAL, Acolhimento.SituacaoDocumentacao.AUSENTE]
    ).count()
    relatorios_periodo = RelatorioMensal.objects.filter(mes__gte=primeiro_dia(inicio), mes__lte=fim)
    if acolhida:
        relatorios_periodo = relatorios_periodo.filter(acolhida=acolhida)

    atendidas_ids = set(no_periodo.values_list("acolhida_id", flat=True))
    atendidas = list(Acolhida.objects.filter(pk__in=atendidas_ids))
    episodios_periodo = list(no_periodo)

    total_acolhidas = Acolhida.objects.filter(acolhimentos__isnull=False).distinct().count()
    com_retorno = (
        Acolhida.objects.annotate(n=Count("acolhimentos")).filter(n__gt=1).count() if not acolhida else None
    )

    numeros = [
        {"rotulo": "Acolhidas na Casa hoje", "valor": abertos.values("acolhida_id").distinct().count(),
         "unidade": "acolhidas", "icone": "house", "contexto": "Com acolhimento aberto"},
        {"rotulo": "Atendidas no período", "valor": len(atendidas_ids), "unidade": "acolhidas", "icone": "users",
         "contexto": "Estiveram na Casa em algum dia do período"},
        {"rotulo": "Entradas no período", "valor": len(lista_entradas), "unidade": "acolhimentos",
         "icone": "door-open", "contexto": f"{retornos} retorno(s) de acolhidas já conhecidas"},
        {"rotulo": "Saídas no período", "valor": saidas.count(), "unidade": "acolhimentos", "icone": "door-closed",
         "contexto": "Acolhimentos encerrados"},
        {"rotulo": "Permanência média", "valor": permanencia_media, "unidade": "dias", "icone": "hourglass",
         "contexto": "Dos acolhimentos encerrados no período", "sufixo": " dias"},
        {"rotulo": "Documentação pendente", "valor": pendentes_doc, "unidade": "acolhimentos",
         "icone": "id-card", "contexto": "Abertos com documentação parcial ou ausente", "alerta": pendentes_doc > 0},
        {"rotulo": "Relatórios mensais", "valor": relatorios_periodo.count(), "unidade": "relatórios",
         "icone": "notebook-pen", "contexto": "Registrados nos meses do período"},
    ]
    if com_retorno is not None:
        taxa = round(com_retorno / total_acolhidas * 100, 1) if total_acolhidas else 0
        numeros.append(
            {"rotulo": "Acolhidas com retorno", "valor": com_retorno, "unidade": "acolhidas", "icone": "rotate-ccw",
             "contexto": f"{str(taxa).replace('.', ',')}% de todas as acolhidas já cadastradas"}
        )

    motivos = MotivoSaidaUsado.objects.filter(acolhimento__in=saidas).values_list("descricao_registrada", flat=True)

    perfil = [
        Distribuicao.de_valores("Faixa etária", "acolhidas", [faixa_etaria(a.idade) for a in atendidas],
                                ordem=FAIXAS_ETARIAS),
        Distribuicao.de_valores("Escolaridade", "acolhidas", [a.escolaridade for a in atendidas], ordem=ESCOLARIDADES),
        Distribuicao.de_valores("Estado civil", "acolhidas", [a.estado_civil for a in atendidas], ordem=ESTADOS_CIVIS),
        Distribuicao.de_valores("Filhos", "acolhidas", [faixa_filhos(a.filhos) for a in atendidas],
                                ordem=["Sem filhos", "1 filho(a)", "2 filhos(as)", "3 ou mais filhos(as)"]),
        Distribuicao.de_valores("Benefício social", "acolhimentos",
                                [e.beneficio_social for e in episodios_periodo], limite=6),
        Distribuicao.de_valores("Forma de encaminhamento", "acolhimentos",
                                [e.forma_encaminhamento for e in episodios_periodo], ordem=FORMAS_ENCAMINHAMENTO,
                                limite=8),
        Distribuicao.de_valores("Órgão ou serviço encaminhador", "acolhimentos",
                                [e.servico_encaminhador for e in episodios_periodo], limite=8),
        Distribuicao.de_valores("Documentação disponível", "acolhimentos",
                                [e.get_situacao_documentacao_display() if e.situacao_documentacao else ""
                                 for e in episodios_periodo],
                                ordem=["Completa", "Parcial", "Ausente"]),
    ]
    return {
        "numeros": numeros,
        "perfil": perfil,
        "motivos_saida": Distribuicao.de_valores("Motivos de saída", "registros de motivo", list(motivos)),
        "total_acolhidas": total_acolhidas,
    }


# --- Trajetória (o fio) ---------------------------------------------------------------------


def trajetoria(acolhimentos):
    """Posições do fio da trajetória: cada acolhimento é um trecho entre entrada e saída."""
    episodios = sorted(acolhimentos, key=lambda e: (e.data_entrada, e.pk))
    if not episodios:
        return None
    agora = hoje()
    inicio = episodios[0].data_entrada
    fim = max([e.data_saida or agora for e in episodios] + [agora if any(e.aberto for e in episodios) else inicio])
    # Garante uma janela mínima para que passagens curtas fiquem visíveis.
    if (fim - inicio).days < 60:
        inicio = fim - timedelta(days=60)
    total = max((fim - inicio).days, 1)

    def posicao(data):
        return round((data - inicio).days / total * 100, 2)

    trechos = []
    for numero, episodio in enumerate(episodios, start=1):
        fim_trecho = episodio.data_saida or agora
        esquerda = posicao(episodio.data_entrada)
        largura = max(posicao(fim_trecho) - esquerda, 0.8)
        trechos.append(
            {
                "episodio": episodio,
                "numero": numero,
                "esquerda": esquerda,
                "largura": largura,
                "direita": min(esquerda + largura, 100),
                "aberto": episodio.aberto,
                "dias": episodio.dias,
            }
        )
    meio = inicio + timedelta(days=total // 2)
    return {
        "trechos": trechos,
        "escala": [inicio, meio, fim],
        "total_dias": sum(e.dias for e in episodios),
        "passagens": len(episodios),
    }


def prontuario_contexto(acolhida):
    """Dados do prontuário com as consultas relacionadas já carregadas."""
    acolhimentos = list(
        acolhida.acolhimentos.select_related("criado_por").prefetch_related(
            Prefetch("motivos_saida_registrados", queryset=MotivoSaidaUsado.objects.order_by("descricao_registrada"))
        )
    )
    try:
        projeto = acolhida.projeto_de_vida
    except ProjetoDeVida.DoesNotExist:
        projeto = None
    objetivos = list(projeto.objetivos.select_related("criado_por", "concluido_por")) if projeto else []
    return {
        "acolhimentos": acolhimentos,
        "acolhimento_aberto": next((e for e in acolhimentos if e.aberto), None),
        "projeto": projeto,
        "objetivos": objetivos,
        "objetivos_concluidos": sum(1 for o in objetivos if o.concluido),
        "trajetoria": trajetoria(acolhimentos),
    }


def relatorio_do_mes(acolhida, mes=None):
    return RelatorioMensal.objects.filter(acolhida=acolhida, mes=primeiro_dia(mes or hoje())).first()

