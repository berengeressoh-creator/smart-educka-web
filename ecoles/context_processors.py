# ecoles/context_processors.py
from classes.models import AnneeScolaire, EcoleAnneeScolaire


def ecole_context(request):
    ecole = getattr(request, "ecole", None)
    annees_scolaires = AnneeScolaire.objects.order_by("-libelle")
    annee_active_liaison = None

    if ecole is not None:
        annee_active_liaison = (
            EcoleAnneeScolaire.objects
            .select_related("annee_scolaire")
            .filter(ecole=ecole, is_active=True)
            .first()
        )

    return {
        "ecole_active": ecole,
        "ecole_courante": ecole,
        "user_profile": getattr(request, "profile", None),
        "membership": getattr(request, "membership", None),
        "portal_role": getattr(request, "portal_role", None),
        "teacher_profile": getattr(request, "teacher_profile", None),
        "parent_student": getattr(request, "parent_student", None),
        "annees_scolaires_topbar": annees_scolaires,
        "annee_scolaire_active": annee_active_liaison.annee_scolaire if annee_active_liaison else None,
        "annee_scolaire_active_liaison": annee_active_liaison,
    }
