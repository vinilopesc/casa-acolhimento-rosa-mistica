"""Torna os registros de auditoria imutáveis também no PostgreSQL.

Os modelos já recusam save/delete de registros existentes, mas um UPDATE ou DELETE
direto (QuerySet.update, SQL manual) contornaria essa regra. Os gatilhos abaixo fazem
o próprio banco recusar a operação. Em SQLite (desenvolvimento e testes) nada é criado.
"""

from django.db import migrations

TABELAS = [
    "core_eventoacesso",
    "prontuario_historicoalteracao",
    "prontuario_relatorioversao",
    "financeiro_alteracaofinanceira",
]

FUNCAO = """
CREATE OR REPLACE FUNCTION impedir_alteracao_auditoria() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Registro de auditoria imutável: %% não aceita %%.', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def criar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(FUNCAO)
    for tabela in TABELAS:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {tabela}_imutavel ON {tabela};")
        schema_editor.execute(
            f"CREATE TRIGGER {tabela}_imutavel BEFORE UPDATE OR DELETE ON {tabela} "
            "FOR EACH ROW EXECUTE FUNCTION impedir_alteracao_auditoria();"
        )


def remover(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for tabela in TABELAS:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {tabela}_imutavel ON {tabela};")
    schema_editor.execute("DROP FUNCTION IF EXISTS impedir_alteracao_auditoria();")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
        ("prontuario", "0004_usuario_pode_acessar_financeiro_and_more"),
        ("financeiro", "0002_dados_iniciais"),
    ]

    operations = [migrations.RunPython(criar, remover)]
