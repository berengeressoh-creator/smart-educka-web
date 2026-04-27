# smart_educka/utils.py
from classes.models import EcoleAnneeScolaire

def get_annee_active(ecole):
    """
    Retourne l'AnneeScolaire active pour une école via la table pivot EcoleAnneeScolaire.
    """
    link = (
        EcoleAnneeScolaire.objects
        .select_related("annee_scolaire")
        .filter(ecole=ecole, is_active=True)
        .first()
    )
    return link.annee_scolaire if link else None
