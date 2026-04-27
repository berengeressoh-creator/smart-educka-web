from __future__ import annotations

from dataclasses import dataclass

from classes.models import AnneeScolaire, Niveau
from ecoles.models import Ecole

from enseignements.models import ConfigurationPedagogiqueMatiere, Matiere, normalize_referential_label
from enseignements.services.official_hours import infer_serie_from_niveau_label


@dataclass(frozen=True)
class PedagogicalBlockRule:
    preferred_duration: int = 1
    consecutive_block_required: bool = False
    splitting_allowed: bool = True
    source: str = "default"
    config_id: int | None = None


def get_pedagogical_block_rule(
    annee_scolaire: AnneeScolaire,
    niveau: Niveau,
    matiere: Matiere,
    *,
    ecole: Ecole | None = None,
    serie: str | None = None,
) -> PedagogicalBlockRule:
    requested_serie = normalize_referential_label(serie or "") or infer_serie_from_niveau_label(getattr(niveau, "libelle", ""))
    queryset = (
        ConfigurationPedagogiqueMatiere.objects.filter(
            annee_scolaire=annee_scolaire,
            niveau=niveau,
            matiere=matiere,
            actif=True,
        )
        .select_related("ecole", "annee_scolaire", "niveau", "matiere")
        .order_by("ecole_id")
    )

    if requested_serie:
        queryset = queryset.filter(serie__iexact=requested_serie)
    else:
        queryset = queryset.filter(serie__exact="")

    selected = None
    for item in queryset:
        if ecole and item.ecole_id == ecole.id:
            selected = item
            break
        if item.ecole_id is None and selected is None:
            selected = item

    if not selected and requested_serie:
        fallback_queryset = (
            ConfigurationPedagogiqueMatiere.objects.filter(
                annee_scolaire=annee_scolaire,
                niveau=niveau,
                matiere=matiere,
                actif=True,
                serie__exact="",
            )
            .select_related("ecole")
            .order_by("ecole_id")
        )
        for item in fallback_queryset:
            if ecole and item.ecole_id == ecole.id:
                selected = item
                break
            if item.ecole_id is None and selected is None:
                selected = item

    if not selected:
        return PedagogicalBlockRule()

    return PedagogicalBlockRule(
        preferred_duration=selected.duree_seance_preferee,
        consecutive_block_required=selected.bloc_consecutif_obligatoire,
        splitting_allowed=selected.decoupage_autorise,
        source="ecole" if selected.ecole_id else "global",
        config_id=selected.id,
    )
