import re
from collections import defaultdict

from django.db import migrations, models
from django.db.models.functions import Lower


def normalize_label(value):
    text = (value or "").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def merge_class_links(ClasseDeCourSoumatiere, source_soumatiere_id, target_soumatiere_id):
    for link in ClasseDeCourSoumatiere.objects.filter(soumatiere_id=source_soumatiere_id).order_by("id"):
        existing = ClasseDeCourSoumatiere.objects.filter(
            classe_de_cour_id=link.classe_de_cour_id,
            soumatiere_id=target_soumatiere_id,
        ).first()
        if existing:
            updated_fields = []
            if not existing.libelle_soumatiere and link.libelle_soumatiere:
                existing.libelle_soumatiere = link.libelle_soumatiere
                updated_fields.append("libelle_soumatiere")
            if not existing.niveau_id and link.niveau_id:
                existing.niveau_id = link.niveau_id
                updated_fields.append("niveau")
            if updated_fields:
                existing.save(update_fields=updated_fields)
            link.delete()
            continue

        link.soumatiere_id = target_soumatiere_id
        link.save(update_fields=["soumatiere"])


def merge_coefficients(CoefficientSoumatiereNiveau, source_soumatiere_id, target_soumatiere_id):
    for coefficient in CoefficientSoumatiereNiveau.objects.filter(soumatiere_id=source_soumatiere_id).order_by("id"):
        existing = CoefficientSoumatiereNiveau.objects.filter(
            soumatiere_id=target_soumatiere_id,
            niveau_id=coefficient.niveau_id,
        ).first()
        if existing:
            if (existing.coefficient in (None, 0, 1)) and coefficient.coefficient not in (None, 0, 1):
                existing.coefficient = coefficient.coefficient
                existing.actif = coefficient.actif
                existing.save(update_fields=["coefficient", "actif"])
            coefficient.delete()
            continue

        coefficient.soumatiere_id = target_soumatiere_id
        coefficient.save(update_fields=["soumatiere"])


def merge_moyennes(MoyenneEleve, source_soumatiere_id, target_soumatiere_id):
    unique_fields = (
        "ecole_id",
        "annee_scolaire_id",
        "periode_id",
        "classe_de_cour_id",
        "eleve_id",
    )
    for moyenne in MoyenneEleve.objects.filter(soumatiere_id=source_soumatiere_id).order_by("id"):
        filters = {field: getattr(moyenne, field) for field in unique_fields}
        existing = MoyenneEleve.objects.filter(soumatiere_id=target_soumatiere_id, **filters).first()
        if existing:
            updated_fields = []
            if (existing.moyenne_matiere in (None, 0)) and moyenne.moyenne_matiere not in (None, 0):
                existing.moyenne_matiere = moyenne.moyenne_matiere
                updated_fields.append("moyenne_matiere")
            if (existing.coefficient in (None, 0, 1)) and moyenne.coefficient not in (None, 0, 1):
                existing.coefficient = moyenne.coefficient
                updated_fields.append("coefficient")
            if (existing.moy_coef in (None, 0)) and moyenne.moy_coef not in (None, 0):
                existing.moy_coef = moyenne.moy_coef
                updated_fields.append("moy_coef")
            if existing.rang is None and moyenne.rang is not None:
                existing.rang = moyenne.rang
                updated_fields.append("rang")
            if not existing.appreciation and moyenne.appreciation:
                existing.appreciation = moyenne.appreciation
                updated_fields.append("appreciation")
            if not existing.professeur_id and moyenne.professeur_id:
                existing.professeur_id = moyenne.professeur_id
                updated_fields.append("professeur")
            if not existing.verifie_enregistrement and moyenne.verifie_enregistrement:
                existing.verifie_enregistrement = moyenne.verifie_enregistrement
                updated_fields.append("verifie_enregistrement")
            if updated_fields:
                existing.save(update_fields=updated_fields)
            moyenne.delete()
            continue

        moyenne.soumatiere_id = target_soumatiere_id
        moyenne.save(update_fields=["soumatiere"])


def merge_evaluations(Evaluation, NoteEvaluation, source_soumatiere_id, target_soumatiere_id):
    unique_fields = (
        "ecole_id",
        "annee_scolaire_id",
        "periode_id",
        "classe_de_cour_id",
        "libelle_evaluation",
        "date_evaluation",
    )
    for evaluation in Evaluation.objects.filter(soumatiere_id=source_soumatiere_id).order_by("id"):
        filters = {field: getattr(evaluation, field) for field in unique_fields}
        conflict = Evaluation.objects.filter(soumatiere_id=target_soumatiere_id, **filters).first()
        if conflict:
            for note in NoteEvaluation.objects.filter(evaluation_id=evaluation.id).order_by("id"):
                existing_note = NoteEvaluation.objects.filter(
                    evaluation_id=conflict.id,
                    eleve_id=note.eleve_id,
                ).first()
                if existing_note:
                    updated_fields = []
                    if (existing_note.note in (None, 0)) and note.note not in (None, 0):
                        existing_note.note = note.note
                        updated_fields.append("note")
                    if (existing_note.coef_evaluation in (None, 0, 1)) and note.coef_evaluation not in (None, 0, 1):
                        existing_note.coef_evaluation = note.coef_evaluation
                        updated_fields.append("coef_evaluation")
                    if (existing_note.note_coef in (None, 0)) and note.note_coef not in (None, 0):
                        existing_note.note_coef = note.note_coef
                        updated_fields.append("note_coef")
                    if updated_fields:
                        existing_note.save(update_fields=updated_fields)
                    note.delete()
                    continue

                note.evaluation_id = conflict.id
                note.save(update_fields=["evaluation"])

            evaluation.delete()
            continue

        evaluation.soumatiere_id = target_soumatiere_id
        evaluation.save(update_fields=["soumatiere"])


