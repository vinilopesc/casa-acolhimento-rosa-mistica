from decimal import Decimal

from django import forms
from django.utils import timezone

from core.campos import AreaTexto, DataInput, ValorField, formatar_documento

from .models import Categoria, Colaborador, Conta, Contato, Lancamento, ParametrosFolha, Unidade
from .services import obter_contato


class ContatoNomeField(forms.CharField):
    """Texto livre com sugestões dos contatos existentes; o contato é criado se não existir."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("max_length", 160)
        super().__init__(*args, **kwargs)
        self.widget.attrs.update({"list": "sugestoes-contatos", "autocomplete": "off"})


class LancamentoForm(forms.ModelForm):
    valor = ValorField(label="Valor")
    contato_nome = ContatoNomeField(
        label="Fornecedor ou contato",
        help_text="Escolha um nome sugerido ou digite um novo — ele será cadastrado.",
    )

    class Meta:
        model = Lancamento
        fields = [
            "tipo",
            "data",
            "valor",
            "categoria",
            "unidade",
            "descricao",
            "forma_pagamento",
            "conta",
            "situacao",
            "vencimento",
            "data_pagamento",
            "observacoes",
        ]
        widgets = {
            "tipo": forms.HiddenInput(),
            "data": DataInput(),
            "vencimento": DataInput(),
            "data_pagamento": DataInput(),
            "situacao": forms.RadioSelect(),
            "descricao": forms.TextInput(attrs={"placeholder": "Ex.: Compra de farinha e açúcar", "autocomplete": "off"}),
            "observacoes": AreaTexto(linhas=2),
        }
        help_texts = {
            "descricao": "Opcional. Sem descrição, a lista mostra o fornecedor ou a categoria.",
            "conta": "De onde saiu ou para onde entrou o dinheiro. Na conciliação, é preenchida pelo extrato.",
            "data_pagamento": "Se ficar em branco, usa a data do lançamento.",
        }

    def __init__(self, *args, tipo=None, **kwargs):
        super().__init__(*args, **kwargs)
        tipo = tipo or self.initial.get("tipo") or self.instance.tipo or Lancamento.Tipo.DESPESA
        self.tipo = tipo
        self.initial["tipo"] = tipo
        categorias = Categoria.objects.filter(tipo=tipo).filter(ativa=True)
        if self.instance.pk and self.instance.categoria_id:
            categorias = categorias | Categoria.objects.filter(pk=self.instance.categoria_id)
        self.fields["categoria"].queryset = categorias.distinct().order_by("nome")
        self.fields["categoria"].empty_label = "Selecione a categoria"
        # Unidade e conta arquivadas continuam disponíveis no lançamento que já as usa:
        # sem isso, salvar uma edição trocaria (ou apagaria) a conta sem ninguém perceber.
        unidades = Unidade.objects.filter(ativa=True)
        contas = Conta.objects.filter(ativa=True)
        if self.instance.pk:
            unidades = unidades | Unidade.objects.filter(pk=self.instance.unidade_id)
            if self.instance.conta_id:
                contas = contas | Conta.objects.filter(pk=self.instance.conta_id)
        self.fields["unidade"].queryset = unidades.distinct()
        self.fields["unidade"].empty_label = None
        self.fields["conta"].queryset = contas.distinct()
        self.fields["conta"].empty_label = "Não informada"
        self.fields["forma_pagamento"].choices = [("", "Não informada")] + list(Lancamento.FormaPagamento.choices)
        self.fields["situacao"].choices = [
            (Lancamento.Situacao.PAGO, "Recebido" if tipo == Lancamento.Tipo.RECEITA else "Pago"),
            (Lancamento.Situacao.PENDENTE, "A receber" if tipo == Lancamento.Tipo.RECEITA else "A pagar"),
        ]
        hoje = timezone.localdate()
        self.fields["data_pagamento"].widget.attrs["max"] = hoje.isoformat()
        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("data", hoje)
        if self.instance.pk and self.instance.contato_id:
            self.initial["contato_nome"] = self.instance.contato.nome

    def clean(self):
        dados = super().clean()
        if dados.get("situacao") == Lancamento.Situacao.PENDENTE and not dados.get("vencimento"):
            dados["vencimento"] = dados.get("data")
        return dados

    def save(self, commit=True):
        lancamento = super().save(commit=False)
        tipo_contato = Contato.Tipo.FORNECEDOR if lancamento.tipo == Lancamento.Tipo.DESPESA else Contato.Tipo.CLIENTE
        lancamento.contato = obter_contato(self.cleaned_data.get("contato_nome"), tipo_contato)
        if lancamento.situacao == Lancamento.Situacao.PENDENTE:
            lancamento.vencimento = self.cleaned_data.get("vencimento") or lancamento.data
        if commit:
            lancamento.save()
        return lancamento


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ["nome", "tipo"]
        widgets = {"tipo": forms.RadioSelect()}

    def clean_nome(self):
        return " ".join(self.cleaned_data["nome"].split())

    def clean(self):
        dados = super().clean()
        nome, tipo = dados.get("nome"), dados.get("tipo")
        if nome and tipo and Categoria.objects.filter(nome__iexact=nome, tipo=tipo).exclude(pk=self.instance.pk).exists():
            self.add_error("nome", "Já existe uma categoria com este nome e tipo.")
        return dados


class ContaForm(forms.ModelForm):
    saldo_inicial = ValorField(
        label="Saldo inicial",
        min_value=None,
        required=False,
        help_text="Saldo na data abaixo. Para conta bancária, use o saldo do extrato nesse dia.",
    )

    class Meta:
        model = Conta
        fields = ["nome", "tipo", "banco", "agencia", "numero", "saldo_inicial", "data_saldo_inicial"]
        widgets = {"data_saldo_inicial": DataInput(), "tipo": forms.RadioSelect()}
        help_texts = {"nome": "Como a conta aparece nas listas. Ex.: Banco · c/c 12.345-6"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["saldo_inicial"].widget.attrs["data-permite-negativo"] = ""

    def clean_saldo_inicial(self):
        return self.cleaned_data.get("saldo_inicial") or Decimal("0")


class ContatoForm(forms.ModelForm):
    class Meta:
        model = Contato
        fields = ["nome", "tipo", "documento", "telefone", "email", "observacoes"]
        widgets = {
            "documento": forms.TextInput(attrs={"data-mascara": "cnpjcpf", "inputmode": "numeric"}),
            "telefone": forms.TextInput(attrs={"data-mascara": "telefone", "inputmode": "tel"}),
            "observacoes": AreaTexto(linhas=3),
        }

    def clean_nome(self):
        nome = " ".join(self.cleaned_data["nome"].split())
        if Contato.objects.filter(nome__iexact=nome).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe um contato com este nome.")
        return nome

    def clean_documento(self):
        return formatar_documento(self.cleaned_data.get("documento", ""))


class ColaboradorForm(forms.ModelForm):
    salario_base = ValorField(label="Salário-base")

    class Meta:
        model = Colaborador
        fields = ["nome", "funcao", "unidade", "salario_base", "data_admissao", "observacoes"]
        widgets = {"data_admissao": DataInput(), "observacoes": AreaTexto(linhas=2)}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unidade"].queryset = Unidade.objects.filter(ativa=True)
        self.fields["unidade"].empty_label = None


class ParametrosFolhaForm(forms.ModelForm):
    class Meta:
        model = ParametrosFolha
        fields = ["fgts_percentual", "fator_ferias"]


class ImportarExtratoForm(forms.Form):
    conta = forms.ModelChoiceField(
        label="Conta bancária",
        queryset=Conta.objects.filter(ativa=True, tipo=Conta.Tipo.BANCO),
        empty_label=None,
    )
    arquivo = forms.FileField(
        label="Arquivo do extrato",
        help_text="Planilha .xlsx no layout do extrato Sicoob ou arquivo .ofx exportado pelo internet banking.",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx,.ofx"}),
    )

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        if not arquivo.name.lower().endswith((".xlsx", ".ofx")):
            raise forms.ValidationError("Envie um arquivo .xlsx ou .ofx.")
        if arquivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("O arquivo passa de 5 MB.")
        return arquivo


class LancamentoDeMovimentosForm(forms.Form):
    categoria = forms.ModelChoiceField(label="Categoria", queryset=Categoria.objects.none(), empty_label="Selecione")
    unidade = forms.ModelChoiceField(label="Unidade", queryset=Unidade.objects.filter(ativa=True), empty_label=None)
    descricao = forms.CharField(
        label="Descrição",
        required=False,
        max_length=200,
        help_text="Em branco, usa o nome do pagador/favorecido do extrato.",
    )
    contato_nome = ContatoNomeField(label="Fornecedor ou contato")
    forma_pagamento = forms.ChoiceField(
        label="Forma de pagamento",
        required=False,
        choices=[("", "Não informada")] + list(Lancamento.FormaPagamento.choices),
    )
    agrupar = forms.BooleanField(
        label="Criar um único lançamento com a soma dos movimentos selecionados",
        required=False,
        initial=True,
        help_text="Útil para vendas recebidas em vários PIX no mesmo dia.",
    )
    criar_contato = forms.BooleanField(
        label="Cadastrar o pagador/favorecido como contato",
        required=False,
        initial=False,
        help_text="Vale quando o lançamento é criado a partir de um único movimento.",
    )

    def __init__(self, *args, tipo=Lancamento.Tipo.RECEITA, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categoria"].queryset = Categoria.objects.filter(tipo=tipo, ativa=True).order_by("nome")


class IgnorarMovimentosForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo",
        max_length=200,
        initial="Transferência entre contas da própria associação",
        help_text="Ex.: transferência entre contas próprias, estorno, aplicação financeira.",
    )
