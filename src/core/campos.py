"""Campos e widgets de formulário compartilhados."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms


class DataInput(forms.DateInput):
    """<input type="date"> sempre no formato ISO, que é o único aceito pelo navegador."""

    input_type = "date"

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format="%Y-%m-%d")


class MesInput(forms.DateInput):
    input_type = "month"

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format="%Y-%m")


class AreaTexto(forms.Textarea):
    def __init__(self, linhas=4, attrs=None):
        base = {"rows": linhas, "data-auto-altura": ""}
        base.update(attrs or {})
        super().__init__(attrs=base)


class ValorField(forms.DecimalField):
    """Valor em reais aceitando "1.234,56", "1234,56", "1234.56" ou "R$ 1.234,56"."""

    widget = forms.TextInput

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_digits", 12)
        kwargs.setdefault("decimal_places", 2)
        kwargs.setdefault("min_value", Decimal("0.01"))
        super().__init__(*args, **kwargs)

    def widget_attrs(self, widget):
        attrs = super().widget_attrs(widget)
        attrs.update({"inputmode": "decimal", "data-mascara": "valor", "autocomplete": "off", "placeholder": "0,00"})
        attrs.pop("step", None)
        return attrs

    def prepare_value(self, value):
        if isinstance(value, Decimal):
            # Sinal tratado à parte: int("-0") perderia o menos de valores entre -1 e 0.
            sinal = "-" if value < 0 else ""
            inteiro, centavos = f"{abs(value):.2f}".split(".")
            return sinal + f"{int(inteiro):,}".replace(",", ".") + f",{centavos}"
        return value

    def to_python(self, value):
        if value in self.empty_values:
            return None
        texto = str(value).strip().replace("R$", "").replace(" ", "").replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        try:
            return super().to_python(Decimal(texto))
        except (InvalidOperation, ValueError):
            raise forms.ValidationError("Informe um valor válido, por exemplo 1.234,56.", code="invalid")


def apenas_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def cpf_valido(cpf):
    digitos = apenas_digitos(cpf)
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False
    for posicao in (9, 10):
        soma = sum(int(digitos[i]) * (posicao + 1 - i) for i in range(posicao))
        verificador = (soma * 10) % 11 % 10
        if verificador != int(digitos[posicao]):
            return False
    return True


def formatar_cpf(cpf):
    d = apenas_digitos(cpf)
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if len(d) == 11 else cpf


def formatar_documento(documento):
    """Formata CPF (11 dígitos) ou CNPJ (14 dígitos); mantém o texto original nos demais casos."""
    d = apenas_digitos(documento)
    if len(d) == 11:
        return formatar_cpf(d)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return (documento or "").strip()


ANO_MINIMO = 1900
ANO_MAXIMO = 2100


def data_iso(texto):
    """Data AAAA-MM-DD de parâmetros de URL, recusando anos fora de uma faixa plausível.

    Um campo de data com envio automático pode mandar "0001-03-15" enquanto a pessoa
    digita o ano; aceitar isso quebraria os cálculos de séries mensais.
    """
    data = date.fromisoformat(texto)
    if not ANO_MINIMO <= data.year <= ANO_MAXIMO:
        raise ValueError("ano fora da faixa aceita")
    return data
