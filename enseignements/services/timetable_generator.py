from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from django.db import transaction
from django.utils import timezone

from classes.models import AnneeScolaire, Classe
from ecoles.models import Ecole

from enseignements.models import (
    AffectationNiveauEnseignant,
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    Cours,
    CoursNonPlace,
    DisponibiliteProfesseur,
    FaireCourEns,
    GenerationEmploiDuTempsLog,
    Jour,
    PlageHoraire,
)
from enseignements.services.pedagogical_rules import get_pedagogical_block_rule


def _default_professor_availability(jour: Jour) -> bool:
    return (getattr(jour, "jour", "") or "").strip().lower() != "samedi"


def _jour_sort_key(jour: Jour) -> tuple[int, str]:
    return (getattr(jour, "ordre_jour", 999), jour.jour)


def _slot_sort_key(item: dict) -> tuple[int, int, str]:
    jour = item["jour"]
    plage = item["plage"]
    return (_jour_sort_key(jour)[0], getattr(plage, "ordre_creneau", 999), str(plage))


def _teacher_subject_rank(professeur, matiere) -> int:
    if not professeur or not matiere:
        return 99
    if getattr(professeur, "matiere_id", None) == getattr(matiere, "id", None):
        return 0
    if getattr(professeur, "autre_matiere_1_id", None) == getattr(matiere, "id", None):
        return 1
    if getattr(professeur, "autre_matiere_2_id", None) == getattr(matiere, "id", None):
        return 1
    return 2


@dataclass
class TimetableRequirement:
    classe: Classe
    matiere: object
    nombre_heures: int
    professeurs: list
    source: str


@dataclass
class TimetableBlock:
    requirement: TimetableRequirement
    block_index: int
    duration: int
    allow_split_fallback: bool
    consecutive_required: bool
    placement_mode: str
    forced_reason: str | None
    priority_score: tuple[int, int, int, str, str]


def _target_classes(ecole: Ecole, annee_scolaire: AnneeScolaire, classes: Iterable[Classe] | None = None):
    if classes is None:
        return list(
            Classe.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, is_active=True)
            .select_related("niveau", "salle", "annee_scolaire")
            .order_by("libelle")
        )
    class_ids = [item.id for item in classes]
    return list(
        Classe.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, is_active=True, id__in=class_ids)
        .select_related("niveau", "salle", "annee_scolaire")
        .order_by("libelle")
    )


def _active_slots(ecole: Ecole, annee_scolaire: AnneeScolaire):
    jours = list(Jour.objects.all())
    jours.sort(key=_jour_sort_key)
    plages = list(PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, actif=True).order_by("ordre_creneau", "heure_debut"))
    return jours, plages


