from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q, Sum

from students.models import Eleve

from .models import (
    AbsenceEleve,
    Bulletin,
    CoefficientSoumatiereNiveau,
    ConduiteEleve,
    Evaluation,
    MoyenneEleve,
    NoteEvaluation,
    SouMatiere,
)

TWOPLACES = Decimal("0.01")


def _round2(value: Decimal) -> Decimal:
    return value.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _norm_text(text: str) -> str:
    return (
        (text or "")
        .strip()
        .lower()
        .replace("é", "e")
        .replace("è", "e")
        .replace("ê", "e")
        .replace("à", "a")
        .replace("â", "a")
        .replace("î", "i")
        .replace("ï", "i")
        .replace("ô", "o")
        .replace("ù", "u")
        .replace("ç", "c")
    )


def eleves_actifs_qs(*, ecole, annee_scolaire, classe=None):
    qs = Eleve.objects.filter(
        ecole=ecole,
        frais_scolarites__ecole=ecole,
        frais_scolarites__annee_scolaire=annee_scolaire,
        frais_scolarites__actif=True,
    )
    if classe is not None:
        qs = qs.filter(classe=classe)
    return qs.distinct()


def _note_sur_20(note: Decimal, bareme: Decimal) -> Decimal:
    if bareme <= 0:
        return Decimal("0")
    return (note * Decimal("20")) / bareme


def calculer_moyenne_eleve_soumatiere(*, ecole, annee_scolaire, periode, classe, eleve, soumatiere):
    notes = (
        NoteEvaluation.objects.filter(
            ecole=ecole,
            eleve=eleve,
            evaluation__ecole=ecole,
            evaluation__annee_scolaire=annee_scolaire,
            evaluation__periode=periode,
            evaluation__classe_de_cour=classe,
            evaluation__soumatiere=soumatiere,
        )
        .select_related("evaluation")
        .order_by("evaluation__date_evaluation")
    )

    total = Decimal("0")
    total_coef = Decimal("0")
    professeur = None
    for note in notes:
        evaluation = note.evaluation
        coef = evaluation.coef_evaluation or Decimal("1")
        score_20 = _note_sur_20(note.note, evaluation.bareme or Decimal("20"))
        total += score_20 * coef
        total_coef += coef
        if evaluation.professeur_id:
            professeur = evaluation.professeur

    if total_coef <= 0:
        MoyenneEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
            eleve=eleve,
            soumatiere=soumatiere,
        ).delete()
        return None

    moyenne = _round2(total / total_coef)
    coef_matiere = None
    niveau = getattr(classe, "niveau", None)
    if niveau:
        coef_global = (
            CoefficientSoumatiereNiveau.objects.filter(niveau=niveau, soumatiere=soumatiere, actif=True)
            .only("coefficient")
            .first()
        )
        if coef_global:
            coef_matiere = coef_global.coefficient
    if coef_matiere is None:
        niveau_libelle = niveau.libelle if niveau else "Sans niveau"
        raise ValueError(
            f"Coefficient global manquant pour '{soumatiere.libelle_soumatiere}' au niveau '{niveau_libelle}'."
        )

    obj, _ = MoyenneEleve.objects.update_or_create(
        ecole=ecole,
        annee_scolaire=annee_scolaire,
        periode=periode,
        classe_de_cour=classe,
        eleve=eleve,
        soumatiere=soumatiere,
        defaults={
            "moyenne_matiere": moyenne,
            "coefficient": coef_matiere,
            "moy_coef": _round2(moyenne * coef_matiere),
            "professeur": professeur,
        },
    )
    return obj


