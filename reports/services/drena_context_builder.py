import logging
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Avg, Sum

from classes.models import AnneeScolaire, Classe, Periode
from enseignements.models import (
    AbsenceEleve,
    Bulletin,
    ConduiteEleve,
    Enseignant,
    PersonnelAdministratif,
)
from paiements.models import Paiement
from reports.models import DrenaExamResult
from students.models import Eleve

logger = logging.getLogger(__name__)

TRIMESTER_LABELS = {
    "T1": "1er trimestre",
    "T2": "2e trimestre",
    "T3": "3e trimestre et fin d'annee",
}


def clean_text(value, default="Neant"):
    text = str(value or "").strip()
    return text if text else default


def zero(value):
    return value or 0


def quantize(value):
    if value is None:
        return Decimal("0.00")
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def percent(part, total):
    if not total:
        return Decimal("0.00")
    return quantize((Decimal(part) * Decimal("100")) / Decimal(total))


def sanitize_filename_part(value):
    normalized = unicodedata.normalize("NFKD", str(value or "rapport"))
    ascii_value = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    safe = "".join(ch if ch.isalnum() else "_" for ch in ascii_value.lower())
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "rapport"


def drena_report_filename(ecole, annee_scolaire, trimestre, extension="docx"):
    school = sanitize_filename_part(getattr(ecole, "nom_reduit", "") or getattr(ecole, "nom_ecole", "ecole"))
    year = sanitize_filename_part(getattr(annee_scolaire, "libelle", annee_scolaire))
    if trimestre == "T3":
        prefix = "rapport_drena_T3_fin_annee"
    else:
        prefix = f"rapport_drena_{trimestre}"
    return f"{prefix}_{school}_{year}.{extension}"


def get_period_for_trimester(ecole, trimestre):
    order = {"T1": 1, "T2": 2, "T3": 3}.get(trimestre)
    if not order:
        return None

    periode = Periode.objects.filter(ecole=ecole, ordre=order).order_by("ordre", "id").first()
    if periode:
        return periode

    fragments = {
        "T1": ("1", "premier", "1er"),
        "T2": ("2", "deuxieme", "deuxième"),
        "T3": ("3", "troisieme", "troisième"),
    }[trimestre]
    for candidate in Periode.objects.filter(ecole=ecole).order_by("ordre", "id"):
        label = (candidate.libelle or "").lower()
        if any(fragment in label for fragment in fragments):
            return candidate
    return None


def cycle_label(classe):
    raw = (getattr(classe, "cycle", "") or "").upper()
    if raw == "COLLEGE":
        return "Premier cycle"
    if raw == "LYCEE":
        return "Second cycle"
    return clean_text(raw.title() if raw else "", "Autre")


def student_cycle(eleve):
    return cycle_label(eleve.classe) if getattr(eleve, "classe", None) else "Autre"


def is_female(value):
    return str(value or "").strip().lower().startswith(("f", "mme", "mlle"))


def is_male(value):
    return str(value or "").strip().lower().startswith(("m", "h"))


def status_bucket(moyenne):
    moyenne = moyenne or Decimal("0")
    if moyenne >= Decimal("10"):
        return "admis"
    if moyenne >= Decimal("8.5"):
        return "redoublants"
    return "exclus"


def _school_identity(ecole):
    return [
        ("DRENA", clean_text(getattr(ecole, "dren", ""))),
        ("Nom de l'etablissement", clean_text(getattr(ecole, "nom_ecole", ""))),
        ("Numero autorisation de creation", "Neant"),
        ("Numero autorisation d'ouverture", "Neant"),
        ("Numero autorisation de reconnaissance", "Neant"),
        ("Code etablissement", clean_text(getattr(ecole, "code_ecole", "") or getattr(ecole, "code_unique", ""))),
        ("Numero compte bancaire", "Neant"),
        ("Numero compte contribuable", "Neant"),
        ("Numero registre de commerce", "Neant"),
        ("Numero CNPS employeur", "Neant"),
        ("Regime d'imposition", "Neant"),
        ("Localite", clean_text(getattr(ecole, "ville", ""))),
        ("Situation geographique", clean_text(getattr(ecole, "situation_geographique", ""))),
        ("Contacts", clean_text(getattr(ecole, "contacts_telephoniques", ""))),
        ("Email", clean_text(getattr(ecole, "email_ecole", ""))),
        ("Promoteur", clean_text(getattr(ecole, "sigle_ecole", ""))),
        ("Contacts promoteur", "Neant"),
        ("Directeur des Etudes", clean_text(getattr(ecole, "directeur_des_etudes", ""))),
        ("Autorisation d'enseigner", "Neant"),
        ("Autorisation de diriger", "Neant"),
        ("Contacts Directeur des Etudes", clean_text(getattr(ecole, "contacts_telephoniques", ""))),
    ]


