from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING

from django.db import transaction
from django.db.models import Q

from classes.models import AnneeScolaire, Classe, Niveau
from ecoles.models import Ecole

from enseignements.models import (
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    HoraireOfficielNiveau,
    Matiere,
    normalize_curriculum_label,
    normalize_referential_label,
)


OFFICIAL_HOURS_DEFAULT_SOURCE = "DPFC - Circulaire N° 0311 - Horaire dans l'enseignement secondaire general (2025-2026)"

LEVEL_EQUIVALENCE_MAP = {
    "6e": {"6e", "6eme", "6ème"},
    "5e": {"5e", "5eme", "5ème"},
    "4e": {"4e", "4eme", "4ème"},
    "3e": {"3e", "3eme", "3ème"},
    "2nde a": {"2nde a", "2nd a", "seconde a"},
    "2nde c": {"2nde c", "2nd c", "seconde c"},
    "1ere a": {"1ere a", "1re a", "1ère a", "1ere a1", "1ère a1", "1ere a2", "1ère a2"},
    "1ere c": {"1ere c", "1re c", "1ère c"},
    "1ere d": {"1ere d", "1re d", "1ère d"},
    "tle a": {"tle a", "terminale a", "tle a1", "tle a2"},
    "tle c": {"tle c", "terminale c"},
    "tle d": {"tle d", "terminale d"},
}

SUBJECT_EQUIVALENCE_MAP = {
    "francais": {"francais", "français"},
    "mathematiques": {"mathematiques", "mathématique", "mathematique"},
    "histoire-geographie": {"histoire-geographie", "histoire-géographie"},
    "eps": {"eps", "education phys. et sportive", "education physique et sportive"},
    "svt": {"svt", "sc. de la vie et de la terre", "sciences de la vie et de la terre"},
    "dessin/ed. musicale": {"dessin/ed. musicale", "arts plastique", "musique"},
    "lv2 (allemand/espagnol)": {"lv2 (allemand/espagnol)", "allemand", "espagnol"},
}


@dataclass
class OfficialHoursLoadResult:
    total_reference_rows: int = 0
    created_level_needs: int = 0
    updated_level_needs: int = 0
    synced_class_needs: int = 0
    rounded_rows: int = 0
    skipped_existing_rows: int = 0


def _normalize_key(value: str) -> str:
    return normalize_curriculum_label(value)


def _equivalent_labels(value: str, mappings: dict[str, set[str]]) -> set[str]:
    normalized = _normalize_key(value)
    for aliases in mappings.values():
        normalized_aliases = {_normalize_key(item) for item in aliases}
        if normalized in normalized_aliases:
            return normalized_aliases
    return {normalized}


def _equivalent_level_labels(value: str) -> set[str]:
    return _equivalent_labels(value, LEVEL_EQUIVALENCE_MAP)


def _equivalent_subject_labels(value: str) -> set[str]:
    return _equivalent_labels(value, SUBJECT_EQUIVALENCE_MAP)


def _sync_level_need_to_classes(besoin_niveau: BesoinHoraireNiveau) -> int:
    classes = Classe.objects.filter(
        ecole=besoin_niveau.ecole,
        annee_scolaire=besoin_niveau.annee_scolaire,
        niveau=besoin_niveau.niveau,
        is_active=True,
    )
    synced_count = 0
    for classe in classes:
        BesoinHoraireClasse.objects.update_or_create(
            ecole=besoin_niveau.ecole,
            annee_scolaire=besoin_niveau.annee_scolaire,
            classe=classe,
            matiere=besoin_niveau.matiere,
            defaults={"nombre_heures": besoin_niveau.nombre_heures},
        )
        synced_count += 1
    return synced_count


def _requirement_hours_from_official(hours: Decimal | int | float) -> tuple[int, bool]:
    value = Decimal(str(hours))
    rounded = int(value.to_integral_value(rounding=ROUND_CEILING))
    return max(rounded, 0), value != Decimal(rounded)


def _series_matches(requested_serie: str, official_serie: str) -> bool:
    requested = _normalize_key(requested_serie or "")
    current = _normalize_key(official_serie or "")
    return requested == current


def infer_serie_from_niveau_label(niveau_label: str) -> str:
    label = normalize_referential_label(niveau_label or "")
    upper_label = label.upper()
    for prefix in ("2NDE ", "2ND ", "SECONDE ", "1ERE ", "1RE ", "TLE ", "TERMINALE "):
        if upper_label.startswith(prefix):
            parts = label.split()
            return parts[-1].upper() if len(parts) > 1 else ""
    return ""


def _official_niveau_candidates(niveau: Niveau):
    normalized_candidates = _equivalent_level_labels(getattr(niveau, "libelle", ""))
    return list(
        Niveau.objects.filter().order_by("libelle")
    ), normalized_candidates


