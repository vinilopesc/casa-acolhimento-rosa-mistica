from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

CENTAVO = Decimal("0.01")


def arredondar(valor):
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class Unidade(models.Model):
    """Centro de resultado: a Casa de Acolhimento e a Confeitaria têm controles separados."""

    class Cor(models.TextChoices):
        ROSA = "rosa", "Rosa"
        OURO = "ouro", "Ouro"
        SALVIA = "salvia", "Sálvia"
        BERINJELA = "berinjela", "Berinjela"

    nome = models.CharField("nome", max_length=80, unique=True)
    descricao = models.CharField("descrição", max_length=200, blank=True)
    cor = models.CharField("cor", max_length=12, choices=Cor.choices, default=Cor.ROSA)
    ativa = models.BooleanField("ativa", default=True)
    ordem = models.PositiveSmallIntegerField("ordem", default=0)

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "unidade"
        verbose_name_plural = "unidades"

    def __str__(self):
        return self.nome


class Categoria(models.Model):
    class Tipo(models.TextChoices):
        RECEITA = "receita", "Receita"
        DESPESA = "despesa", "Despesa"

    nome = models.CharField("nome", max_length=80)
    tipo = models.CharField("tipo", max_length=8, choices=Tipo.choices)
    ativa = models.BooleanField("ativa", default=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        ordering = ["tipo", "nome"]
        constraints = [models.UniqueConstraint(fields=["nome", "tipo"], name="categoria_unica_por_tipo")]
        verbose_name = "categoria"
        verbose_name_plural = "categorias"

    def __str__(self):
        return self.nome


class Conta(models.Model):
    class Tipo(models.TextChoices):
        BANCO = "banco", "Conta bancária"
        CAIXA = "caixa", "Caixa (dinheiro)"
        CARTAO = "cartao", "Cartão de crédito"

    nome = models.CharField("nome", max_length=80, unique=True)
    tipo = models.CharField("tipo", max_length=8, choices=Tipo.choices, default=Tipo.BANCO)
    banco = models.CharField("banco/cooperativa", max_length=80, blank=True)
    agencia = models.CharField("agência/cooperativa", max_length=20, blank=True)
    numero = models.CharField("número da conta", max_length=30, blank=True)
    saldo_inicial = models.DecimalField("saldo inicial", max_digits=12, decimal_places=2, default=Decimal("0"))
    data_saldo_inicial = models.DateField(
        "data do saldo inicial",
        default=timezone.localdate,
        help_text="O saldo inicial vale para o fim deste dia; movimentos posteriores somam a partir dele.",
    )
    ativa = models.BooleanField("ativa", default=True)

    class Meta:
        ordering = ["-ativa", "tipo", "nome"]
        verbose_name = "conta"
        verbose_name_plural = "contas"

    def __str__(self):
        return self.nome

    def saldo_calculado(self, ate=None):
        """Saldo inicial + receitas pagas − despesas pagas lançadas nesta conta."""
        ate = ate or timezone.localdate()
        pagos = self.lancamentos.filter(
            situacao=Lancamento.Situacao.PAGO,
            data_pagamento__gt=self.data_saldo_inicial,
            data_pagamento__lte=ate,
        )
        receitas = pagos.filter(tipo=Lancamento.Tipo.RECEITA).aggregate(t=Sum("valor"))["t"] or Decimal("0")
        despesas = pagos.filter(tipo=Lancamento.Tipo.DESPESA).aggregate(t=Sum("valor"))["t"] or Decimal("0")
        return self.saldo_inicial + receitas - despesas

    def saldo_extrato(self):
        """Saldo do último movimento importado do extrato bancário."""
        ultimo = self.movimentos.exclude(saldo__isnull=True).order_by("-data", "-ordem").first()
        return (ultimo.saldo, ultimo.data) if ultimo else (None, None)


class Contato(models.Model):
    class Tipo(models.TextChoices):
        FORNECEDOR = "fornecedor", "Fornecedor"
        CLIENTE = "cliente", "Cliente"
        DOADOR = "doador", "Doador(a)"
        COLABORADOR = "colaborador", "Colaborador(a)"
        OUTRO = "outro", "Outro"

    nome = models.CharField("nome", max_length=160)
    tipo = models.CharField("tipo", max_length=12, choices=Tipo.choices, default=Tipo.FORNECEDOR)
    documento = models.CharField("CPF/CNPJ", max_length=20, blank=True)
    telefone = models.CharField("telefone", max_length=40, blank=True)
    email = models.EmailField("e-mail", blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField("ativo", default=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        ordering = ["nome"]
        indexes = [models.Index(fields=["nome"])]
        verbose_name = "contato"
        verbose_name_plural = "contatos"

    def __str__(self):
        return self.nome


class Lancamento(models.Model):
    class Tipo(models.TextChoices):
        RECEITA = "receita", "Receita"
        DESPESA = "despesa", "Despesa"

    class Situacao(models.TextChoices):
        PAGO = "pago", "Pago/recebido"
        PENDENTE = "pendente", "Pendente"

    class FormaPagamento(models.TextChoices):
        DINHEIRO = "dinheiro", "Dinheiro"
        PIX = "pix", "PIX"
        DINHEIRO_PIX = "dinheiro_pix", "Dinheiro e PIX"
        CARTAO_CREDITO = "cartao_credito", "Cartão de crédito"
        CARTAO_DEBITO = "cartao_debito", "Cartão de débito"
        BOLETO = "boleto", "Boleto"
        TRANSFERENCIA = "transferencia", "Transferência"
        DEBITO_AUTOMATICO = "debito_automatico", "Débito automático"
        OUTRO = "outro", "Outro"

    class Origem(models.TextChoices):
        MANUAL = "manual", "Lançamento manual"
        PLANILHA = "planilha", "Importado da planilha"
        EXTRATO = "extrato", "Criado a partir do extrato"
        FOLHA = "folha", "Gerado pela folha"

    tipo = models.CharField("tipo", max_length=8, choices=Tipo.choices)
    unidade = models.ForeignKey(Unidade, on_delete=models.PROTECT, related_name="lancamentos")
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="lancamentos")
    data = models.DateField("data", help_text="Data da compra, venda ou do fato que gerou o lançamento.")
    descricao = models.CharField("descrição", max_length=200, blank=True)
    valor = models.DecimalField(
        "valor", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    forma_pagamento = models.CharField("forma de pagamento", max_length=20, choices=FormaPagamento.choices, blank=True)
    contato = models.ForeignKey(
        Contato, null=True, blank=True, on_delete=models.PROTECT, related_name="lancamentos",
        verbose_name="fornecedor/contato",
    )
    conta = models.ForeignKey(
        Conta, null=True, blank=True, on_delete=models.PROTECT, related_name="lancamentos", verbose_name="conta"
    )
    situacao = models.CharField("situação", max_length=8, choices=Situacao.choices, default=Situacao.PAGO)
    vencimento = models.DateField("vencimento", null=True, blank=True)
    data_pagamento = models.DateField("data do pagamento/recebimento", null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)
    origem = models.CharField("origem", max_length=10, choices=Origem.choices, default=Origem.MANUAL)
    referencia = models.CharField(
        "referência de origem", max_length=80, blank=True,
        help_text="Identifica a linha de planilha ou a competência da folha que gerou o lançamento.",
    )
    separado_de = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="partes_separadas",
        verbose_name="separado do lançamento",
        help_text="Parte de um lançamento que não passou pelo banco, separada na conciliação.",
    )
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lancamentos_criados"
    )
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lancamentos_atualizados"
    )
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["-data", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(valor__gt=0), name="lancamento_valor_positivo"),
            models.UniqueConstraint(
                fields=["referencia"], condition=~Q(referencia=""), name="lancamento_referencia_unica"
            ),
        ]
        indexes = [
            models.Index(fields=["data"]),
            models.Index(fields=["unidade", "data"]),
            models.Index(fields=["situacao", "vencimento"]),
        ]
        verbose_name = "lançamento"
        verbose_name_plural = "lançamentos"

    def __str__(self):
        return f"{self.get_tipo_display()} {self.valor} · {self.titulo}"

    @property
    def titulo(self):
        return self.descricao or (self.contato.nome if self.contato_id else "") or self.categoria.nome

    @property
    def valor_com_sinal(self):
        return self.valor if self.tipo == self.Tipo.RECEITA else -self.valor

    @property
    def atrasado(self):
        return (
            self.situacao == self.Situacao.PENDENTE
            and self.vencimento is not None
            and self.vencimento < timezone.localdate()
        )

    def clean(self):
        super().clean()
        erros = {}
        if self.categoria_id and self.tipo and self.categoria.tipo != self.tipo:
            erros["categoria"] = f"Escolha uma categoria de {self.get_tipo_display().lower()}."
        if self.situacao == self.Situacao.PAGO and not self.data_pagamento and self.data:
            self.data_pagamento = self.data
        if self.situacao == self.Situacao.PENDENTE:
            self.data_pagamento = None
        if self.data_pagamento and self.data_pagamento > timezone.localdate():
            erros["data_pagamento"] = "A data do pagamento não pode estar no futuro."
        if erros:
            raise ValidationError(erros)