def _student_row(eleve, bulletin=None, annual=None):
    classe = getattr(eleve, "classe", None)
    moyenne = getattr(bulletin, "moy_generale", None)
    rang = getattr(bulletin, "rang_general", None)
    if annual:
        moyenne = annual.get("moyenne")
        rang = annual.get("rang")
    return {
        "etablissement": clean_text(getattr(eleve.ecole, "nom_ecole", "")),
        "matricule": clean_text(eleve.matricule),
        "nom_complet": f"{clean_text(eleve.nom, '')} {clean_text(eleve.prenoms, '')}".strip() or "Neant",
        "date_naissance": eleve.date_naissance.strftime("%d/%m/%Y") if eleve.date_naissance else "Neant",
        "genre": eleve.get_sexe_display() if getattr(eleve, "sexe", "") else "Neant",
        "genre_code": getattr(eleve, "sexe", "") or "",
        "nationalite": clean_text(eleve.nationalite),
        "redoublant": eleve.get_qualite_display() if getattr(eleve, "qualite", "") else "Neant",
        "statut": eleve.get_statut_display() if getattr(eleve, "statut", "") else "Neant",
        "decision_affectation": "Neant",
        "lv2": clean_text(eleve.lv2),
        "moyenne": quantize(moyenne),
        "rang": rang or "Neant",
        "classe": clean_text(getattr(classe, "libelle", "")),
        "niveau": clean_text(getattr(getattr(classe, "niveau", None), "libelle", "") or getattr(eleve, "niveau", "")),
        "cycle": student_cycle(eleve),
        "observations": clean_text(getattr(bulletin, "appreciation_conseil", "") if bulletin else ""),
    }


def _annual_results(ecole, annee_scolaire, classes, eleves):
    classe_ids = [classe.id for classe in classes]
    eleve_ids = [eleve.id for eleve in eleves]
    bulletins = list(
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=eleve_ids,
        )
        .select_related("eleve", "classe_de_cour", "periode")
        .order_by("classe_de_cour__libelle", "eleve__nom", "periode__ordre")
    )
    grouped = defaultdict(list)
    for bulletin in bulletins:
        grouped[(bulletin.classe_de_cour_id, bulletin.eleve_id)].append(bulletin)

    annual_by_student = {}
    class_grouped = defaultdict(list)
    for (classe_id, eleve_id), rows in grouped.items():
        moyenne = sum((row.moy_generale or Decimal("0")) for row in rows) / Decimal(len(rows) or 1)
        data = {"moyenne": quantize(moyenne), "rang": None, "classe_id": classe_id}
        annual_by_student[eleve_id] = data
        class_grouped[classe_id].append((eleve_id, data["moyenne"]))

    for classe_id, rows in class_grouped.items():
        rows.sort(key=lambda item: (-item[1], item[0]))
        previous = None
        current_rank = 0
        for index, (eleve_id, moyenne) in enumerate(rows, start=1):
            if previous is None or moyenne != previous:
                current_rank = index
                previous = moyenne
            annual_by_student[eleve_id]["rang"] = current_rank
    return annual_by_student