def _build_slot_grid(ecole: Ecole, annee_scolaire: AnneeScolaire, classes: list[Classe], *, dry_run: bool):
    jours, plages = _active_slots(ecole, annee_scolaire)
    class_ids = [item.id for item in classes]
    existing_rows = list(
        Cours.objects.filter(ecole=ecole, classe_de_cour_id__in=class_ids)
        .select_related("classe_de_cour", "jour", "plage_horaire", "enseignant", "matiere", "salle_de_cour")
    )
    row_map = {(row.classe_de_cour_id, row.jour_id, row.plage_horaire_id): row for row in existing_rows}

    if not dry_run:
        to_create = []
        for classe in classes:
            for jour in jours:
                for plage in plages:
                    key = (classe.id, jour.id, plage.id)
                    if key in row_map:
                        continue
                    to_create.append(
                        Cours(
                            libelle_cour=f"{classe.libelle} {jour.jour} {plage.plage_horaire}",
                            classe_de_cour=classe,
                            jour=jour,
                            plage_horaire=plage,
                            ecole=ecole,
                            salle_de_cour=classe.salle,
                            libelle_annee_scolaire=annee_scolaire.libelle,
                        )
                    )
        if to_create:
            Cours.objects.bulk_create(to_create, batch_size=500)
            existing_rows = list(
                Cours.objects.filter(ecole=ecole, classe_de_cour_id__in=class_ids)
                .select_related("classe_de_cour", "jour", "plage_horaire", "enseignant", "matiere", "salle_de_cour")
            )
            row_map = {(row.classe_de_cour_id, row.jour_id, row.plage_horaire_id): row for row in existing_rows}

        auto_rows = [
            row
            for row in existing_rows
            if row.genere_automatiquement and not row.valide_manuellement
        ]
        for row in auto_rows:
            row.matiere = None
            row.enseignant = None
            row.genere_automatiquement = False
            row.date_generation = None
            if row.classe_de_cour and row.jour and row.plage_horaire:
                row.libelle_cour = f"{row.classe_de_cour.libelle} {row.jour.jour} {row.plage_horaire.plage_horaire}"
        if auto_rows:
            Cours.objects.bulk_update(
                auto_rows,
                ["matiere", "enseignant", "genere_automatiquement", "date_generation", "libelle_cour"],
            )
            existing_rows = list(
                Cours.objects.filter(ecole=ecole, classe_de_cour_id__in=class_ids)
                .select_related("classe_de_cour", "jour", "plage_horaire", "enseignant", "matiere", "salle_de_cour")
            )
            row_map = {(row.classe_de_cour_id, row.jour_id, row.plage_horaire_id): row for row in existing_rows}

    slots = {}
    for classe in classes:
        for jour in jours:
            for plage in plages:
                row = row_map.get((classe.id, jour.id, plage.id))
                slots[(classe.id, jour.id, plage.id)] = {
                    "classe": classe,
                    "jour": jour,
                    "plage": plage,
                    "row": row,
                    "matiere_id": getattr(row, "matiere_id", None),
                    "enseignant_id": getattr(row, "enseignant_id", None),
                    "salle_id": getattr(row, "salle_de_cour_id", None) or getattr(classe, "salle_id", None),
                    "fixed": bool(row and row.valide_manuellement and row.matiere_id),
                }
    return jours, plages, slots


def _unavailable_professors(ecole: Ecole, annee_scolaire: AnneeScolaire):
    unavailable = set()
    jours, plages = _active_slots(ecole, annee_scolaire)
    professeurs = list(
        AffectationNiveauEnseignant.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, actif=True)
        .values_list("professeur_id", flat=True)
        .distinct()
    )
    existing = {
        (item[0], item[1], item[2]): item[3]
        for item in DisponibiliteProfesseur.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
        ).values_list("professeur_id", "jour_id", "plage_horaire_id", "disponible")
    }

    for professeur_id in professeurs:
        for jour in jours:
            for plage in plages:
                key = (professeur_id, jour.id, plage.id)
                if key in existing:
                    if existing[key] is False:
                        unavailable.add(key)
                    continue
                if not _default_professor_availability(jour):
                    unavailable.add(key)

    qs = DisponibiliteProfesseur.objects.filter(
        ecole=ecole,
        annee_scolaire=annee_scolaire,
        disponible=False,
    ).values_list("professeur_id", "jour_id", "plage_horaire_id")
    for item in qs:
        unavailable.add(item)
    return unavailable


