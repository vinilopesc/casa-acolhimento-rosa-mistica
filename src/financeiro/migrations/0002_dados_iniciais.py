from django.db import migrations

UNIDADES = [
    ("Casa de Acolhimento", "Despesas e receitas da casa de acolhimento das mulheres.", "rosa", 1),
    ("Confeitaria", "Produção e vendas da Confeitaria Rosa Mística.", "ouro", 2),
]

# Lista de "Tipo de pagamento" da planilha CONTROLE FINANCEIRO (aba Planilha2), separada
# entre receitas e despesas, mais duas categorias necessárias para classificar o extrato.
RECEITAS = [
    "Vendas na igreja",
    "Vendas eventos",
    "Vendas no varejo",
    "Vendas por revendedora",
    "Doações recebidas",
]
DESPESAS = [
    "Água",
    "Energia elétrica",
    "Matéria-prima",
    "Embalagens",
    "Folha de pagamento",
    "Plantão fixo",
    "Comissão",
    "Internet",
    "Combustível",
    "Transporte",
    "Gás",
    "Mat. Escritório",
    "Bebidas",
    "Serv. Manut.",
    "Produtos da Casa",
    "Doação p Casa de Acolhimento",
    "Tarifas bancárias",
]


def criar(apps, schema_editor):
    Unidade = apps.get_model("financeiro", "Unidade")
    Categoria = apps.get_model("financeiro", "Categoria")
    ParametrosFolha = apps.get_model("financeiro", "ParametrosFolha")
    for nome, descricao, cor, ordem in UNIDADES:
        Unidade.objects.get_or_create(nome=nome, defaults={"descricao": descricao, "cor": cor, "ordem": ordem})
    for nome in RECEITAS:
        Categoria.objects.get_or_create(nome=nome, tipo="receita")
    for nome in DESPESAS:
        Categoria.objects.get_or_create(nome=nome, tipo="despesa")
    ParametrosFolha.objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("financeiro", "0001_initial")]

    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
