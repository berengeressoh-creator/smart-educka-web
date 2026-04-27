from django.db import migrations, models


def forwards_copy_matiere(apps, schema_editor):
    Cours = apps.get_model("enseignements", "Cours")
    ClasseMatiere = apps.get_model("classes", "Matiere")
    EnseignementMatiere = apps.get_model("enseignements", "Matiere")

    cours_qs = Cours.objects.exclude(matiere__isnull=True)
    for cours in cours_qs.iterator():
        try:
            old_matiere = ClasseMatiere.objects.get(pk=cours.matiere_id)
        except ClasseMatiere.DoesNotExist:
            continue

        new_matiere = EnseignementMatiere.objects.filter(
            libelle_matiere=old_matiere.libelle
        ).first()
        if new_matiere:
            cours.matiere_global_id = new_matiere.id
            cours.save(update_fields=["matiere_global"])


class Migration(migrations.Migration):
    dependencies = [
        ("classes", "0006_alter_classe_prof_principal_delete_scolarite"),
        ("enseignements", "0003_seed_jours_lundi_samedi"),
    ]

    operations = [
        migrations.AddField(
            model_name="cours",
            name="matiere_global",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="cours_programmes_global",
                to="enseignements.matiere",
            ),
        ),
        migrations.RunPython(forwards_copy_matiere, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="cours",
            name="matiere",
        ),
        migrations.RenameField(
            model_name="cours",
            old_name="matiere_global",
            new_name="matiere",
        ),
        migrations.AlterField(
            model_name="cours",
            name="matiere",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="cours_programmes",
                to="enseignements.matiere",
            ),
        ),
    ]
