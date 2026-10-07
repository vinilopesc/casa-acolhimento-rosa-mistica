from django.db import migrations


MOTIVOS_INICIAIS = [
    "Reintegração familiar",
    "Encaminhamento para outro serviço",
    "Decisão da acolhida",
    "Outro motivo",
]


def criar_motivos(apps, schema_editor):
    MotivoSaida = apps.get_model("prontuario", "MotivoSaida")
    MotivoSaida.objects.using(schema_editor.connection.alias).bulk_create(
        [MotivoSaida(descricao=descricao) for descricao in MOTIVOS_INICIAIS],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [("prontuario", "0001_initial")]

    operations = [migrations.RunPython(criar_motivos, migrations.RunPython.noop)]