def _effective_requirements(ecole: Ecole, annee_scolaire: AnneeScolaire, classes: list[Classe]):
    class_by_id = {item.id: item for item in classes}
    class_ids = list(class_by_id)
    level_needs = {
        (item.niveau_id, item.matiere_id): item
        for item in BesoinHoraireNiveau.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            nombre_heures__gt=0,
        ).select_related("niveau", "matiere")
    }
    class_overrides = {
        (item.classe_id, item.matiere_id): item
        for item in BesoinHoraireClasse.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            classe_id__in=class_ids,
            nombre_heures__gt=0,
        ).select_related("classe", "matiere")
    }

    assignments_by_level_subject = defaultdict(list)
    assignments = (
        AffectationNiveauEnseignant.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            actif=True,
        )
        .select_related("professeur", "professeur__matiere", "professeur__autre_matiere_1", "professeur__autre_matiere_2", "niveau")
        .order_by("professeur__nom_ens", "professeur__prenom_ens")
    )
    for assignment in assignments:
        matiere_principale = getattr(assignment.professeur, "matiere", None)
        if not matiere_principale:
            continue
        assignments_by_level_subject[(assignment.niveau_id, matiere_principale.id)].append(assignment.professeur)

    requirements = []
    seen = set()
    for classe in classes:
        matiere_ids = {matiere_id for niveau_id, matiere_id in level_needs if niveau_id == classe.niveau_id}
        matiere_ids.update(matiere_id for class_id, matiere_id in class_overrides if class_id == classe.id)
        for matiere_id in matiere_ids:
            override = class_overrides.get((classe.id, matiere_id))
            level_need = level_needs.get((classe.niveau_id, matiere_id))
            source = "classe" if override else "niveau"
            need = override or level_need
            if not need:
                continue
            professeurs = list(assignments_by_level_subject.get((classe.niveau_id, matiere_id), []))
            requirements.append(
                TimetableRequirement(
                    classe=classe,
                    matiere=need.matiere,
                    nombre_heures=need.nombre_heures,
                    professeurs=professeurs,
                    source=source,
                )
            )
            seen.add((classe.id, matiere_id))

    if requirements:
        return requirements

    # Compatibilite avec l'ancien parametrage FaireCourEns: utile tant que les
    # etablissements n'ont pas encore migre leurs besoins vers les nouveaux ecrans.
    legacy_needs = (
        FaireCourEns.objects.filter(
            classe_de_cour__in=classes,
            actif=True,
            nombre_heures_par_semaine__gt=0,
        )
        .select_related("classe_de_cour", "enseignant", "matiere")
        .order_by("-nombre_heures_par_semaine", "classe_de_cour__libelle", "enseignant__nom_ens")
    )
    for need in legacy_needs:
        if not need.classe_de_cour_id or not need.matiere_id:
            continue
        requirements.append(
            TimetableRequirement(
                classe=need.classe_de_cour,
                matiere=need.matiere,
                nombre_heures=need.nombre_heures_par_semaine,
                professeurs=[need.enseignant] if need.enseignant_id else [],
                source="legacy",
            )
        )
    return requirements


def _build_blocks(ecole: Ecole, annee_scolaire: AnneeScolaire, classes: list[Classe], jours: list[Jour], plages: list[PlageHoraire], unavailable: set):
    besoins = _effective_requirements(ecole, annee_scolaire, classes)
    total_slots = max(len(jours) * len(plages), 1)
    blocks: list[TimetableBlock] = []
    for besoin in besoins:
        pedagogical_rule = get_pedagogical_block_rule(
            annee_scolaire,
            besoin.classe.niveau,
            besoin.matiere,
            ecole=ecole,
        )
        teacher_available = 0
        for professeur in besoin.professeurs:
            teacher_available += total_slots - sum(
                1 for jour in jours for plage in plages if (professeur.id, jour.id, plage.id) in unavailable
            )
        if not besoin.professeurs:
            teacher_available = 0
        remaining_hours = int(besoin.nombre_heures)
        index = 0
        while remaining_hours > 0:
            if pedagogical_rule.preferred_duration == 2 and remaining_hours >= 2:
                duration = 2
                placement_mode = "bloc_2h"
                allow_split_fallback = (not pedagogical_rule.consecutive_block_required) and pedagogical_rule.splitting_allowed
                consecutive_required = True
                forced_reason = None
            elif pedagogical_rule.preferred_duration == 2 and remaining_hours == 1 and not pedagogical_rule.splitting_allowed:
                duration = 1
                placement_mode = "non_decoupable"
                allow_split_fallback = False
                consecutive_required = True
                forced_reason = (
                    f"La configuration pedagogique de {besoin.matiere.libelle_matiere} pour {besoin.classe.niveau.libelle} "
                    "impose des seances de 2h sans decoupage, mais le volume horaire restant est de 1h."
                )
            else:
                duration = 1
                placement_mode = "simple"
                allow_split_fallback = False
                consecutive_required = False
                forced_reason = None
            blocks.append(
                TimetableBlock(
                    requirement=besoin,
                    block_index=index,
                    duration=duration,
                    allow_split_fallback=allow_split_fallback,
                    consecutive_required=consecutive_required,
                    placement_mode=placement_mode,
                    forced_reason=forced_reason,
                    priority_score=(
                        teacher_available,
                        -duration,
                        -besoin.nombre_heures,
                        besoin.classe.libelle if besoin.classe else "",
                        besoin.matiere.libelle_matiere if besoin.matiere else "",
                    ),
                )
            )
            remaining_hours -= duration
            index += duration
    return sorted(blocks, key=lambda item: item.priority_score)