class AlteracaoFinanceira(models.Model):
    """Trilha de auditoria do financeiro (quem criou, alterou ou excluiu cada lançamento)."""

    class Acao(models.TextChoices):
        CRIACAO = "criacao", "Criação"
        ALTERACAO = "alteracao", "Alteração"
        EXCLUSAO = "exclusao", "Exclusão"
        CONCILIACAO = "conciliacao", "Conciliação"

    lancamento_id_registrado = models.PositiveBigIntegerField("lançamento")
    acao = models.CharField("ação", max_length=12, choices=Acao.choices)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="alteracoes_financeiras")
    ocorrido_em = models.DateTimeField("data e hora", auto_now_add=True)
    valores_anteriores = models.JSONField("valores anteriores", default=dict)
    valores_novos = models.JSONField("valores novos", default=dict)

    class Meta:
        ordering = ["-ocorrido_em", "-id"]
        indexes = [models.Index(fields=["lancamento_id_registrado"])]
        verbose_name = "alteração financeira"
        verbose_name_plural = "alterações financeiras"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("A trilha de auditoria é imutável.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("A trilha de auditoria é imutável.")


class ImportacaoExtrato(models.Model):
    class Formato(models.TextChoices):
        PLANILHA_SICOOB = "planilha", "Planilha (layout Sicoob)"
        OFX = "ofx", "Arquivo OFX"

    conta = models.ForeignKey(Conta, on_delete=models.PROTECT, related_name="importacoes")
    formato = models.CharField("formato", max_length=10, choices=Formato.choices)
    arquivo_nome = models.CharField("arquivo", max_length=200)
    periodo_inicio = models.DateField("início do período", null=True, blank=True)
    periodo_fim = models.DateField("fim do período", null=True, blank=True)
    saldo_anterior = models.DecimalField("saldo anterior", max_digits=12, decimal_places=2, null=True, blank=True)
    saldo_final_informado = models.DecimalField(
        "saldo final informado pelo banco", max_digits=12, decimal_places=2, null=True, blank=True
    )
    total_creditos = models.DecimalField("créditos", max_digits=12, decimal_places=2, default=Decimal("0"))
    total_debitos = models.DecimalField("débitos", max_digits=12, decimal_places=2, default=Decimal("0"))
    movimentos_lidos = models.PositiveIntegerField("movimentos no arquivo", default=0)
    movimentos_novos = models.PositiveIntegerField("movimentos novos", default=0)
    importado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="importacoes_extrato")
    importado_em = models.DateTimeField("importado em", auto_now_add=True)

    class Meta:
        ordering = ["-importado_em", "-id"]
        verbose_name = "importação de extrato"
        verbose_name_plural = "importações de extrato"

    @property
    def movimentos_repetidos(self):
        return self.movimentos_lidos - self.movimentos_novos

    @property
    def saldo_final_calculado(self):
        if self.saldo_anterior is None:
            return None
        return self.saldo_anterior + self.total_creditos - self.total_debitos

    @property
    def diferenca_saldo(self):
        if self.saldo_final_calculado is None or self.saldo_final_informado is None:
            return None
        return self.saldo_final_calculado - self.saldo_final_informado


