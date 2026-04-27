from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def seed_day_and_slot_order(apps, schema_editor):
    Jour = apps.get_model("enseignements", "Jour")
    PlageHoraire = apps.get_model("enseignements", "PlageHoraire")

    order_map = {
        "lundi": 1,
        "mardi": 2,
        "mercredi": 3,
        "jeudi": 4,
        "vendredi": 5,
        "samedi": 6,
        "dimanche": 7,
    }
    for jour in Jour.objects.all():
        jour.ordre_jour = order_map.get((jour.jour or "").strip().lower(), 99)
        jour.save(update_fields=["ordre_jour"])

    grouped = {}
    for plage in PlageHoraire.objects.all().order_by("ecole_id", "annee_scolaire_id", "heure_debut"):
        grouped.setdefault((plage.ecole_id, plage.annee_scolaire_id), []).append(plage)
    for items in grouped.values():
        for index, plage in enumerate(items, start=1):
            plage.ordre_creneau = index
            plage.save(update_fields=["ordre_creneau"])


def dedupe_cours_slots(apps, schema_editor):
    Cours = apps.get_model("enseignements", "Cours")
    seen = {}
    duplicates = []
    for cours in Cours.objects.all().order_by("pk"):
        key = (cours.classe_de_cour_id, cours.jour_id, cours.plage_horaire_id)
        if key in seen:
            duplicates.append(cours.pk)
        else:
            seen[key] = cours.pk
    if duplicates:
        Cours.objects.filter(pk__in=duplicates).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("classes", "0007_salledecours_type_salle"),
        ("enseignements", "0015_enseignant_compte_utilisateur_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="cours",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="cours",
            name="date_generation",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="cours",
            name="genere_automatiquement",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="cours",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="cours",
            name="valide_manuellement",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="fairecourens",
            name="actif",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="fairecourens",
            name="nombre_heures_par_semaine",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="jour",
            name="ordre_jour",
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="plagehoraire",
            name="actif",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="plagehoraire",
            name="ordre_creneau",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterModelOptions(
            name="jour",
            options={"ordering": ["ordre_jour", "jour"]},
        ),
        migrations.AlterModelOptions(
            name="plagehoraire",
            options={"ordering": ["ordre_creneau", "heure_debut"]},
        ),
        migrations.CreateModel(
            name="GenerationEmploiDuTempsLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date_generation", models.DateTimeField(default=django.utils.timezone.now)),
                ("total_cours_a_placer", models.PositiveIntegerField(default=0)),
                ("total_cours_places", models.PositiveIntegerField(default=0)),
                ("total_cours_non_places", models.PositiveIntegerField(default=0)),
                ("details_json", models.JSONField(blank=True, default=dict)),
                ("simulation", models.BooleanField(default=False)),
                ("annee_scolaire", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="generation_edt_logs", to="classes.anneescolaire")),
                ("cree_par", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="generation_edt_logs", to=settings.AUTH_USER_MODEL)),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="generation_edt_logs", to="ecoles.ecole")),
            ],
            options={"ordering": ["-date_generation"]},
        ),
        migrations.CreateModel(
            name="DisponibiliteProfesseur",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("disponible", models.BooleanField(default=True)),
                ("annee_scolaire", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="disponibilites_professeurs", to="classes.anneescolaire")),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="disponibilites_professeurs", to="ecoles.ecole")),
                ("plage_horaire", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="disponibilites_professeurs", to="enseignements.plagehoraire")),
                ("professeur", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="disponibilites_timetable", to="enseignements.enseignant")),
                ("jour", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="disponibilites_professeurs", to="enseignements.jour")),
            ],
            options={"ordering": ["professeur__nom_ens", "jour__ordre_jour", "plage_horaire__ordre_creneau", "plage_horaire__heure_debut"]},
        ),
        migrations.CreateModel(
            name="CoursNonPlace",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("raison", models.CharField(max_length=255)),
                ("date_generation", models.DateTimeField(default=django.utils.timezone.now)),
                ("annee_scolaire", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="cours_non_places", to="classes.anneescolaire")),
                ("classe", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cours_non_places", to="classes.classe")),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cours_non_places", to="ecoles.ecole")),
                ("log", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="cours_non_places", to="enseignements.generationemploidutempslog")),
                ("matiere", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="cours_non_places", to="enseignements.matiere")),
                ("professeur", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="cours_non_places", to="enseignements.enseignant")),
            ],
            options={"ordering": ["-date_generation", "classe__libelle", "matiere__libelle_matiere"]},
        ),
        migrations.RunPython(seed_day_and_slot_order, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="disponibiliteprofesseur",
            constraint=models.UniqueConstraint(fields=("annee_scolaire", "professeur", "jour", "plage_horaire"), name="uniq_disponibilite_prof_jour_plage_annee"),
        ),
        migrations.RunPython(dedupe_cours_slots, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="cours",
            constraint=models.UniqueConstraint(fields=("classe_de_cour", "jour", "plage_horaire"), name="uniq_cours_classe_jour_plage"),
        ),
    ]
