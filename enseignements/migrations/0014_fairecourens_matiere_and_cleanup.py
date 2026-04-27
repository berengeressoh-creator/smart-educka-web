import re
import unicodedata
from collections import defaultdict

import django.db.models.deletion
from django.db import migrations, models


def normalize_label(value):
    text = (value or "").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    text = text.strip().lower()
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def matiere_allowed(matiere_label, niveau_label):
    matiere_label = normalize_label(matiere_label)
    niveau_label = normalize_label(niveau_label)

    if not matiere_label or not niveau_label:
        return True

    if matiere_label == "philosophie":
        return niveau_label.startswith(("1ere", "1re", "tle", "terminale"))

    if matiere_label in {"espagnol", "allemand"}:
        if niveau_label.startswith(("6", "5")):
            return False
        if niveau_label.startswith(("1ere c", "1re c", "1ere d", "1re d", "tle c", "tle d", "terminale c", "terminale d")):
            return False
        return niveau_label.startswith(("4", "3", "2nde", "2nd", "seconde", "1ere a", "1re a", "tle a", "terminale a"))

    return True


def populate_and_cleanup_fairecourens(apps, schema_editor):
    FaireCourEns = apps.get_model("enseignements", "FaireCourEns")

    for row in FaireCourEns.objects.select_related("enseignant__matiere", "classe_de_cour__niveau", "classe_de_cour__annee_scolaire").order_by("id"):
        updated_fields = []
        if row.enseignant_id and getattr(row.enseignant, "matiere_id", None):
            if row.matiere_id != row.enseignant.matiere_id:
                row.matiere_id = row.enseignant.matiere_id
                updated_fields.append("matiere")
        if row.classe_de_cour_id:
            if row.libelle_classe != row.classe_de_cour.libelle:
                row.libelle_classe = row.classe_de_cour.libelle
                updated_fields.append("libelle_classe")
            classe_annee = getattr(getattr(row.classe_de_cour, "annee_scolaire", None), "libelle", "")
            full_label = f"{row.classe_de_cour.libelle} - {row.annee_scolaire or classe_annee}".strip(" -")
            if row.classe_et_annee_scolaire != full_label:
                row.classe_et_annee_scolaire = full_label
                updated_fields.append("classe_et_annee_scolaire")

        if updated_fields:
            row.save(update_fields=updated_fields)

    invalid_ids = []
    grouped = defaultdict(list)
    rows = (
        FaireCourEns.objects.select_related("matiere", "classe_de_cour__niveau")
        .order_by("id")
    )
    for row in rows:
        if row.classe_de_cour_id and row.matiere_id:
            niveau_label = row.classe_de_cour.niveau.libelle if getattr(row.classe_de_cour, "niveau_id", None) else ""
            matiere_label = row.matiere.libelle_matiere if row.matiere_id else ""
            if not matiere_allowed(matiere_label, niveau_label):
                invalid_ids.append(row.id)
                continue
            grouped[(row.classe_de_cour_id, row.matiere_id)].append(row.id)

    if invalid_ids:
        FaireCourEns.objects.filter(id__in=invalid_ids).delete()

    duplicate_ids = []
    for ids in grouped.values():
        if len(ids) > 1:
            duplicate_ids.extend(ids[1:])
    if duplicate_ids:
        FaireCourEns.objects.filter(id__in=duplicate_ids).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("enseignements", "0013_dedupe_global_matieres"),
    ]

    operations = [
        migrations.AddField(
            model_name="fairecourens",
            name="matiere",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="faire_cours", to="enseignements.matiere"),
        ),
        migrations.RunPython(populate_and_cleanup_fairecourens, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="fairecourens",
            constraint=models.UniqueConstraint(
                fields=("classe_de_cour", "matiere"),
                condition=models.Q(classe_de_cour__isnull=False, matiere__isnull=False),
                name="uniq_faire_cours_classe_matiere",
            ),
        ),
    ]