def _compute_existing_counters(slots: dict):
    class_day_subjects = defaultdict(lambda: defaultdict(int))
    class_day_load = defaultdict(int)
    teacher_day_load = defaultdict(int)
    occupied_teachers = set()
    occupied_rooms = set()
    teacher_week_load = defaultdict(int)
    class_subject_teacher_counts = defaultdict(lambda: defaultdict(int))

    for key, slot in slots.items():
        if not slot["matiere_id"] or not slot["enseignant_id"]:
            continue
        _, jour_id, plage_id = key
        class_id = slot["classe"].id
        matiere_id = slot["matiere_id"]
        enseignant_id = slot["enseignant_id"]
        salle_id = slot["salle_id"]
        class_day_subjects[(class_id, jour_id)][matiere_id] += 1
        class_day_load[(class_id, jour_id)] += 1
        teacher_day_load[(enseignant_id, jour_id)] += 1
        teacher_week_load[enseignant_id] += 1
        class_subject_teacher_counts[(class_id, matiere_id)][enseignant_id] += 1
        occupied_teachers.add((enseignant_id, jour_id, plage_id))
        if salle_id:
            occupied_rooms.add((salle_id, jour_id, plage_id))

    class_subject_teachers = {}
    for key, teacher_counts in class_subject_teacher_counts.items():
        selected_teacher_id, _ = max(teacher_counts.items(), key=lambda item: (item[1], -item[0]))
        class_subject_teachers[key] = selected_teacher_id

    return (
        class_day_subjects,
        class_day_load,
        teacher_day_load,
        teacher_week_load,
        occupied_teachers,
        occupied_rooms,
        class_subject_teachers,
    )


def _teacher_week_limit(professeur):
    value = getattr(professeur, "volume_horaire", None)
    if value is None:
        return None
    value = Decimal(value)
    return None if value <= 0 else value


def _build_plage_lookup(plages: list[PlageHoraire]):
    return {getattr(plage, "ordre_creneau", 0): plage for plage in plages}


def _slot_sequence(slot: dict, duration: int, slots: dict, plage_lookup: dict):
    start_order = getattr(slot["plage"], "ordre_creneau", 0)
    sequence = []
    for offset in range(duration):
        plage = plage_lookup.get(start_order + offset)
        if plage is None:
            return None
        current = slots.get((slot["classe"].id, slot["jour"].id, plage.id))
        if current is None:
            return None
        sequence.append(current)
    return sequence