def _build_school_results(ecole, annee_scolaire, periode, classes, eleves, annual_by_student=None):
    classe_ids = [classe.id for classe in classes]
    eleve_ids = [eleve.id for eleve in eleves]
    bulletins = list(
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=eleve_ids,
        )
        .select_related("eleve", "classe_de_cour", "classe_de_cour__niveau")
        .order_by("classe_de_cour__libelle", "rang_general", "eleve__nom", "eleve__prenoms")
    )
    bulletins_by_student = {bulletin.eleve_id: bulletin for bulletin in bulletins}
    classified_ids = set(bulletins_by_student)

    moyenne_etablissement = (
        sum((b.moy_generale or Decimal("0")) for b in bulletins) / Decimal(len(bulletins))
        if bulletins
        else Decimal("0")
    )
    admitted = sum(1 for b in bulletins if (b.moy_generale or Decimal("0")) >= Decimal("10"))
    repeat = sum(1 for b in bulletins if Decimal("8.5") <= (b.moy_generale or Decimal("0")) < Decimal("10"))
    excluded = sum(1 for b in bulletins if (b.moy_generale or Decimal("0")) < Decimal("8.5"))

    summary = {
        "nb_classes": len(classes),
        "effectif_total": len(eleves),
        "classes": len(bulletins),
        "non_classes": max(len(eleves) - len(bulletins), 0),
        "moyenne_10": admitted,
        "moyenne_85_10": repeat,
        "moyenne_moins_85": excluded,
        "moyenne_etablissement": quantize(moyenne_etablissement),
        "pct_admis": percent(admitted, len(bulletins)),
        "pct_redoublants": percent(repeat, len(bulletins)),
        "pct_exclus": percent(excluded, len(bulletins)),
    }

    levels = {}
    admission_gender = {}
    for classe in classes:
        level = clean_text(getattr(classe.niveau, "libelle", ""))
        levels.setdefault(
            level,
            {
                "niveau": level,
                "cycle": cycle_label(classe),
                "nb_classes": 0,
                "garcons": 0,
                "filles": 0,
                "total": 0,
                "classes": 0,
                "non_classes": 0,
                "admis": 0,
                "redoublants": 0,
                "exclus": 0,
            },
        )["nb_classes"] += 1

    for eleve in eleves:
        level = clean_text(getattr(getattr(eleve.classe, "niveau", None), "libelle", "") or getattr(eleve, "niveau", ""))
        item = levels.setdefault(
            level,
            {
                "niveau": level,
                "cycle": student_cycle(eleve),
                "nb_classes": 0,
                "garcons": 0,
                "filles": 0,
                "total": 0,
                "classes": 0,
                "non_classes": 0,
                "admis": 0,
                "redoublants": 0,
                "exclus": 0,
            },
        )
        if eleve.sexe == "F":
            item["filles"] += 1
        else:
            item["garcons"] += 1
        item["total"] += 1
        if eleve.id not in classified_ids:
            item["non_classes"] += 1

    for bulletin in bulletins:
        eleve = bulletin.eleve
        level = clean_text(getattr(getattr(bulletin.classe_de_cour, "niveau", None), "libelle", ""))
        item = levels.setdefault(level, {"niveau": level, "cycle": student_cycle(eleve)})
        item["classes"] = item.get("classes", 0) + 1
        bucket = status_bucket(bulletin.moy_generale)
        item[bucket] = item.get(bucket, 0) + 1

        gender_key = "filles" if eleve.sexe == "F" else "garcons"
        gender_stats = admission_gender.setdefault(
            level,
            {
                "niveau": level,
                "admis_garcons": 0,
                "admis_filles": 0,
                "redoublants_garcons": 0,
                "redoublants_filles": 0,
                "exclus_garcons": 0,
                "exclus_filles": 0,
            },
        )
        gender_stats[f"{bucket}_{gender_key}"] += 1

    level_rows = sorted(levels.values(), key=lambda row: row["niveau"])
    admission_gender_rows = sorted(admission_gender.values(), key=lambda row: row["niveau"])

    majors = []
    seen_classes = set()
    for bulletin in bulletins:
        if bulletin.classe_de_cour_id in seen_classes:
            continue
        seen_classes.add(bulletin.classe_de_cour_id)
        majors.append(_student_row(bulletin.eleve, bulletin))

    student_rows = [_student_row(eleve, bulletins_by_student.get(eleve.id)) for eleve in eleves]
    annual_rows = []
    annual_summary = None
    annual_major_rows = []
    if annual_by_student is not None:
        annual_rows = [_student_row(eleve, annual=annual_by_student.get(eleve.id)) for eleve in eleves]
        annual_classified = [row for row in annual_rows if row["moyenne"] is not None]
        admitted_a = sum(1 for row in annual_classified if row["moyenne"] >= Decimal("10"))
        repeat_a = sum(1 for row in annual_classified if Decimal("8.5") <= row["moyenne"] < Decimal("10"))
        excluded_a = sum(1 for row in annual_classified if row["moyenne"] < Decimal("8.5"))
        annual_summary = {
            "effectif_total": len(eleves),
            "classes": len(annual_classified),
            "non_classes": max(len(eleves) - len(annual_classified), 0),
            "admis": admitted_a,
            "redoublants": repeat_a,
            "exclus": excluded_a,
            "pct_admis": percent(admitted_a, len(annual_classified)),
        }
        by_class = {}
        for row in annual_rows:
            if row["rang"] != "Neant" and row["classe"] not in by_class:
                by_class[row["classe"]] = row
        annual_major_rows = [by_class[key] for key in sorted(by_class)]

    return {
        "summary": summary,
        "level_rows": level_rows,
        "admission_gender_rows": admission_gender_rows,
        "major_rows": majors,
        "student_rows": student_rows,
        "annual_rows": annual_rows,
        "annual_summary": annual_summary,
        "annual_major_rows": annual_major_rows,
    }