def calculer_moyennes_classe(*, ecole, annee_scolaire, periode, classe):
    eleves = eleves_actifs_qs(ecole=ecole, annee_scolaire=annee_scolaire, classe=classe).order_by("nom", "prenoms")
    eleve_ids = list(eleves.values_list("id", flat=True))
    soumatieres_ids = list(
        Evaluation.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        )
        .values_list("soumatiere_id", flat=True)
        .distinct()
    )

    conduite_soumatiere = (
        SouMatiere.objects.filter(libelle_soumatiere__iexact="Conduite")
        .select_related("matiere")
        .first()
    )
    if conduite_soumatiere:
        soumatieres_ids.append(conduite_soumatiere.id)
    soumatieres_ids = list(dict.fromkeys(soumatieres_ids))

    if not soumatieres_ids:
        return []

    soumatieres = {s.id: s for s in SouMatiere.objects.filter(id__in=soumatieres_ids)}
    conduite_map = {
        c.eleve_id: c
        for c in ConduiteEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        )
    }
    generated = []
    # Nettoyage des moyennes pour eleves non actifs sur la selection
    if eleve_ids:
        MoyenneEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).exclude(eleve_id__in=eleve_ids).delete()
    else:
        MoyenneEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).delete()

    for eleve in eleves:
        for soumatiere_id in soumatieres_ids:
            soumatiere = soumatieres.get(soumatiere_id)
            if not soumatiere:
                continue
            if conduite_soumatiere and soumatiere.id == conduite_soumatiere.id:
                conduite = conduite_map.get(eleve.id)
                if not conduite:
                    MoyenneEleve.objects.filter(
                        ecole=ecole,
                        annee_scolaire=annee_scolaire,
                        periode=periode,
                        classe_de_cour=classe,
                        eleve=eleve,
                        soumatiere=soumatiere,
                    ).delete()
                    continue
                coef_matiere = None
                niveau = getattr(classe, "niveau", None)
                if niveau:
                    coef_global = (
                        CoefficientSoumatiereNiveau.objects.filter(niveau=niveau, soumatiere=soumatiere, actif=True)
                        .only("coefficient")
                        .first()
                    )
                    if coef_global:
                        coef_matiere = coef_global.coefficient
                if coef_matiere is None:
                    niveau_libelle = niveau.libelle if niveau else "Sans niveau"
                    raise ValueError(
                        f"Coefficient global manquant pour '{soumatiere.libelle_soumatiere}' au niveau '{niveau_libelle}'."
                    )
                moyenne_obj, _ = MoyenneEleve.objects.update_or_create(
                    ecole=ecole,
                    annee_scolaire=annee_scolaire,
                    periode=periode,
                    classe_de_cour=classe,
                    eleve=eleve,
                    soumatiere=soumatiere,
                    defaults={
                        "moyenne_matiere": _round2(conduite.note),
                        "coefficient": coef_matiere,
                        "moy_coef": _round2(conduite.note * coef_matiere),
                        "appreciation": conduite.appreciation or "",
                        "professeur": None,
                    },
                )
                generated.append(moyenne_obj)
                continue
            moyenne = calculer_moyenne_eleve_soumatiere(
                ecole=ecole,
                annee_scolaire=annee_scolaire,
                periode=periode,
                classe=classe,
                eleve=eleve,
                soumatiere=soumatiere,
            )
            if moyenne:
                generated.append(moyenne)
    return generated


