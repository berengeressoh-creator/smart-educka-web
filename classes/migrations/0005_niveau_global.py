from django.db import migrations, models


def merge_duplicate_niveaux(apps, schema_editor):
    Niveau = apps.get_model("classes", "Niveau")
    Classe = apps.get_model("classes", "Classe")

    by_label = {}
    for niveau in Niveau.objects.order_by("id"):
        if niveau.libelle not in by_label:
            by_label[niveau.libelle] = niveau.id
            continue

        keeper_id = by_label[niveau.libelle]
        Classe.objects.filter(niveau_id=niveau.id).update(niveau_id=keeper_id)
        Niveau.objects.filter(id=niveau.id).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("classes", "0004_ecoleanneescolaire_and_more"),
    ]

    operations = [
        migrations.RunPython(merge_duplicate_niveaux, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="niveau",
            name="uniq_niveau_ecole",
        ),
        migrations.RemoveField(
            model_name="niveau",
            name="ecole",
        ),
        migrations.AlterField(
            model_name="niveau",
            name="libelle",
            field=models.CharField(max_length=80, unique=True),
        ),
    ]