def _resolve_subject(subject_label: str) -> Matiere | None:
    normalized_candidates = _equivalent_subject_labels(subject_label)
    for matiere in Matiere.objects.order_by("libelle_matiere"):
        if _normalize_key(matiere.libelle_matiere) in normalized_candidates:
            return matiere
    return None


def official_hours_queryset(ecole: Ecole, annee_scolaire: AnneeScolaire, niveau: Niveau, serie: str = ""):
    requested_serie = normalize_referential_label(serie or "") or infer_serie_from_niveau_label(getattr(niveau, "libelle", ""))
    normalized_level_candidates = _equivalent_level_labels(getattr(niveau, "libelle", ""))
    niveau_ids = [
        candidate.id
        for candidate in Niveau.objects.order_by("libelle")
        if _normalize_key(candidate.libelle) in normalized_level_candidates
    ]
    queryset = (
        HoraireOfficielNiveau.objects.filter(
            annee_scolaire=annee_scolaire,
            niveau_id__in=niveau_ids or [niveau.id],
            actif=True,
        )
        .select_related("matiere", "niveau", "annee_scolaire", "ecole")
        .order_by("matiere__libelle_matiere", "ecole_id")
    )

    if requested_serie:
        queryset = queryset.filter(Q(serie__iexact=requested_serie) | Q(serie__exact=""))

    resolved = {}
    for item in queryset:
        key = (item.niveau_id, item.serie, item.matiere_id)
        if item.ecole_id == ecole.id:
            resolved[key] = item
            continue
        if item.ecole_id is None and key not in resolved:
            resolved[key] = item
    return list(resolved.values())


@transaction.atomic
def load_official_hours_to_level_requirements(
    ecole: Ecole,
    annee_scolaire: AnneeScolaire,
    niveau: Niveau,
    serie: str = "",
    overwrite: bool = False,
    update_missing_only: bool = False,
) -> OfficialHoursLoadResult:
    result = OfficialHoursLoadResult()
    official_rows = official_hours_queryset(ecole, annee_scolaire, niveau, serie=serie)
    result.total_reference_rows = len(official_rows)

    for row in official_rows:
        target_matiere = _resolve_subject(row.matiere.libelle_matiere)
        if not target_matiere:
            continue
        need_hours, was_rounded = _requirement_hours_from_official(row.nombre_heures_semaine)
        if was_rounded:
            result.rounded_rows += 1

        existing = BesoinHoraireNiveau.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            niveau=niveau,
            matiere=target_matiere,
        ).first()

        if existing and not overwrite and update_missing_only:
            result.skipped_existing_rows += 1
            continue

        if existing and not overwrite and not update_missing_only:
            result.skipped_existing_rows += 1
            continue

        defaults = {"nombre_heures": need_hours}
        obj, created = BesoinHoraireNiveau.objects.update_or_create(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            niveau=niveau,
            matiere=target_matiere,
            defaults=defaults,
        )
        if created:
            result.created_level_needs += 1
        else:
            result.updated_level_needs += 1
        result.synced_class_needs += _sync_level_need_to_classes(obj)

    return result


def _get_or_create_subject(subject_label: str) -> Matiere:
    cleaned_label = normalize_referential_label(subject_label)
    existing = _resolve_subject(cleaned_label)
    if existing:
        return existing
    return Matiere.objects.create(libelle_matiere=cleaned_label)


def _get_or_create_level(level_label: str) -> Niveau:
    cleaned_label = normalize_referential_label(level_label)
    normalized_candidates = _equivalent_level_labels(cleaned_label)
    for existing in Niveau.objects.order_by("libelle"):
        if _normalize_key(existing.libelle) in normalized_candidates:
            return existing
    return Niveau.objects.create(libelle=cleaned_label)


@transaction.atomic
def upsert_official_hours_from_records(
    *,
    annee_scolaire: AnneeScolaire,
    records: list[dict],
    ecole: Ecole | None = None,
    source_reference: str | None = None,
) -> int:
    updated_count = 0
    for row in records:
        niveau = _get_or_create_level(row["niveau"])
        matiere = _get_or_create_subject(row["matiere"])
        serie = normalize_referential_label(row.get("serie", ""))
        defaults = {
            "nombre_heures_semaine": Decimal(str(row["nombre_heures_semaine"])),
            "volume_reference": normalize_referential_label(row.get("volume_reference", "")),
            "charge_professeur": Decimal(str(row["charge_professeur"])) if row.get("charge_professeur") not in (None, "") else None,
            "type_volume": row.get("type_volume", "global"),
            "actif": bool(row.get("actif", True)),
            "source_reference": normalize_referential_label(row.get("source_reference") or source_reference or OFFICIAL_HOURS_DEFAULT_SOURCE),
        }
        HoraireOfficielNiveau.objects.update_or_create(
            ecole=ecole,
            annee_scolaire=annee_scolaire,
            niveau=niveau,
            serie=serie,
            matiere=matiere,
            defaults=defaults,
        )
        updated_count += 1
    return updated_count