def _find_candidate_slots(
    block: TimetableBlock,
    slots: dict,
    unavailable: set,
    occupied_teachers: set,
    occupied_rooms: set,
    teacher_week_load: dict,
    plage_lookup: dict,
    class_subject_teachers: dict,
):
    besoin = block.requirement
    candidates = []
    probable_reasons = set()
    if not besoin.professeurs:
        probable_reasons.add("professeur_non_affecte")
        return candidates, probable_reasons
    locked_teacher_id = class_subject_teachers.get((besoin.classe.id, besoin.matiere.id))
    professeurs = besoin.professeurs
    if locked_teacher_id is not None:
        professeurs = [professeur for professeur in besoin.professeurs if professeur.id == locked_teacher_id]
        if not professeurs:
            probable_reasons.add("professeur_non_affecte")
            return candidates, probable_reasons
    for key, slot in slots.items():
        classe = slot["classe"]
        jour = slot["jour"]
        if classe.id != besoin.classe.id:
            continue
        slot_sequence = _slot_sequence(slot, block.duration, slots, plage_lookup)
        if not slot_sequence:
            probable_reasons.add("bloc_double_impossible")
            continue
        if any(sequence_slot["matiere_id"] or sequence_slot["enseignant_id"] for sequence_slot in slot_sequence):
            probable_reasons.add("classe_occupee")
            continue
        if any(
            sequence_slot["salle_id"] and (sequence_slot["salle_id"], jour.id, sequence_slot["plage"].id) in occupied_rooms
            for sequence_slot in slot_sequence
        ):
            probable_reasons.add("salle_occupee")
            continue
        for professeur in professeurs:
            weekly_limit = _teacher_week_limit(professeur)
            if weekly_limit is not None and Decimal(teacher_week_load.get(professeur.id, 0) + block.duration) > weekly_limit:
                probable_reasons.add("volume_horaire_depasse")
                continue
            if any((professeur.id, jour.id, sequence_slot["plage"].id) in unavailable for sequence_slot in slot_sequence):
                probable_reasons.add("professeur_indisponible")
                continue
            if any((professeur.id, jour.id, sequence_slot["plage"].id) in occupied_teachers for sequence_slot in slot_sequence):
                probable_reasons.add("professeur_occupe")
                continue
            candidate = dict(slot)
            candidate["slots"] = slot_sequence
            candidate["professeur"] = professeur
            candidate["subject_rank"] = _teacher_subject_rank(professeur, besoin.matiere)
            candidates.append(candidate)
    return candidates, probable_reasons


def _score_slot(slot: dict, besoin: TimetableRequirement, class_day_subjects, class_day_load, teacher_day_load):
    class_id = slot["classe"].id
    jour_id = slot["jour"].id
    professeur_id = slot["professeur"].id
    subject_repeat = class_day_subjects[(class_id, jour_id)].get(besoin.matiere.id, 0)
    class_load = class_day_load[(class_id, jour_id)]
    teacher_load = teacher_day_load[(professeur_id, jour_id)]
    subject_rank = slot.get("subject_rank", 99)
    duration = len(slot.get("slots", [])) or 1
    score = subject_repeat * 50
    score += class_load * 10
    score += teacher_load * 3
    score += subject_rank * 200
    score += getattr(slot["plage"], "ordre_creneau", 0)
    if duration > 1:
        score -= 20
    return score


def _reason_from_flags(flags: set[str], block: TimetableBlock | None = None):
    matiere_label = (
        getattr(getattr(block, "requirement", None), "matiere", None).libelle_matiere
        if block and getattr(getattr(block, "requirement", None), "matiere", None)
        else "cette matiere"
    )
    niveau_label = (
        getattr(getattr(getattr(block, "requirement", None), "classe", None), "niveau", None).libelle
        if block and getattr(getattr(getattr(block, "requirement", None), "classe", None), "niveau", None)
        else "ce niveau"
    )
    if "professeur_non_affecte" in flags:
        return "Aucun professeur de cette matiere n'est affecte au niveau de la classe."
    if "volume_horaire_depasse" in flags:
        return "Volume horaire hebdomadaire du professeur deja atteint."
    if "professeur_indisponible" in flags:
        return "Professeur indisponible sur tous les creneaux possibles."
    if "professeur_occupe" in flags:
        return "Professeur deja occupe sur les creneaux encore libres."
    if "salle_occupee" in flags:
        return "Salle de classe deja utilisee sur les creneaux encore libres."
    if "classe_occupee" in flags:
        return "Classe deja occupee sur tous les creneaux disponibles."
    if "bloc_double_impossible" in flags:
        if block and block.consecutive_required:
            return f"Bloc obligatoire non satisfaisable pour {matiere_label} en {niveau_label} : aucun bloc de 2 creneaux consecutifs disponible."
        return f"Aucun bloc de 2 creneaux consecutifs disponible pour {matiere_label} en {niveau_label}."
    return "Aucun creneau compatible n'a ete trouve."


