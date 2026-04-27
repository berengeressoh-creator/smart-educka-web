from collections import Counter, defaultdict

from django.db import migrations, models


def forwards_copy_coefficients(apps, schema_editor):
    ClasseDeCourSoumatiere = apps.get_model("enseignements", "ClasseDeCourSoumatiere")
    CoefficientSoumatiereNiveau = apps.get_model("enseignements", "CoefficientSoumatiereNiveau")

    grouped = defaultdict(list)
    for row in (
        ClasseDeCourSoumatiere.objects.exclude(niveau__isnull=True)
        .exclude(soumatiere__isnull=True)
        .values_list("soumatiere_id", "niveau_id", "coef_matiere")
    ):
        soumatiere_id, niveau_id, coef_matiere = row
        grouped[(soumatiere_id, niveau_id)].append(coef_matiere)

    for (soumatiere_id, niveau_id), coefs in grouped.items():
        if not coefs:
            continue
        c = Counter(coefs)
        # mode du coefficient; en cas d'egalite, garder le plus eleve
        coefficient = sorted(c.items(), key=lambda x: (x[1], x[0]))[-1][0]
        CoefficientSoumatiereNiveau.objects.update_or_create(
            soumatiere_id=soumatiere_id,
            niveau_id=niveau_id,
            defaults={"coefficient": coefficient, "actif": True},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("enseignements", "0005_evaluations_notes_moyennes_bulletins"),
    ]

    operations = [
        migrations.CreateModel(
            name="CoefficientSoumatiereNiveau",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("coefficient", models.DecimalField(decimal_places=2, default=1, max_digits=6)),
                ("actif", models.BooleanField(default=True)),
                (
                    "niveau",
                    models.ForeignKey(on_delete=models.CASCADE, related_name="coefficients_soumatieres", to="classes.niveau"),
                ),
                (
                    "soumatiere",
                    models.ForeignKey(on_delete=models.CASCADE, related_name="coefficients_niveau", to="enseignements.soumatiere"),
                ),
            ],
            options={"ordering": ["niveau__libelle", "soumatiere__libelle_soumatiere"]},
        ),
        migrations.AddConstraint(
            model_name="coefficientsoumatiereniveau",
            constraint=models.UniqueConstraint(fields=("soumatiere", "niveau"), name="uniq_coef_soumatiere_niveau_global"),
        ),
        migrations.RunPython(forwards_copy_coefficients, migrations.RunPython.noop),
    ]
