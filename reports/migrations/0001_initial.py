# Generated manually for the Rapports DRENA module.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("classes", "0001_initial"),
        ("ecoles", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="DrenaExamResult",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "exam_type",
                    models.CharField(
                        choices=[
                            ("BEPC_BLANC", "BEPC blanc"),
                            ("BAC_BLANC", "Baccalaureat blanc"),
                            ("BEPC_NORMAL", "BEPC session normale"),
                            ("BAC_NORMAL", "Baccalaureat session normale"),
                        ],
                        max_length=20,
                    ),
                ),
                ("serie", models.CharField(blank=True, default="", max_length=20)),
                ("candidats_inscrits", models.PositiveIntegerField(default=0)),
                ("candidats_presents", models.PositiveIntegerField(default=0)),
                ("candidats_admis", models.PositiveIntegerField(default=0)),
                ("ivoiriens", models.PositiveIntegerField(default=0)),
                ("etrangers", models.PositiveIntegerField(default=0)),
                ("garcons", models.PositiveIntegerField(default=0)),
                ("filles", models.PositiveIntegerField(default=0)),
                ("observation", models.CharField(blank=True, default="", max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "annee_scolaire",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="drena_exam_results", to="classes.anneescolaire"),
                ),
                (
                    "ecole",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="drena_exam_results", to="ecoles.ecole"),
                ),
            ],
            options={
                "ordering": ["exam_type", "serie"],
            },
        ),
        migrations.AddConstraint(
            model_name="drenaexamresult",
            constraint=models.UniqueConstraint(
                fields=("ecole", "annee_scolaire", "exam_type", "serie"),
                name="uniq_drena_exam_result",
            ),
        ),
    ]
