from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("classes", "0007_salledecours_type_salle"),
        ("students", "0005_listenoire"),
        ("enseignements", "0004_cours_matiere_global"),
    ]

    operations = [
        migrations.CreateModel(
            name="Evaluation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("libelle_evaluation", models.CharField(max_length=150)),
                (
                    "type_evaluation",
                    models.CharField(
                        choices=[
                            ("DEVOIR", "Devoir"),
                            ("INTERRO", "Interro"),
                            ("COMPOSITION", "Composition"),
                            ("ORAL", "Oral"),
                            ("TP", "TP"),
                            ("AUTRE", "Autre"),
                        ],
                        default="DEVOIR",
                        max_length=30,
                    ),
                ),
                ("coef_evaluation", models.DecimalField(decimal_places=2, default=1, max_digits=6)),
                ("bareme", models.DecimalField(decimal_places=2, default=20, max_digits=6)),
                ("date_evaluation", models.DateField()),
                ("valider_export", models.BooleanField(default=False)),
                (
                    "annee_scolaire",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="evaluations", to="classes.anneescolaire"),
                ),
                (
                    "classe_de_cour",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="evaluations", to="classes.classe"),
                ),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="evaluations", to="ecoles.ecole")),
                (
                    "periode",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="evaluations", to="classes.periode"),
                ),
                (
                    "professeur",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="evaluations",
                        to="enseignements.enseignant",
                    ),
                ),
                (
                    "soumatiere",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="evaluations", to="enseignements.soumatiere"),
                ),
            ],
            options={"ordering": ["-date_evaluation", "libelle_evaluation"]},
        ),
        migrations.CreateModel(
            name="Bulletin",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("moy_generale", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("rang_general", models.PositiveIntegerField(blank=True, null=True)),
                ("appreciation_conseil", models.CharField(blank=True, max_length=255)),
                ("moy_classe", models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True)),
                ("moy_plus_faible", models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True)),
                ("moy_plus_forte", models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True)),
                ("heure_total_absence", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("heure_justifiees", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("heure_non_justifiees", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("verifie_enregistrement", models.BooleanField(default=False)),
                ("verifie_par_eleve", models.BooleanField(default=False)),
                ("synchronisation", models.BooleanField(default=False)),
                (
                    "annee_scolaire",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bulletins", to="classes.anneescolaire"),
                ),
                (
                    "classe_de_cour",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="bulletins", to="classes.classe"),
                ),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="bulletins", to="ecoles.ecole")),
                ("eleve", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="bulletins", to="students.eleve")),
                (
                    "periode",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bulletins", to="classes.periode"),
                ),
            ],
            options={"ordering": ["classe_de_cour", "rang_general", "eleve__nom", "eleve__prenoms"]},
        ),
        migrations.CreateModel(
            name="MoyenneEleve",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("moyenne_matiere", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("coefficient", models.DecimalField(decimal_places=2, default=1, max_digits=6)),
                ("moy_coef", models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ("rang", models.PositiveIntegerField(blank=True, null=True)),
                ("appreciation", models.CharField(blank=True, max_length=255)),
                ("verifie_enregistrement", models.BooleanField(default=False)),
                (
                    "annee_scolaire",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="moyennes_eleves", to="classes.anneescolaire"),
                ),
                (
                    "classe_de_cour",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="moyennes_eleves", to="classes.classe"),
                ),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="moyennes_eleves", to="ecoles.ecole")),
                ("eleve", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="moyennes", to="students.eleve")),
                (
                    "periode",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="moyennes_eleves", to="classes.periode"),
                ),
                (
                    "professeur",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="moyennes_eleves",
                        to="enseignements.enseignant",
                    ),
                ),
                (
                    "soumatiere",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="moyennes", to="enseignements.soumatiere"),
                ),
            ],
            options={"ordering": ["classe_de_cour", "eleve__nom", "soumatiere__libelle_soumatiere"]},
        ),
        migrations.CreateModel(
            name="NoteEvaluation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("note", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                ("coef_evaluation", models.DecimalField(decimal_places=2, default=1, max_digits=6)),
                ("note_coef", models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="notes_evaluations", to="ecoles.ecole")),
                ("eleve", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="notes_evaluations", to="students.eleve")),
                (
                    "evaluation",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="notes", to="enseignements.evaluation"),
                ),
            ],
            options={"ordering": ["evaluation_id", "eleve__nom", "eleve__prenoms"]},
        ),
        migrations.AddConstraint(
            model_name="evaluation",
            constraint=models.UniqueConstraint(
                fields=("ecole", "annee_scolaire", "periode", "classe_de_cour", "soumatiere", "libelle_evaluation", "date_evaluation"),
                name="uniq_evaluation_classe_soumatiere",
            ),
        ),
        migrations.AddConstraint(
            model_name="bulletin",
            constraint=models.UniqueConstraint(
                fields=("ecole", "annee_scolaire", "periode", "classe_de_cour", "eleve"),
                name="uniq_bulletin_eleve_periode",
            ),
        ),
        migrations.AddConstraint(
            model_name="moyenneeleve",
            constraint=models.UniqueConstraint(
                fields=("ecole", "annee_scolaire", "periode", "classe_de_cour", "eleve", "soumatiere"),
                name="uniq_moyenne_eleve_soumatiere",
            ),
        ),
        migrations.AddConstraint(
            model_name="noteevaluation",
            constraint=models.UniqueConstraint(fields=("evaluation", "eleve"), name="uniq_note_par_evaluation"),
        ),
    ]
