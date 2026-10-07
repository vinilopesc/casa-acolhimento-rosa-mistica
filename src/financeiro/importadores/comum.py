import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


class ArquivoInvalido(Exception):
    """O arquivo não está no formato esperado; a mensagem é exibida para a equipe."""


# Um .xlsx é um ZIP: um arquivo pequeno pode descompactar em gigabytes ("zip bomb").
LIMITE_XLSX_DESCOMPACTADO = 60 * 1024 * 1024
LIMITE_XLSX_ARQUIVOS_INTERNOS = 500


def verificar_xlsx(conteudo):
    """Recusa planilhas cujo conteúdo descompactado seja grande demais, antes de abri-las."""
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as pacote:
            itens = pacote.infolist()
    except zipfile.BadZipFile as erro:
        raise ArquivoInvalido("O arquivo não é uma planilha .xlsx válida.") from erro
    if len(itens) > LIMITE_XLSX_ARQUIVOS_INTERNOS or sum(i.file_size for i in itens) > LIMITE_XLSX_DESCOMPACTADO:
        raise ArquivoInvalido("A planilha é grande demais para importar. Envie apenas o período desejado.")


@dataclass
class MovimentoLido:
    data: date
    historico: str
    valor: Decimal
    forma: str = ""
    contraparte: str = ""
    documento_contraparte: str = ""
    remetente: str = ""
    documento: str = ""
    observacao: str = ""
    identificador: str = ""


@dataclass
class ExtratoLido:
    formato: str
    movimentos: list = field(default_factory=list)
    saldo_anterior: Decimal | None = None
    saldo_final_informado: Decimal | None = None
    periodo_inicio: date | None = None
    periodo_fim: date | None = None
    conta_descricao: str = ""


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", texto).strip().lower()


def texto(valor):
    if valor is None:
        return ""
    return " ".join(str(valor).split())


def para_decimal(valor):
    if valor in (None, ""):
        return None
    if isinstance(valor, (int, float, Decimal)):
        return Decimal(str(valor)).quantize(Decimal("0.01"))
    bruto = str(valor).strip().replace("R$", "").replace(" ", "").replace(" ", "")
    if not bruto or bruto.startswith("="):
        return None
    negativo = bruto.endswith("D") or bruto.startswith("-") or (bruto.startswith("(") and bruto.endswith(")"))
    bruto = bruto.strip("()-CD")
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        numero = Decimal(bruto).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return -numero if negativo else numero


def para_data(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    bruto = texto(valor)
    for formato in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(bruto, formato).date()
        except ValueError:
            continue
    return None


def gerar_identificadores(movimentos, prefixo):
    """Identificador estável: o mesmo arquivo reimportado gera os mesmos identificadores.

    Movimentos idênticos no mesmo dia (dois PIX de mesmo valor da mesma pessoa) são
    diferenciados pela ordem de ocorrência dentro do arquivo.
    """
    ocorrencias = {}
    for movimento in movimentos:
        if movimento.identificador:
            continue
        base = "|".join(
            [
                movimento.data.isoformat(),
                normalizar(movimento.historico),
                normalizar(movimento.contraparte),
                normalizar(movimento.documento_contraparte),
                normalizar(movimento.documento),
                str(movimento.valor),
            ]
        )
        ocorrencias[base] = ocorrencias.get(base, 0) + 1
        resumo = hashlib.sha256(f"{base}|{ocorrencias[base]}".encode()).hexdigest()[:40]
        movimento.identificador = f"{prefixo}:{resumo}"
    return movimentos
