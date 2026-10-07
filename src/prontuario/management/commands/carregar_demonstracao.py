"""Dados fictícios para demonstração e testes locais do prontuário.

Recusa rodar com DEBUG=false: nada aqui deve chegar a um banco com dados reais.
"""

from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from prontuario.models import Acolhida, MotivoSaida
from prontuario.services import (
    abrir_acolhimento,
    adicionar_objetivo,
    concluir_objetivo,
    concluir_projeto,
    criar_relatorio,
    obter_projeto,
    registrar_saida,
    salvar_com_auditoria,
)

SENHA_DEMONSTRACAO = "Demonstracao@2026"

EQUIPE = [
    ("coordenacao", "Helena", "Prado", "Gestora", True, True, True),
    ("assistente", "Marta", "Ribeiro", "Assistente social", False, True, False),
    ("tesouraria", "Lúcia", "Andrade", "Tesouraria", False, False, True),
]

# (nome, nome social, nascimento, escolaridade, estado civil, filhos, passagens)
# cada passagem: (dias atrás da entrada, dias atrás da saída ou None, encaminhamento, serviço, documentação, motivos)
ACOLHIDAS = [
    ("Rosângela Ferreira Lima", "", date(1988, 3, 14), "Fundamental incompleto", "Separada", 2,
     [(410, 300, "CREAS", "CREAS Centro", "parcial", ["Retorno à família"]), (95, None, "CREAS", "CREAS Centro", "completa", [])]),
    ("Joana D'Arc Mendes", "", date(1975, 10, 2), "Médio completo", "Divorciada", 3,
     [(180, None, "Centro POP", "Centro POP Norte", "parcial", [])]),
    ("Priscila Nunes Barbosa", "Priscila", date(1999, 7, 21), "Médio incompleto", "Solteira", 1,
     [(60, None, "Delegacia da Mulher", "DEAM", "ausente", [])]),
    ("Terezinha Alves Moura", "", date(1961, 12, 8), "Não alfabetizada", "Viúva", 4,
     [(240, 40, "Saúde (UBS, CAPS ou hospital)", "Hospital Universitário", "completa", ["Transferência para outro serviço da rede"])]),
    ("Kátia Regina Souza", "", date(1983, 5, 30), "Fundamental completo", "União estável", 2,
     [(25, None, "Demanda espontânea", "", "", [])]),
    ("Marlene de Jesus Pereira", "", None, "Fundamental incompleto", "Solteira", 0,
     [(330, 200, "Abordagem social", "Equipe de abordagem", "parcial", ["Desligamento a pedido"]),
      (150, 70, "Abordagem social", "Equipe de abordagem", "parcial", ["Conquista de moradia própria"])]),
    ("Fernanda Cristina Rocha", "", date(1992, 1, 17), "Superior incompleto", "Casada", 1,
     [(12, None, "Conselho Tutelar", "Conselho Tutelar Sul", "completa", [])]),
    ("Aparecida Gomes da Silva", "", date(1970, 10, 19), "Fundamental completo", "Separada", 5,
     [(130, None, "CRAS", "CRAS Vila Nova", "completa", [])]),
]

RELATO = (
    "Acolhida chegou à Casa encaminhada pela rede, relatando rompimento recente de vínculos familiares e "
    "situação de violência doméstica. Apresentou-se orientada, colaborativa, com sinais de cansaço. "
    "Foi acolhida, recebeu kit de higiene e roupas e participou da primeira escuta qualificada."
)