def _commit_candidate(
    slot: dict,
    besoin: TimetableRequirement,
    professeur,
    placements: list,
    modified_rows: list,
    generated_at,
    slots: dict,
    class_day_subjects,
    class_day_load,
    teacher_day_load,
    teacher_week_load,
    occupied_teachers,
    occupied_rooms,
    class_subject_teachers,
    *,
    placement_mode: str,
):
    class_subject_teachers[(besoin.classe.id, besoin.matiere.id)] = professeur.id
    for sequence_slot in slot["slots"]:
        key = (sequence_slot["classe"].id, sequence_slot["jour"].id, sequence_slot["plage"].id)
        slots[key]["matiere_id"] = besoin.matiere.id
        slots[key]["enseignant_id"] = professeur.id
        class_day_subjects[(besoin.classe.id, sequence_slot["jour"].id)][besoin.matiere.id] += 1
        class_day_load[(besoin.classe.id, sequence_slot["jour"].id)] += 1
        teacher_day_load[(professeur.id, sequence_slot["jour"].id)] += 1
        teacher_week_load[professeur.id] += 1
        occupied_teachers.add((professeur.id, sequence_slot["jour"].id, sequence_slot["plage"].id))
        if sequence_slot["salle_id"]:
            occupied_rooms.add((sequence_slot["salle_id"], sequence_slot["jour"].id, sequence_slot["plage"].id))

        row = sequence_slot["row"]
        if row is not None:
            row.matiere = besoin.matiere
            row.enseignant = professeur
            row.genere_automatiquement = True
            row.date_generation = generated_at
            row.libelle_cour = besoin.matiere.libelle_matiere if besoin.matiere else row.libelle_cour
            modified_rows.append(row)
            sequence_slot["row"] = row

        placements.append(
            {
                "classe": besoin.classe,
                "matiere": besoin.matiere,
                "professeur": professeur,
                "jour": sequence_slot["jour"],
                "plage": sequence_slot["plage"],
                "salle": getattr(sequence_slot["row"], "salle_de_cour", None) or getattr(sequence_slot["classe"], "salle", None),
                "duration": 1,
                "placement_mode": placement_mode,
            }
        )


def _serialize_slot(slot: dict):
    return {
        "classe": slot["classe"].libelle,
        "jour": slot["jour"].jour,
        "plage": slot["plage"].plage_horaire,
        "matiere": getattr(getattr(slot["row"], "matiere", None), "libelle_matiere", None),
        "enseignant": str(getattr(slot["row"], "enseignant", None) or ""),
    }