@transaction.atomic
def generer_bulletins_classe(*, ecole, annee_scolaire, periode, classe):
    calculer_moyennes_classe(ecole=ecole, annee_scolaire=annee_scolaire, periode=periode, classe=classe)

    eleves = eleves_actifs_qs(ecole=ecole, annee_scolaire=annee_scolaire, classe=classe).order_by("nom", "prenoms")
    eleve_ids = list(eleves.values_list("id", flat=True))
    if eleve_ids:
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).exclude(eleve_id__in=eleve_ids).delete()
    else:
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).delete()
    niveau_label = _norm_text(getattr(getattr(classe, "niveau", None), "libelle", ""))
    is_first_cycle = (
        niveau_label.startswith(("6", "5", "4", "3"))
        or "6e" in niveau_label
        or "5e" in niveau_label
        or "4e" in niveau_label
        or "3e" in niveau_label
    )
    absences_rows = (
        AbsenceEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
            eleve_id__in=eleve_ids,
        )
        .values("eleve_id")
        .annotate(
            total=Sum("heures"),
            justifiees=Sum("heures", filter=Q(est_justifiee=True)),
            non_justifiees=Sum("heures", filter=Q(est_justifiee=False)),
        )
    )
    abs_map = {r["eleve_id"]: r for r in absences_rows}
    for eleve in eleves:
        moyennes = list(
            MoyenneEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=annee_scolaire,
                periode=periode,
                classe_de_cour=classe,
                eleve=eleve,
            ).select_related("soumatiere__matiere")
        )

        # Regle de calcul identique au bulletin imprime:
        # - Francais (6e-3e): utiliser Composition + Orthographe-Grammaire + Expression Orale
        # - autres matieres: utiliser la sous-matiere principale (libelle == matiere), sinon la 1re
        mat_map = {}
        for m in moyennes:
            matiere = m.soumatiere.matiere if m.soumatiere_id else None
            mat_key = matiere.id if matiere else f"SM-{m.soumatiere_id}"
            bucket = mat_map.setdefault(
                mat_key,
                {
                    "matiere_label": matiere.libelle_matiere if matiere else (m.soumatiere.libelle_soumatiere if m.soumatiere_id else ""),
                    "subs": [],
                },
            )
            bucket["subs"].append(m)

        somme_points = Decimal("0")
        somme_coef = Decimal("0")
        wanted_fr = {"composition francaise", "orthographe-grammaire", "expression orale"}

        for item in mat_map.values():
            mat_label = _norm_text(item["matiere_label"])
            subs = item["subs"]

            if mat_label == "francais" and is_first_cycle:
                trio = [s for s in subs if _norm_text(s.soumatiere.libelle_soumatiere) in wanted_fr]
                if trio:
                    trio_coef = sum([s.coefficient for s in trio], Decimal("0"))
                    trio_points = sum([s.moyenne_matiere * s.coefficient for s in trio], Decimal("0"))
                    if trio_coef > 0:
                        moyenne_fr = trio_points / trio_coef
                        somme_points += moyenne_fr * trio_coef
                        somme_coef += trio_coef
                    continue

            main_sub = None
            for s in subs:
                if _norm_text(s.soumatiere.libelle_soumatiere) == mat_label:
                    main_sub = s
                    break
            if main_sub is None and subs:
                main_sub = subs[0]
            if main_sub:
                somme_points += main_sub.moyenne_matiere * main_sub.coefficient
                somme_coef += main_sub.coefficient

        moyenne_generale = _round2(somme_points / somme_coef) if somme_coef > 0 else Decimal("0")
        abs_row = abs_map.get(eleve.id, {})
        h_total = _round2(abs_row.get("total") or Decimal("0"))
        h_just = _round2(abs_row.get("justifiees") or Decimal("0"))
        h_non = _round2(abs_row.get("non_justifiees") or Decimal("0"))

        Bulletin.objects.update_or_create(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
            eleve=eleve,
            defaults={
                "moy_generale": moyenne_generale,
                "heure_total_absence": h_total,
                "heure_justifiees": h_just,
                "heure_non_justifiees": h_non,
            },
        )

    bulletins = list(
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).order_by("-moy_generale", "eleve__nom", "eleve__prenoms")
    )

    last_moyenne = None
    current_rank = 0
    for idx, bulletin in enumerate(bulletins, start=1):
        if last_moyenne is None or bulletin.moy_generale != last_moyenne:
            current_rank = idx
            last_moyenne = bulletin.moy_generale
        bulletin.rang_general = current_rank
        bulletin.save(update_fields=["rang_general"])

    if bulletins:
        moyennes = [b.moy_generale for b in bulletins]
        moy_classe = _round2(sum(moyennes) / Decimal(len(moyennes)))
        moy_plus_forte = max(moyennes)
        moy_plus_faible = min(moyennes)
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour=classe,
        ).update(
            moy_classe=moy_classe,
            moy_plus_forte=moy_plus_forte,
            moy_plus_faible=moy_plus_faible,
        )

    return Bulletin.objects.filter(
        ecole=ecole,
        annee_scolaire=annee_scolaire,
        periode=periode,
        classe_de_cour=classe,
    ).order_by("rang_general", "eleve__nom", "eleve__prenoms")
