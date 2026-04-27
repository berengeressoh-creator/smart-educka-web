from django.db import migrations


def seed_jours(apps, schema_editor):
    Jour = apps.get_model("enseignements", "Jour")
    for libelle in ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]:
        Jour.objects.get_or_create(jour=libelle)


class Migration(migrations.Migration):
    dependencies = [
        ("enseignements", "0002_alter_cours_enseignant"),
    ]

    operations = [
        migrations.RunPython(seed_jours, migrations.RunPython.noop),
    ]
