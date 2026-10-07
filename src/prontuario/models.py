import re

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Count, F, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Replace
from django.utils import timezone


class Usuario(AbstractUser):
    funcao_equipe = models.CharField("função da equipe", max_length=120)
    pode_acessar_prontuario = models.BooleanField(
        "acessa o prontuário",
        default=True,
        help_text="Consulta e atualização dos prontuários das acolhidas.",
    )
    pode_acessar_financeiro = models.BooleanField(
        "acessa o financeiro",
        default=False,
        help_text="Lançamentos, contas, conciliação bancária e folha da Casa e da Confeitaria.",
    )
    REQUIRED_FIELDS = ["email", "funcao_equipe"]

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    @property
    def nome_exibicao(self):
        return self.get_full_name() or self.username

    @property
    def iniciais(self):
        partes = [parte for parte in self.nome_exibicao.split() if parte]
        if len(partes) >= 2:
            return (partes[0][0] + partes[-1][0]).upper()
        return self.nome_exibicao[:2].upper()

    def tem_acesso(self, modulo):
        """Administradores acessam tudo; a função da equipe não altera permissões."""
        if not self.is_active:
            return False
        if self.is_superuser:
            return True
        if modulo == "prontuario":
            return self.pode_acessar_prontuario
        if modulo == "financeiro":
            return self.pode_acessar_financeiro
        return False


class AcolhidaQuerySet(models.QuerySet):
    def with_situacao(self):
        """Anota o acolhimento aberto (se houver), a última saída e o total de passagens."""
        abertos = Acolhimento.objects.filter(acolhida=OuterRef("pk"), data_saida__isnull=True)
        return self.annotate(
            entrada_aberta=Subquery(abertos.values("data_entrada")[:1]),
            acolhimento_aberto_id=Subquery(abertos.values("pk")[:1]),
            ultima_saida=Max("acolhimentos__data_saida"),
            total_acolhimentos=Count("acolhimentos", distinct=True),
        )

    def buscar(self, termo):
        """Busca por nome, nome social, ID (#12 ou 12) ou CPF — com ou sem máscara."""
        termo = (termo or "").strip()
        if not termo:
            return self
        condicao = Q(nome_completo__icontains=termo) | Q(nome_social__icontains=termo) | Q(cpf__icontains=termo)
        sem_cerquilha = termo.lstrip("#")
        if sem_cerquilha.isdigit() and len(sem_cerquilha) <= 9:
            condicao |= Q(pk=int(sem_cerquilha))
        digitos = re.sub(r"\D", "", termo)
        if len(digitos) >= 5 and re.fullmatch(r"[\d.\-\s]+", termo):
            # O CPF é gravado com máscara; compara só os dígitos.
            somente_digitos = Replace(Replace(F("cpf"), Value("."), Value("")), Value("-"), Value(""))
            return self.annotate(cpf_digitos=somente_digitos).filter(condicao | Q(cpf_digitos__contains=digitos))
        return self.filter(condicao)

    def acolhidas_agora(self):
        # Subconsulta em vez de filtro pelo relacionamento: o JOIN externo faria uma acolhida
        # sem nenhum acolhimento satisfazer "data_saida IS NULL" e aparecer como "na Casa".
        return self.filter(pk__in=Acolhimento.objects.filter(data_saida__isnull=True).values("acolhida_id"))


class Acolhida(models.Model):
    nome_completo = models.CharField("nome completo", max_length=200)
    nome_social = models.CharField("nome social", max_length=200, blank=True)
    data_nascimento = models.DateField("data de nascimento", null=True, blank=True)
    idade_informada = models.PositiveSmallIntegerField("idade", null=True, blank=True)
    cpf = models.CharField("CPF", max_length=14, blank=True)
    rg = models.CharField("RG", max_length=30, blank=True)
    naturalidade = models.CharField("naturalidade", max_length=120, blank=True)
    nacionalidade = models.CharField("nacionalidade", max_length=120, blank=True)
    estado_civil = models.CharField("estado civil", max_length=80, blank=True)
    filhos = models.PositiveSmallIntegerField("filhos", null=True, blank=True)
    escolaridade = models.CharField("escolaridade", max_length=120, blank=True)
    profissao = models.CharField("profissão/ocupação", max_length=160, blank=True)
    telefone = models.CharField("telefone/contato", max_length=40, blank=True)
    endereco_referencia = models.TextField("endereço de referência", blank=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    objects = AcolhidaQuerySet.as_manager()

    class Meta:
        ordering = ["nome_completo", "id"]
        indexes = [models.Index(fields=["nome_completo"])]
        verbose_name = "acolhida"
        verbose_name_plural = "acolhidas"

    def __str__(self):
        return f"{self.nome_completo} · #{self.pk}" if self.pk else self.nome_completo

    @property
    def nome_exibicao(self):
        return self.nome_social or self.nome_completo

    @property
    def idade(self):
        if not self.data_nascimento:
            return self.idade_informada
        today = timezone.localdate()
        return today.year - self.data_nascimento.year - (
            (today.month, today.day) < (self.data_nascimento.month, self.data_nascimento.day)
        )

    def clean(self):
        super().clean()
        errors = {}
        if self.data_nascimento and self.data_nascimento > timezone.localdate():
            errors["data_nascimento"] = "A data de nascimento não pode estar no futuro."
        if self.data_nascimento and self.idade_informada is not None:
            errors["idade_informada"] = "Informe a idade manual somente quando a data de nascimento for desconhecida."
        if errors:
            raise ValidationError(errors)


class HistoricoInicial(models.Model):
    acolhida = models.OneToOneField(Acolhida, on_delete=models.PROTECT, related_name="historico_inicial")
    relato_inicial = models.TextField("histórico inicial da assistente social")
    demanda_inicial = models.TextField("demanda inicial", blank=True)
    situacao_social = models.TextField("situação social", blank=True)
    observacoes = models.TextField("observações", blank=True)
    atualizado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="historicos_atualizados")
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        verbose_name = "histórico inicial"
        verbose_name_plural = "históricos iniciais"

    def __str__(self):
        return f"Histórico inicial de {self.acolhida}"


