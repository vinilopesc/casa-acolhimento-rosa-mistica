from datetime import date

from django import forms
from django.utils import timezone

from core.campos import AreaTexto, DataInput, MesInput, cpf_valido, formatar_cpf

from .models import Acolhida, Acolhimento, HistoricoInicial, MotivoSaida, Objetivo, RelatorioMensal
from .selectors import ESCOLARIDADES, ESTADOS_CIVIS, FORMAS_ENCAMINHAMENTO

# Sugestões oferecidas nos campos de texto (o texto continua livre). Valores padronizados
# deixam os indicadores de perfil mais confiáveis.
SUGESTOES = {
    "escolaridade": ESCOLARIDADES,
    "estado_civil": ESTADOS_CIVIS,
    "forma_encaminhamento": FORMAS_ENCAMINHAMENTO,
    "nacionalidade": ["Brasileira", "Venezuelana", "Haitiana", "Boliviana", "Paraguaia", "Angolana"],
    "beneficio_social": [
        "Nenhum",
        "Bolsa Família",
        "BPC (Benefício de Prestação Continuada)",
        "Aposentadoria",
        "Pensão",
        "Auxílio-doença",
        "Aluguel social",
    ],
}


def _hoje():
    return timezone.localdate()


class AcolhidaForm(forms.ModelForm):
    class Meta:
        model = Acolhida
        fields = [
            "nome_completo",
            "nome_social",
            "data_nascimento",
            "idade_informada",
            "cpf",
            "rg",
            "naturalidade",
            "nacionalidade",
            "estado_civil",
            "filhos",
            "escolaridade",
            "profissao",
            "telefone",
            "endereco_referencia",
        ]
        widgets = {
            "nome_completo": forms.TextInput(attrs={"autocomplete": "off"}),
            "nome_social": forms.TextInput(attrs={"autocomplete": "off"}),
            "data_nascimento": DataInput(),
            "cpf": forms.TextInput(attrs={"data-mascara": "cpf", "inputmode": "numeric", "placeholder": "000.000.000-00"}),
            "telefone": forms.TextInput(attrs={"data-mascara": "telefone", "inputmode": "tel", "placeholder": "(00) 00000-0000"}),
            "naturalidade": forms.TextInput(attrs={"placeholder": "Cidade/UF"}),
            "nacionalidade": forms.TextInput(attrs={"list": "sugestoes-nacionalidade"}),
            "estado_civil": forms.TextInput(attrs={"list": "sugestoes-estado_civil"}),
            "escolaridade": forms.TextInput(attrs={"list": "sugestoes-escolaridade"}),
            "endereco_referencia": AreaTexto(linhas=2),
        }
        help_texts = {
            "idade_informada": "Use só quando a data de nascimento for desconhecida; com a data, a idade é calculada.",
            "nome_social": "Quando informado, é o nome usado em toda a aplicação.",
            "endereco_referencia": "Endereço de familiar ou de referência para contato.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.initial.get("nacionalidade"):
            self.initial["nacionalidade"] = "Brasileira"
        self.fields["data_nascimento"].widget.attrs["max"] = _hoje().isoformat()

    def clean_cpf(self):
        cpf = self.cleaned_data.get("cpf", "").strip()
        if not cpf:
            return ""
        if not cpf_valido(cpf):
            raise forms.ValidationError("CPF inválido. Confira os números ou deixe o campo em branco.")
        return formatar_cpf(cpf)


class EntradaForm(forms.ModelForm):
    class Meta:
        model = Acolhimento
        fields = [
            "data_entrada",
            "forma_encaminhamento",
            "servico_encaminhador",
            "pessoa_referencia",
            "contato_referencia",
            "beneficio_social",
            "situacao_documentacao",
            "data_primeiro_atendimento",
            "profissional_responsavel",
        ]
        widgets = {
            "data_entrada": DataInput(),
            "data_primeiro_atendimento": DataInput(),
            "forma_encaminhamento": forms.TextInput(attrs={"list": "sugestoes-forma_encaminhamento"}),
            "beneficio_social": forms.TextInput(attrs={"list": "sugestoes-beneficio_social"}),
            "contato_referencia": forms.TextInput(attrs={"data-mascara": "telefone", "inputmode": "tel"}),
            "servico_encaminhador": forms.TextInput(attrs={"placeholder": "Ex.: CREAS Centro, UBS Santo Antônio"}),
        }
        labels = {"situacao_documentacao": "Documentação disponível"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hoje = _hoje()
        self.fields["data_entrada"].widget.attrs["max"] = hoje.isoformat()
        self.fields["data_primeiro_atendimento"].widget.attrs["max"] = hoje.isoformat()
        if not self.instance.pk and not self.is_bound:
            self.initial.setdefault("data_entrada", hoje)
        self.fields["situacao_documentacao"].choices = [("", "Não informada")] + list(
            Acolhimento.SituacaoDocumentacao.choices
        )

    def clean_data_primeiro_atendimento(self):
        valor = self.cleaned_data.get("data_primeiro_atendimento")
        if valor and valor > _hoje():
            raise forms.ValidationError("A data do primeiro atendimento não pode estar no futuro.")
        return valor


class HistoricoInicialForm(forms.ModelForm):
    class Meta:
        model = HistoricoInicial
        fields = ["relato_inicial", "demanda_inicial", "situacao_social", "observacoes"]
        widgets = {
            "relato_inicial": AreaTexto(linhas=7),
            "demanda_inicial": AreaTexto(linhas=3),
            "situacao_social": AreaTexto(linhas=3),
            "observacoes": AreaTexto(linhas=3),
        }
        help_texts = {
            "relato_inicial": "Relato da assistente social sobre a situação da acolhida na chegada à Casa.",
            "demanda_inicial": "O que a acolhida apresentou como necessidade principal.",
            "situacao_social": "Vínculos familiares e comunitários, saúde, trabalho e renda.",
        }


class SaidaForm(forms.Form):
    data_saida = forms.DateField(label="Data de saída", widget=DataInput())
    motivos = forms.ModelMultipleChoiceField(
        label="Motivos de saída",
        queryset=MotivoSaida.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        help_text="Selecione um ou mais motivos; não há ordem de prioridade entre eles.",
        error_messages={"required": "Selecione pelo menos um motivo de saída."},
    )
    observacoes_saida = forms.CharField(label="Observações", required=False, widget=AreaTexto(linhas=4))

    def __init__(self, *args, motivos_atuais=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = MotivoSaida.objects.filter(ativo=True)
        if motivos_atuais:
            # Na correção, motivos já usados continuam selecionáveis mesmo se desativados.
            queryset = MotivoSaida.objects.filter(pk__in=[m.pk for m in motivos_atuais]) | queryset
        self.fields["motivos"].queryset = queryset.distinct().order_by("descricao")
        self.fields["data_saida"].widget.attrs["max"] = _hoje().isoformat()
        if not self.is_bound:
            self.initial.setdefault("data_saida", _hoje())

    def clean_data_saida(self):
        valor = self.cleaned_data["data_saida"]
        if valor > _hoje():
            raise forms.ValidationError("A data de saída não pode estar no futuro.")
        return valor


class ObjetivoForm(forms.ModelForm):
    class Meta:
        model = Objetivo
        fields = ["descricao"]
        labels = {"descricao": "Novo objetivo"}
        widgets = {
            "descricao": forms.TextInput(
                attrs={"placeholder": "Ex.: Emitir a segunda via do RG", "autocomplete": "off", "maxlength": 500}
            )
        }


class RelatorioMensalForm(forms.ModelForm):
    mes = forms.DateField(
        label="Mês de referência",
        input_formats=["%Y-%m", "%Y-%m-%d"],
        widget=MesInput(),
    )

    class Meta:
        model = RelatorioMensal
        fields = ["mes", "acompanhamento_realizado", "encaminhamentos", "resumo"]
        widgets = {
            "acompanhamento_realizado": AreaTexto(linhas=5),
            "encaminhamentos": AreaTexto(linhas=4),
            "resumo": AreaTexto(linhas=7),
        }
        help_texts = {
            "acompanhamento_realizado": "Atendimentos, visitas, grupos e atividades realizados no mês.",
            "encaminhamentos": "Encaminhamentos feitos para a rede (saúde, assistência, justiça, trabalho, educação).",
            "resumo": "Síntese da situação da acolhida no mês. Campo obrigatório.",
        }

    def __init__(self, *args, acolhida=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acolhida = acolhida
        self.fields["mes"].widget.attrs["max"] = _hoje().strftime("%Y-%m")

    def clean_mes(self):
        value = self.cleaned_data["mes"]
        hoje = _hoje()
        if (value.year, value.month) > (hoje.year, hoje.month):
            raise forms.ValidationError("O mês do relatório não pode estar no futuro.")
        mes = date(value.year, value.month, 1)
        if self.acolhida is not None:
            existente = RelatorioMensal.objects.filter(acolhida=self.acolhida, mes=mes).exclude(pk=self.instance.pk)
            if existente.exists():
                raise forms.ValidationError(
                    "Já existe relatório desta acolhida para este mês. Abra o relatório existente para corrigi-lo."
                )
        return mes


class MotivoSaidaForm(forms.ModelForm):
    class Meta:
        model = MotivoSaida
        fields = ["descricao"]
        labels = {"descricao": "Descrição do motivo"}
        widgets = {"descricao": forms.TextInput(attrs={"placeholder": "Ex.: Retorno à família", "autocomplete": "off"})}

    def clean_descricao(self):
        descricao = " ".join(self.cleaned_data["descricao"].split())
        if MotivoSaida.objects.filter(descricao__iexact=descricao).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe um motivo com esta descrição.")
        return descricao