class Command(BaseCommand):
    help = "Carrega dados fictícios de demonstração no prontuário (somente com DEBUG=true)."

    def add_arguments(self, parser):
        parser.add_argument("--forcar", action="store_true", help="Carrega mesmo se já houver acolhidas.")

    @transaction.atomic
    def handle(self, *args, **opcoes):
        if not settings.DEBUG:
            raise CommandError("Recusado: a demonstração só pode ser carregada com DEBUG=true.")
        if Acolhida.objects.exists() and not opcoes["forcar"]:
            raise CommandError("Já existem acolhidas cadastradas. Use --forcar para carregar mesmo assim.")

        Usuario = get_user_model()
        usuarios = {}
        for username, nome, sobrenome, funcao, admin, prontuario, financeiro in EQUIPE:
            usuario, criado = Usuario.objects.get_or_create(
                username=username,
                defaults={
                    "first_name": nome,
                    "last_name": sobrenome,
                    "funcao_equipe": funcao,
                    "is_superuser": admin,
                    "is_staff": admin,
                    "pode_acessar_prontuario": prontuario,
                    "pode_acessar_financeiro": financeiro,
                    "email": f"{username}@exemplo.org",
                },
            )
            if criado:
                usuario.set_password(SENHA_DEMONSTRACAO)
                usuario.save()
            usuarios[username] = usuario
        assistente = usuarios["assistente"]
        gestora = usuarios["coordenacao"]

        hoje = timezone.localdate()
        motivos = {m.descricao: m for m in MotivoSaida.objects.all()}
        extras = [
            "Conquista de moradia própria",
            "Retorno à família",
            "Transferência para outro serviço da rede",
            "Desligamento a pedido",
        ]
        for descricao in extras:
            if descricao not in motivos:
                motivos[descricao] = MotivoSaida.objects.create(descricao=descricao)

        for nome, social, nascimento, escolaridade, estado_civil, filhos, passagens in ACOLHIDAS:
            acolhida = Acolhida(
                nome_completo=nome,
                nome_social=social,
                data_nascimento=nascimento,
                idade_informada=None if nascimento else 52,
                escolaridade=escolaridade,
                estado_civil=estado_civil,
                filhos=filhos,
                nacionalidade="Brasileira",
                naturalidade="Montes Claros/MG",
            )
            salvar_com_auditoria(acolhida, assistente)
            for entrada_dias, saida_dias, forma, servico, documentacao, motivos_saida in passagens:
                entrada = hoje - timedelta(days=entrada_dias)
                episodio = abrir_acolhimento(
                    acolhida,
                    {
                        "data_entrada": entrada,
                        "forma_encaminhamento": forma,
                        "servico_encaminhador": servico,
                        "situacao_documentacao": documentacao,
                        "beneficio_social": "Bolsa Família" if filhos else "Nenhum",
                        "data_primeiro_atendimento": entrada,
                        "profissional_responsavel": "Marta Ribeiro",
                        "pessoa_referencia": "Irmã" if filhos else "",
                    },
                    {
                        "relato_inicial": RELATO,
                        "demanda_inicial": "Abrigo, retomada de documentos e apoio para reorganizar a vida.",
                        "situacao_social": "Sem renda fixa; vínculos familiares fragilizados.",
                        "observacoes": "",
                    },
                    assistente,
                )
                # Relatórios dos meses completos em que esteve na Casa (até 4 por passagem).
                fim = hoje - timedelta(days=saida_dias) if saida_dias else hoje
                mes = entrada.replace(day=1)
                feitos = 0
                while mes <= fim.replace(day=1) and feitos < 4:
                    if not (saida_dias is None and mes == hoje.replace(day=1) and entrada_dias % 2 == 0):
                        criar_relatorio(
                            acolhida,
                            mes,
                            {
                                "acompanhamento_realizado": "Escuta individual semanal, participação nas oficinas de geração de renda e grupo de mulheres.",
                                "encaminhamentos": "UBS para consulta clínica; CRAS para atualização do CadÚnico.",
                                "resumo": f"{acolhida.nome_exibicao.split()[0]} segue engajada no acompanhamento, com avanços na organização da documentação e na convivência.",
                            },
                            assistente,
                        )
                        feitos += 1
                    proximo = mes.replace(day=28) + timedelta(days=4)
                    mes = proximo.replace(day=1)
                if saida_dias is not None:
                    registrar_saida(
                        episodio,
                        hoje - timedelta(days=saida_dias),
                        "Saída acompanhada pela equipe técnica, com contrarreferência para a rede.",
                        [motivos[m] for m in motivos_saida],
                        assistente,
                    )
            if entrada_dias % 3 != 1:
                projeto = obter_projeto(acolhida, assistente)
                objetivos = [
                    adicionar_objetivo(projeto, "Emitir a segunda via do RG e do CPF", assistente),
                    adicionar_objetivo(projeto, "Retomar o acompanhamento de saúde na UBS de referência", assistente),
                    adicionar_objetivo(projeto, "Concluir o curso de panificação da Confeitaria", assistente),
                ]
                concluir_objetivo(objetivos[0], assistente)
                if entrada_dias > 150:
                    concluir_objetivo(objetivos[1], assistente)
                    concluir_projeto(projeto, gestora)

        self.stdout.write(self.style.SUCCESS(
            f"Demonstração carregada: {Acolhida.objects.count()} acolhidas e {len(EQUIPE)} contas "
            f"(senha de demonstração no README)."
        ))