class MotivoSaida(models.Model):
    descricao = models.CharField("motivo de saída", max_length=160, unique=True)
    ativo = models.BooleanField("ativo", default=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["descricao"]
        verbose_name = "motivo de saída"
        verbose_name_plural = "motivos de saída"

    def __str__(self):
        return self.descricao


class Acolhimento(models.Model):
    class SituacaoDocumentacao(models.TextChoices):
        COMPLETA = "completa", "Completa"
        PARCIAL = "parcial", "Parcial"
        AUSENTE = "ausente", "Ausente"

    acolhida = models.ForeignKey(Acolhida, on_delete=models.PROTECT, related_name="acolhimentos")
    data_entrada = models.DateField("data de entrada")
    forma_encaminhamento = models.CharField("forma de encaminhamento", max_length=160, blank=True)
    servico_encaminhador = models.CharField("órgão/serviço encaminhador", max_length=200, blank=True)
    pessoa_referencia = models.CharField("pessoa de referência", max_length=200, blank=True)
    contato_referencia = models.CharField("contato da pessoa de referência", max_length=80, blank=True)
    beneficio_social = models.CharField("benefício social recebido", max_length=200, blank=True)
    situacao_documentacao = models.CharField(
        "documentação disponível", max_length=12, choices=SituacaoDocumentacao.choices, blank=True
    )
    data_primeiro_atendimento = models.DateField("data do primeiro atendimento", null=True, blank=True)
    profissional_responsavel = models.CharField("profissional responsável", max_length=160, blank=True)
    data_saida = models.DateField("data de saída", null=True, blank=True)
    observacoes_saida = models.TextField("observações da saída", blank=True)
    criado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="acolhimentos_criados")
    motivos_saida = models.ManyToManyField(
        MotivoSaida, through="MotivoSaidaUsado", related_name="acolhimentos"
    )
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["-data_entrada", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["acolhida"], condition=Q(data_saida__isnull=True), name="um_acolhimento_aberto_por_acolhida"
            )
        ]
        indexes = [models.Index(fields=["data_entrada"]), models.Index(fields=["data_saida"])]
        verbose_name = "acolhimento"
        verbose_name_plural = "acolhimentos"

    def __str__(self):
        return f"Acolhimento #{self.pk} · {self.acolhida}"

    @property
    def aberto(self):
        return self.data_saida is None

    @property
    def dias(self):
        """Dias de permanência (até hoje, se o acolhimento estiver aberto)."""
        fim = self.data_saida or timezone.localdate()
        return max((fim - self.data_entrada).days, 0)

    def clean(self):
        super().clean()
        hoje = timezone.localdate()
        if self.data_entrada and self.data_entrada > hoje:
            raise ValidationError({"data_entrada": "A data de entrada não pode estar no futuro."})
        if self.data_saida and self.data_saida > hoje:
            raise ValidationError({"data_saida": "A data de saída não pode estar no futuro."})
        if self.data_saida and self.data_entrada and self.data_saida < self.data_entrada:
            raise ValidationError({"data_saida": "A saída não pode ocorrer antes da entrada."})


class MotivoSaidaUsado(models.Model):
    acolhimento = models.ForeignKey(Acolhimento, on_delete=models.PROTECT, related_name="motivos_saida_registrados")
    motivo = models.ForeignKey(MotivoSaida, on_delete=models.PROTECT, related_name="usos")
    descricao_registrada = models.CharField("descrição no encerramento", max_length=160)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["acolhimento", "motivo"], name="motivo_unico_por_saida")]
        verbose_name = "motivo registrado na saída"
        verbose_name_plural = "motivos registrados nas saídas"

    def __str__(self):
        return self.descricao_registrada