class MovimentoBancario(models.Model):
    class Situacao(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        CONCILIADO = "conciliado", "Conciliado"
        IGNORADO = "ignorado", "Ignorado"

    conta = models.ForeignKey(Conta, on_delete=models.PROTECT, related_name="movimentos")
    importacao = models.ForeignKey(
        ImportacaoExtrato, null=True, blank=True, on_delete=models.PROTECT, related_name="movimentos"
    )
    data = models.DateField("data")
    ordem = models.PositiveIntegerField("ordem no extrato", default=0)
    historico = models.CharField("histórico", max_length=120)
    forma = models.CharField("forma", max_length=80, blank=True)
    contraparte = models.CharField("pagador/favorecido", max_length=160, blank=True)
    documento_contraparte = models.CharField("CPF/CNPJ", max_length=30, blank=True)
    remetente = models.CharField("remetente", max_length=160, blank=True)
    documento = models.CharField("documento", max_length=60, blank=True)
    observacao = models.CharField("observação do banco", max_length=200, blank=True)
    valor = models.DecimalField("valor", max_digits=12, decimal_places=2, help_text="Positivo para crédito, negativo para débito.")
    saldo = models.DecimalField("saldo após o movimento", max_digits=12, decimal_places=2, null=True, blank=True)
    identificador = models.CharField("identificador", max_length=80)
    situacao = models.CharField("situação", max_length=10, choices=Situacao.choices, default=Situacao.PENDENTE)
    lancamento = models.ForeignKey(
        Lancamento, null=True, blank=True, on_delete=models.SET_NULL, related_name="movimentos"
    )
    motivo_ignorado = models.CharField("motivo", max_length=200, blank=True)
    conciliado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="movimentos_conciliados"
    )
    conciliado_em = models.DateTimeField("conciliado em", null=True, blank=True)

    class Meta:
        ordering = ["-data", "-ordem", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["conta", "identificador"], name="movimento_unico_por_conta"),
            models.CheckConstraint(condition=~Q(valor=0), name="movimento_valor_nao_zero"),
        ]
        indexes = [models.Index(fields=["conta", "data"]), models.Index(fields=["situacao"])]
        verbose_name = "movimento bancário"
        verbose_name_plural = "movimentos bancários"

    def __str__(self):
        return f"{self.data:%d/%m/%Y} {self.historico} {self.valor}"

    @property
    def credito(self):
        return self.valor > 0

    @property
    def tipo_lancamento(self):
        return Lancamento.Tipo.RECEITA if self.valor > 0 else Lancamento.Tipo.DESPESA

    @property
    def valor_absoluto(self):
        return abs(self.valor)

    @property
    def descricao_curta(self):
        return self.contraparte or self.observacao or self.forma or self.historico