def dedupe_global_matieres(apps, schema_editor):
    Matiere = apps.get_model("enseignements", "Matiere")
    SouMatiere = apps.get_model("enseignements", "SouMatiere")
    Enseignant = apps.get_model("enseignements", "Enseignant")
    Cours = apps.get_model("enseignements", "Cours")
    ClasseDeCourSoumatiere = apps.get_model("enseignements", "ClasseDeCourSoumatiere")
    Evaluation = apps.get_model("enseignements", "Evaluation")
    NoteEvaluation = apps.get_model("enseignements", "NoteEvaluation")
    MoyenneEleve = apps.get_model("enseignements", "MoyenneEleve")
    CoefficientSoumatiereNiveau = apps.get_model("enseignements", "CoefficientSoumatiereNiveau")

    grouped = defaultdict(list)
    for matiere in Matiere.objects.all().order_by("id"):
        grouped[normalize_label(matiere.libelle_matiere).casefold()].append(matiere)

    for items in grouped.values():
        if not items:
            continue

        canonical = sorted(items, key=lambda item: (0 if item.regroupement_id else 1, item.id))[0]
        canonical_fields = []
        canonical_label = normalize_label(canonical.libelle_matiere)
        if canonical.libelle_matiere != canonical_label:
            canonical.libelle_matiere = canonical_label
            canonical_fields.append("libelle_matiere")

        if not canonical.regroupement_id:
            donor_with_group = next((item for item in items if item.regroupement_id), None)
            if donor_with_group:
                canonical.regroupement_id = donor_with_group.regroupement_id
                canonical_fields.append("regroupement")

        if not normalize_label(canonical.libelle_regroupement):
            donor_group_label = next(
                (normalize_label(item.libelle_regroupement) for item in items if normalize_label(item.libelle_regroupement)),
                "",
            )
            if donor_group_label:
                canonical.libelle_regroupement = donor_group_label
                canonical_fields.append("libelle_regroupement")

        if canonical_fields:
            canonical.save(update_fields=canonical_fields)

        target_soumatieres = {
            normalize_label(sou.libelle_soumatiere).casefold(): sou
            for sou in SouMatiere.objects.filter(matiere_id=canonical.id).order_by("id")
        }

        for duplicate in items:
            if duplicate.id == canonical.id:
                continue

            for soumatiere in SouMatiere.objects.filter(matiere_id=duplicate.id).order_by("id"):
                soumatiere_label = normalize_label(soumatiere.libelle_soumatiere)
                target_soumatiere = target_soumatieres.get(soumatiere_label.casefold())

                if target_soumatiere is None:
                    updates = []
                    if soumatiere.libelle_soumatiere != soumatiere_label:
                        soumatiere.libelle_soumatiere = soumatiere_label
                        updates.append("libelle_soumatiere")
                    soumatiere.matiere_id = canonical.id
                    updates.append("matiere")
                    soumatiere.save(update_fields=updates)
                    target_soumatieres[soumatiere_label.casefold()] = soumatiere
                    continue

                merge_class_links(ClasseDeCourSoumatiere, soumatiere.id, target_soumatiere.id)
                merge_coefficients(CoefficientSoumatiereNiveau, soumatiere.id, target_soumatiere.id)
                merge_moyennes(MoyenneEleve, soumatiere.id, target_soumatiere.id)
                merge_evaluations(Evaluation, NoteEvaluation, soumatiere.id, target_soumatiere.id)
                soumatiere.delete()

            Enseignant.objects.filter(matiere_id=duplicate.id).update(matiere_id=canonical.id)
            Cours.objects.filter(matiere_id=duplicate.id).update(matiere_id=canonical.id)
            duplicate.delete()

    for matiere in Matiere.objects.all().order_by("id"):
        updated_fields = []
        canonical_label = normalize_label(matiere.libelle_matiere)
        if matiere.libelle_matiere != canonical_label:
            matiere.libelle_matiere = canonical_label
            updated_fields.append("libelle_matiere")

        canonical_group_label = normalize_label(matiere.libelle_regroupement)
        if matiere.libelle_regroupement != canonical_group_label:
            matiere.libelle_regroupement = canonical_group_label
            updated_fields.append("libelle_regroupement")

        if updated_fields:
            matiere.save(update_fields=updated_fields)


class Migration(migrations.Migration):

    dependencies = [
        ("enseignements", "0012_salairepersonneladministratif"),
    ]

    operations = [
        migrations.RunPython(dedupe_global_matieres, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="matiere",
            name="uniq_matiere_regroupement",
        ),
        migrations.AddConstraint(
            model_name="matiere",
            constraint=models.UniqueConstraint(Lower("libelle_matiere"), name="uniq_matiere_libelle_ci"),
        ),
    ]