class ProjetoDeVida(models.Model):
    class Status(models.TextChoices):
        RASCUNHO = "rascunho", "Rascunho"
        COMPLETO = "completo", "Completo"

    acolhida = models.OneToOneField(Acolhida, on_delete=models.PROTECT, related_name="projeto_de_vida")
    status = models.CharField("status", max_length=12, choices=Status.choices, default=Status.RASCUNHO)
    concluido_em = models.DateTimeField("concluído em", null=True, blank=True)
    concluido_por = models.ForeignKey(
        Usuario, null=True, blank=True, on_delete=models.PROTECT, related_name="projetos_concluidos"
    )
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        verbose_name = "projeto de vida"
        verbose_name_plural = "projetos de vida"

    def __str__(self):
        return f"Projeto de vida · {self.acolhida}"

    def save(self, *args, **kwargs):
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if anterior == self.Status.COMPLETO and self.status != self.Status.COMPLETO:
                raise ValidationError("Um projeto de vida completo não pode voltar para rascunho.")
        super().save(*args, **kwargs)


class Objetivo(models.Model):
    projeto = models.ForeignKey(ProjetoDeVida, on_delete=models.PROTECT, related_name="objetivos")
    descricao = models.CharField("objetivo", max_length=500)
    concluido = models.BooleanField("concluído", default=False)
    concluido_em = models.DateTimeField("concluído em", null=True, blank=True)
    concluido_por = models.ForeignKey(
        Usuario, null=True, blank=True, on_delete=models.PROTECT, related_name="objetivos_concluidos"
    )
    criado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="objetivos_criados")
    criado_em = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        ordering = ["concluido", "criado_em", "id"]
        verbose_name = "objetivo"
        verbose_name_plural = "objetivos"

    def __str__(self):
        return self.descricao

    def save(self, *args, **kwargs):
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values_list("concluido", flat=True).first()
            if anterior and not self.concluido:
                raise ValidationError("Um objetivo concluído não pode ser reaberto.")
        super().save(*args, **kwargs)


class RelatorioMensal(models.Model):
    acolhida = models.ForeignKey(Acolhida, on_delete=models.PROTECT, related_name="relatorios")
    acolhimento = models.ForeignKey(
        Acolhimento, null=True, blank=True, on_delete=models.PROTECT, related_name="relatorios"
    )
    mes = models.DateField("mês de referência")
    acompanhamento_realizado = models.TextField("acompanhamento realizado", blank=True)
    encaminhamentos = models.TextField("encaminhamentos", blank=True)
    resumo = models.TextField("resumo")
    versao = models.PositiveIntegerField("versão", default=1)
    criado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="relatorios_criados")
    atualizado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="relatorios_atualizados")
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ["-mes", "acolhida__nome_completo"]
        constraints = [
            models.UniqueConstraint(fields=["acolhida", "mes"], name="um_relatorio_por_acolhida_mes")
        ]
        indexes = [models.Index(fields=["mes"])]
        verbose_name = "relatório mensal"
        verbose_name_plural = "relatórios mensais"

    def __str__(self):
        return f"{self.acolhida} · {self.mes:%m/%Y}"

    def clean(self):
        super().clean()
        if self.acolhimento_id and self.acolhimento.acolhida_id != self.acolhida_id:
            raise ValidationError({"acolhimento": "O acolhimento precisa pertencer à mesma acolhida."})


class RelatorioVersao(models.Model):
    relatorio = models.ForeignKey(RelatorioMensal, on_delete=models.PROTECT, related_name="historico_versoes")
    numero = models.PositiveIntegerField("versão")
    alterado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="versoes_relatorio")
    alterado_em = models.DateTimeField("alterado em", auto_now_add=True)
    valores_anteriores = models.JSONField("valores anteriores")
    valores_novos = models.JSONField("valores novos")

    class Meta:
        ordering = ["-numero"]
        constraints = [models.UniqueConstraint(fields=["relatorio", "numero"], name="versao_unica_relatorio")]
        verbose_name = "versão de relatório"
        verbose_name_plural = "versões de relatório"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("As versões de relatório são imutáveis.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("As versões de relatório são imutáveis.")


class HistoricoAlteracao(models.Model):
    acolhida = models.ForeignKey(Acolhida, on_delete=models.PROTECT, related_name="historico_alteracoes")
    entidade = models.CharField("registro alterado", max_length=80)
    entidade_id = models.PositiveBigIntegerField("identificador do registro")
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="alteracoes_prontuario")
    ocorrido_em = models.DateTimeField("data e hora", auto_now_add=True)
    valores_anteriores = models.JSONField("valores anteriores")
    valores_novos = models.JSONField("valores novos")

    class Meta:
        ordering = ["-ocorrido_em", "-id"]
        verbose_name = "histórico de alteração"
        verbose_name_plural = "históricos de alterações"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("O histórico de alterações é imutável.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("O histórico de alterações é imutável.")