class ParametrosFolha(models.Model):
    """Percentuais do cálculo de custo da folha (planilha FOPAG)."""

    fgts_percentual = models.DecimalField(
        "FGTS (% do salário)", max_digits=5, decimal_places=2, default=Decimal("7.66"),
        help_text="A planilha FOPAG da Casa usa 7,66%.",
    )
    fator_ferias = models.DecimalField(
        "fator de férias sobre o 13º", max_digits=5, decimal_places=3, default=Decimal("1.3"),
        help_text="Provisão de férias = 13º proporcional × este fator (planilha FOPAG: 1,3).",
    )
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        verbose_name = "parâmetros da folha"
        verbose_name_plural = "parâmetros da folha"

    @classmethod
    def atual(cls):
        parametros, _ = cls.objects.get_or_create(pk=1)
        return parametros


class Colaborador(models.Model):
    nome = models.CharField("nome", max_length=160)
    funcao = models.CharField("função", max_length=120, blank=True)
    unidade = models.ForeignKey(Unidade, on_delete=models.PROTECT, related_name="colaboradores")
    salario_base = models.DecimalField(
        "salário-base", max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    data_admissao = models.DateField("data de admissão", null=True, blank=True)
    contato = models.ForeignKey(
        Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="colaboradores"
    )
    ativo = models.BooleanField("ativo", default=True)
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["-ativo", "nome"]
        verbose_name = "colaborador(a)"
        verbose_name_plural = "colaboradores"

    def __str__(self):
        return self.nome

    def custo(self, parametros=None):
        """Custo mensal com encargos, pela fórmula da planilha FOPAG."""
        parametros = parametros or ParametrosFolha.atual()
        salario = self.salario_base
        fgts = arredondar(salario * parametros.fgts_percentual / 100)
        decimo = arredondar(salario / 12)
        ferias = arredondar(salario / 12 * parametros.fator_ferias)
        return {
            "salario": salario,
            "fgts": fgts,
            "decimo_terceiro": decimo,
            "ferias": ferias,
            "total": salario + fgts + decimo + ferias,
        }