def _build_effectifs(classes, eleves):
    by_level = {}
    by_birth_year = {}
    boursiers = []
    for classe in classes:
        level = clean_text(getattr(classe.niveau, "libelle", ""))
        by_level.setdefault(
            level,
            {
                "niveau": level,
                "cycle": cycle_label(classe),
                "nb_classes": 0,
                "garcons": 0,
                "filles": 0,
                "total": 0,
                "ivoiriens": 0,
                "etrangers": 0,
                "redoublants": 0,
                "non_redoublants": 0,
            },
        )["nb_classes"] += 1

    for eleve in eleves:
        classe = eleve.classe
        level = clean_text(getattr(getattr(classe, "niveau", None), "libelle", "") or getattr(eleve, "niveau", ""))
        item = by_level.setdefault(
            level,
            {
                "niveau": level,
                "cycle": student_cycle(eleve),
                "nb_classes": 0,
                "garcons": 0,
                "filles": 0,
                "total": 0,
                "ivoiriens": 0,
                "etrangers": 0,
                "redoublants": 0,
                "non_redoublants": 0,
            },
        )
        if eleve.sexe == "F":
            item["filles"] += 1
        else:
            item["garcons"] += 1
        item["total"] += 1
        if str(eleve.nationalite or "").strip().lower() in {"ivoirienne", "ivoirien", "cote d'ivoire", "côte d'ivoire"}:
            item["ivoiriens"] += 1
        else:
            item["etrangers"] += 1
        if eleve.qualite == "REDOUBLANT":
            item["redoublants"] += 1
        else:
            item["non_redoublants"] += 1

        if eleve.date_naissance:
            birth = by_birth_year.setdefault(eleve.date_naissance.year, {"annee": eleve.date_naissance.year, "garcons": 0, "filles": 0, "total": 0})
            if eleve.sexe == "F":
                birth["filles"] += 1
            else:
                birth["garcons"] += 1
            birth["total"] += 1
        if eleve.regime in {"BOURSIER", "DEMI_BOURSIER"}:
            boursiers.append(_student_row(eleve))

    totals_by_cycle = defaultdict(lambda: {"cycle": "", "nb_classes": 0, "garcons": 0, "filles": 0, "total": 0})
    for row in by_level.values():
        item = totals_by_cycle[row["cycle"]]
        item["cycle"] = row["cycle"]
        item["nb_classes"] += row["nb_classes"]
        item["garcons"] += row["garcons"]
        item["filles"] += row["filles"]
        item["total"] += row["total"]

    return {
        "by_level": sorted(by_level.values(), key=lambda row: row["niveau"]),
        "birth_year_rows": [by_birth_year[key] for key in sorted(by_birth_year)],
        "boursiers": boursiers,
        "cycle_totals": sorted(totals_by_cycle.values(), key=lambda row: row["cycle"]),
    }