def generate_timetable(ecole: Ecole, annee_scolaire: AnneeScolaire, classes: Iterable[Classe] | None = None, dry_run: bool = False, cree_par=None):
    classes_list = _target_classes(ecole, annee_scolaire, classes)
    if not classes_list:
        return {
            "log": None,
            "total_blocks": 0,
            "placed_count": 0,
            "unplaced_count": 0,
            "placements": [],
            "unplaced": [],
            "details": {"message": "Aucune classe cible pour la generation."},
        }

    with transaction.atomic():
        jours, plages, slots = _build_slot_grid(ecole, annee_scolaire, classes_list, dry_run=dry_run)
        plage_lookup = _build_plage_lookup(plages)
        unavailable = _unavailable_professors(ecole, annee_scolaire)
        blocks = _build_blocks(ecole, annee_scolaire, classes_list, jours, plages, unavailable)
        (
            class_day_subjects,
            class_day_load,
            teacher_day_load,
            teacher_week_load,
            occupied_teachers,
            occupied_rooms,
            class_subject_teachers,
        ) = _compute_existing_counters(slots)

        placements = []
        unplaced = []
        modified_rows = []
        generated_at = timezone.now()

        block_index = 0
        while block_index < len(blocks):
            block = blocks[block_index]
            besoin = block.requirement
            if block.forced_reason:
                unplaced.append(
                    {
                        "classe": besoin.classe,
                        "matiere": besoin.matiere,
                        "professeur": None,
                        "raison": block.forced_reason,
                        "duration": block.duration,
                    }
                )
                block_index += 1
                continue
            candidates, reasons = _find_candidate_slots(
                block,
                slots,
                unavailable,
                occupied_teachers,
                occupied_rooms,
                teacher_week_load,
                plage_lookup,
                class_subject_teachers,
            )
            if not candidates:
                if block.duration == 2 and block.allow_split_fallback:
                    fallback_block_a = TimetableBlock(
                        requirement=block.requirement,
                        block_index=block.block_index,
                        duration=1,
                        allow_split_fallback=False,
                        consecutive_required=False,
                        placement_mode="decoupe",
                        forced_reason=None,
                        priority_score=block.priority_score,
                    )
                    fallback_block_b = TimetableBlock(
                        requirement=block.requirement,
                        block_index=block.block_index + 1,
                        duration=1,
                        allow_split_fallback=False,
                        consecutive_required=False,
                        placement_mode="decoupe",
                        forced_reason=None,
                        priority_score=block.priority_score,
                    )
                    blocks[block_index:block_index + 1] = [fallback_block_a, fallback_block_b]
                    continue
                unplaced.append(
                    {
                        "classe": besoin.classe,
                        "matiere": besoin.matiere,
                        "professeur": None,
                        "raison": _reason_from_flags(reasons, block),
                        "duration": block.duration,
                    }
                )
                block_index += 1
                continue

            best_slot = min(
                candidates,
                key=lambda slot: (
                    _score_slot(slot, besoin, class_day_subjects, class_day_load, teacher_day_load),
                    _slot_sort_key(slot),
                ),
            )
            professeur = best_slot["professeur"]
            _commit_candidate(
                best_slot,
                besoin,
                professeur,
                placements,
                modified_rows,
                generated_at,
                slots,
                class_day_subjects,
                class_day_load,
                teacher_day_load,
                teacher_week_load,
                occupied_teachers,
                occupied_rooms,
                class_subject_teachers,
                placement_mode=block.placement_mode,
            )
            block_index += 1

        log = None
        if dry_run:
            transaction.set_rollback(True)
        else:
            if modified_rows:
                Cours.objects.bulk_update(
                    modified_rows,
                    ["matiere", "enseignant", "genere_automatiquement", "date_generation", "libelle_cour"],
                )

            log = GenerationEmploiDuTempsLog.objects.create(
                ecole=ecole,
                annee_scolaire=annee_scolaire,
                date_generation=generated_at,
                total_cours_a_placer=sum(block.duration for block in blocks),
                total_cours_places=sum(item.get("duration", 1) for item in placements),
                total_cours_non_places=sum(item.get("duration", 1) for item in unplaced),
                cree_par=cree_par,
                simulation=False,
                details_json={
                    "classes": [item.libelle for item in classes_list],
                    "placements": [
                        {
                            "classe": item["classe"].libelle,
                            "matiere": item["matiere"].libelle_matiere if item["matiere"] else "-",
                            "professeur": str(item["professeur"] or ""),
                            "jour": item["jour"].jour,
                            "plage": item["plage"].plage_horaire,
                            "mode": item.get("placement_mode", "simple"),
                        }
                        for item in placements
                    ],
                    "unplaced": [
                        {
                            "classe": item["classe"].libelle if item["classe"] else "-",
                            "matiere": item["matiere"].libelle_matiere if item["matiere"] else "-",
                            "professeur": str(item["professeur"] or ""),
                            "raison": item["raison"],
                            "duree": item.get("duration", 1),
                        }
                        for item in unplaced
                    ],
                },
            )
            CoursNonPlace.objects.filter(log=log).delete()
            CoursNonPlace.objects.bulk_create(
                [
                    CoursNonPlace(
                        ecole=ecole,
                        annee_scolaire=annee_scolaire,
                        classe=item["classe"],
                        matiere=item["matiere"],
                        professeur=item["professeur"],
                        raison=item["raison"],
                        date_generation=generated_at,
                        log=log,
                    )
                    for item in unplaced
                ]
            )

        return {
            "log": log,
            "total_blocks": sum(block.duration for block in blocks),
            "placed_count": sum(item.get("duration", 1) for item in placements),
            "unplaced_count": sum(item.get("duration", 1) for item in unplaced),
            "placements": placements,
            "unplaced": unplaced,
            "details": {
                "classes": [item.libelle for item in classes_list],
                "slots": [_serialize_slot(slot) for slot in sorted(slots.values(), key=_slot_sort_key)],
                "dry_run": dry_run,
            },
        }
