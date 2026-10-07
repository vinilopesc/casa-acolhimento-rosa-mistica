from datetime import date
from decimal import Decimal, InvalidOperation

from django import template
from django.templatetags.static import static
from django.utils.html import format_html

register = template.Library()

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]
MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


@register.simple_tag
def icon(nome, classe="", titulo=""):
    """Ícone do sprite Lucide servido localmente."""
    rotulo = format_html(' role="img" aria-label="{}"', titulo) if titulo else format_html(' aria-hidden="true"')
    return format_html(
        '<svg class="icon {}"{} focusable="false"><use href="{}#{}"></use></svg>',
        classe,
        rotulo,
        static("core/img/icons.svg"),
        nome,
    )


def _decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _milhar(inteiro):
    return f"{inteiro:,}".replace(",", ".")


@register.filter
def brl(value, sinal=""):
    """Formata valor monetário: R$ 1.234,56. Com `sinal`, mostra + em positivos."""
    numero = _decimal(value)
    if numero is None:
        return "—"
    numero = numero.quantize(Decimal("0.01"))
    inteiro, centavos = f"{abs(numero):.2f}".split(".")
    texto = f"R$ {_milhar(int(inteiro))},{centavos}"
    if numero < 0:
        return f"−{texto}"
    if sinal and numero > 0:
        return f"+{texto}"
    return texto


@register.filter
def numero(value, casas=0):
    valor = _decimal(value)
    if valor is None:
        return "—"
    casas = int(casas)
    texto = f"{abs(valor):.{casas}f}"
    if casas:
        inteiro, fracao = texto.split(".")
        texto = f"{_milhar(int(inteiro))},{fracao}"
    else:
        texto = _milhar(int(texto))
    return f"−{texto}" if valor < 0 else texto


@register.filter
def sub(value, outro):
    a, b = _decimal(value), _decimal(outro)
    if a is None or b is None:
        return None
    return a - b


@register.filter
def pct(value, casas=0):
    valor = _decimal(value)
    if valor is None:
        return "—"
    return f"{numero(valor, casas)}%"


@register.filter
def tom(value):
    """Classe de cor para valores: positivo, negativo ou neutro."""
    valor = _decimal(value)
    if not valor:
        return "valor-neutro"
    return "valor-positivo" if valor > 0 else "valor-negativo"


@register.filter
def mes_ano(value, formato="longo"):
    if not isinstance(value, date):
        return "—"
    if formato == "curto":
        return f"{MESES_CURTOS[value.month - 1]}/{value:%y}"
    return f"{MESES[value.month - 1]} de {value.year}"


@register.filter
def mes_nome(numero_mes):
    try:
        return MESES[int(numero_mes) - 1]
    except (ValueError, TypeError, IndexError):
        return ""


@register.filter
def iniciais(texto):
    partes = [parte for parte in str(texto or "").split() if parte[:1].isalpha()]
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


@register.filter
def get_item(mapping, chave):
    if hasattr(mapping, "get"):
        return mapping.get(chave)
    return None


@register.filter
def id_publico(pk):
    """Identificador de cadastro exibido para diferenciar homônimos (#0042)."""
    try:
        return f"#{int(pk):04d}"
    except (TypeError, ValueError):
        return ""


@register.simple_tag(takes_context=True)
def nav_ativo(context, *prefixos):
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    if not match:
        return ""
    nome = match.view_name or ""
    return "is-active" if any(nome == p or nome.startswith(p + "_") or nome.startswith(p + ".") for p in prefixos) else ""


@register.inclusion_tag("core/components/field.html")
def field(campo, largo=False, dica="", classe=""):
    tipo = getattr(campo, "widget_type", "") if campo is not None else ""
    return {
        "f": campo,
        "largo": largo,
        "dica": dica,
        "classe": classe,
        "tipo": tipo,
        "checkbox": tipo == "checkbox",
        "multipla": tipo in {"checkboxselectmultiple", "radioselect"},
    }


@register.inclusion_tag("core/components/form_errors.html")
def form_errors(form):
    return {"form": form}