def _build_staff(ecole):
    admins = list(PersonnelAdministratif.objects.filter(ecole=ecole, actif=True).select_related("fonction_admin"))
    teachers = list(Enseignant.objects.filter(ecole=ecole).select_related("matiere"))

    admin_rows = []
    for staff in admins:
        admin_rows.append(
            {
                "matricule": clean_text(staff.matricule_personnel),
                "nom": clean_text(staff.nom_et_prenoms_personnel or f"{staff.nom_personnel} {staff.prenoms_personnel}".strip()),
                "fonction": clean_text(getattr(staff.fonction_admin, "libelle_fonction", "")),
                "sexe": clean_text(staff.sexe_en_texte),
                "contact": clean_text(staff.telephone_personnel1),
            }
        )

    discipline_map = {}
    teacher_rows = []
    for teacher in teachers:
        discipline = clean_text(getattr(getattr(teacher, "matiere", None), "libelle_matiere", "") or teacher.libelle_matiere)
        row = discipline_map.setdefault(discipline, {"discipline": discipline, "femmes": 0, "hommes": 0, "total": 0, "besoins": 0})
        if is_female(teacher.sexe_ens or teacher.libelle_sexe_ens):
            row["femmes"] += 1
        else:
            row["hommes"] += 1
        row["total"] += 1
        teacher_rows.append(
            {
                "matricule": clean_text(teacher.matricule_ens),
                "nom": clean_text(str(teacher)),
                "discipline": discipline,
                "sexe": clean_text(teacher.libelle_sexe_ens or teacher.sexe_ens),
                "contact": clean_text(teacher.contact_ens),
                "type": clean_text(teacher.type_prof_en_texte or teacher.type_prof_en_combo),
            }
        )

    service_rows = [
        {
            "emploi": label,
            "femmes": sum(1 for p in admins if label.lower() in clean_text(getattr(p.fonction_admin, "libelle_fonction", ""), "").lower() and is_female(p.sexe_en_texte)),
            "hommes": sum(1 for p in admins if label.lower() in clean_text(getattr(p.fonction_admin, "libelle_fonction", ""), "").lower() and is_male(p.sexe_en_texte)),
            "besoins": 0,
        }
        for label in ["Secretaire", "Informaticien", "Laborantin", "Reprographe", "Bibliothecaire", "Vaguemestre", "Gardiens", "Manoeuvres", "Autres"]
    ]
    for row in service_rows:
        row["total"] = row["femmes"] + row["hommes"]

    return {
        "admin_rows": admin_rows,
        "teacher_rows": teacher_rows,
        "discipline_rows": sorted(discipline_map.values(), key=lambda row: row["discipline"]),
        "service_rows": service_rows,
        "admin_summary": {
            "femmes": sum(1 for staff in admins if is_female(staff.sexe_en_texte)),
            "hommes": sum(1 for staff in admins if is_male(staff.sexe_en_texte)),
            "total": len(admins),
            "besoins": 0,
        },
    }


def _empty_social_context(level_rows, trimestre):
    social_level_rows = []
    for row in level_rows:
        item = {
            "niveau": row["niveau"],
            "grossesses": 0,
            "abandons": 0,
            "deces": 0,
            "autres": 0,
        }
        if trimestre == "T3":
            item.update({"rappel_t1": 0, "rappel_t2": 0, "t3": 0, "total_general": 0})
        social_level_rows.append(item)
    return {
        "conseil_interieur": [],
        "conseil_discipline": [],
        "activites_parascolaires": [],
        "cas_sociaux": social_level_rows,
        "deces": [],
    }


def _build_finances(ecole, annee_scolaire):
    total = Paiement.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire).aggregate(total=Sum("montant"))["total"]
    return {"total_paiements": total or 0}


def _exam_result_row(result, default_label=None):
    label = result.serie or default_label or result.get_exam_type_display()
    presents = result.candidats_presents or 0
    pct = percent(result.candidats_admis or 0, presents)
    return [
        label,
        result.candidats_inscrits,
        result.candidats_presents,
        result.candidats_admis,
        result.ivoiriens,
        result.etrangers,
        result.garcons,
        result.filles,
        pct,
    ]


