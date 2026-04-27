# classes/utils.py
from .models import AnneeScolaire, EcoleAnneeScolaire


def annees_pour_ecole(ecole):
    """Retourne toutes les annees scolaires globales (admin Django)."""
    return AnneeScolaire.objects.order_by("-libelle")


def annee_active_pour_ecole(ecole):
    """Retourne l'Annee Scolaire active pour cette ecole (via table pivot)."""
    link = (
        EcoleAnneeScolaire.objects
        .select_related("annee_scolaire")
        .filter(ecole=ecole, is_active=True)
        .first()
    )
    return link.annee_scolaire if link else None