def _build_exam_results(ecole, annee_scolaire):
    rows = defaultdict(list)
    for result in DrenaExamResult.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire).order_by("exam_type", "serie"):
        rows[result.exam_type].append(_exam_result_row(result))

    bac_defaults = [["A1", 0, 0, 0, 0, 0, 0, 0, 0], ["A2", 0, 0, 0, 0, 0, 0, 0, 0], ["C", 0, 0, 0, 0, 0, 0, 0, 0], ["D", 0, 0, 0, 0, 0, 0, 0, 0]]
    return {
        "bepc_blanc": rows["BEPC_BLANC"] or [["BEPC blanc", 0, 0, 0, 0, 0, 0, 0, 0]],
        "bac_blanc": rows["BAC_BLANC"] or bac_defaults,
        "bepc_normal": rows["BEPC_NORMAL"] or [["BEPC session normale", 0, 0, 0, 0, 0, 0, 0, 0]],
        "bac_normal": rows["BAC_NORMAL"] or bac_defaults,
    }


def build_drena_context(ecole, annee_scolaire, trimestre):
    if trimestre not in TRIMESTER_LABELS:
        raise ValueError("Trimestre invalide.")
    if not ecole:
        raise ValueError("Aucune ecole active.")
    if not annee_scolaire:
        raise ValueError("Aucune annee scolaire selectionnee.")

    periode = get_period_for_trimester(ecole, trimestre)
    if not periode:
        raise ValueError(f"Aucune periode correspondant au {TRIMESTER_LABELS[trimestre]} n'existe pour cette ecole.")

    try:
        classes = list(
            Classe.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, is_active=True)
            .select_related("niveau", "annee_scolaire", "prof_principal")
            .order_by("libelle")
        )
        classe_ids = [classe.id for classe in classes]
        eleves = list(
            Eleve.objects.filter(ecole=ecole, classe_id__in=classe_ids)
            .select_related("ecole", "classe", "classe__niveau", "classe__annee_scolaire")
            .order_by("classe__libelle", "nom", "prenoms")
        )
        annual_by_student = _annual_results(ecole, annee_scolaire, classes, eleves) if trimestre == "T3" else None
        results = _build_school_results(ecole, annee_scolaire, periode, classes, eleves, annual_by_student=annual_by_student)
        effectifs = _build_effectifs(classes, eleves)
        staff = _build_staff(ecole)

        absence_count = AbsenceEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=[eleve.id for eleve in eleves],
        ).count()
        conduite_low_count = ConduiteEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            periode=periode,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=[eleve.id for eleve in eleves],
            note__lt=10,
        ).count()

        context = {
            "ecole": ecole,
            "annee_scolaire": annee_scolaire,
            "trimestre": trimestre,
            "trimestre_label": TRIMESTER_LABELS[trimestre],
            "periode": periode,
            "generated_at": date.today(),
            "identity_rows": _school_identity(ecole),
            "classes": classes,
            "eleves": eleves,
            "results": results,
            "effectifs": effectifs,
            "staff": staff,
            "pedagogical": {
                "documents": [],
                "up_animateurs": [],
                "up_activities": [],
                "ce_responsables": [],
                "ce_activities": [],
                "visits_by_discipline": [],
                "homework_program": [],
            },
            "school_life": _empty_social_context(results["level_rows"], trimestre),
            "materials": {
                "batiments": [],
                "installations_sportives": [],
                "mobilier": [],
                "electromenagers": [],
                "informatique": [],
            },
            "exam_results": _build_exam_results(ecole, annee_scolaire),
            "finances": _build_finances(ecole, annee_scolaire),
            "warnings": [],
            "stats": {
                "absences": absence_count,
                "conduites_faibles": conduite_low_count,
            },
        }
        if not classes:
            context["warnings"].append("Aucune classe active n'a ete trouvee pour cette annee scolaire.")
        if classes and not eleves:
            context["warnings"].append("Aucun eleve n'a ete trouve pour les classes de cette annee scolaire.")
        if eleves and not results["student_rows"]:
            context["warnings"].append("Aucun bulletin n'a ete trouve pour ce trimestre.")
        return context
    except Exception:
        logger.exception(
            "Erreur lors de la construction du contexte DRENA",
            extra={"ecole_id": getattr(ecole, "id", None), "annee_id": getattr(annee_scolaire, "id", None), "trimestre": trimestre},
        )
        raise
