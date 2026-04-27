from django.shortcuts import redirect
from django.urls import reverse
from ecoles.models import Ecole, UserProfile, UserEcole
from smart_educka.portal_services import (
    PARENT_SESSION_KEY,
    PORTAL_ROLE_PARENT,
    PORTAL_ROLE_SESSION_KEY,
    PORTAL_ROLE_TEACHER,
    TEACHER_SESSION_KEY,
)
from enseignements.models import Enseignant
from students.models import Eleve

class EcoleMiddleware:
    """
    - Définit request.ecole (école active)
    - Définit request.profile
    - Définit request.membership (UserEcole pour l'école active)
    - Si aucune école active: redirige vers /ecoles/selectionner/
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.ecole = None
        request.profile = None
        request.membership = None
        request.portal_role = None
        request.teacher_profile = None
        request.parent_student = None

        allowed_prefixes = (
            "/admin/",
            "/accounts/login/",
            "/accounts/logout/",
            "/static/",
            "/media/",
            "/manifest.json",
            "/service-worker.js",
            "/offline-fallback/",
            "/ecoles/selectionner/",
            "/ecoles/activer/",
        )

        # école active depuis session
        ecole_id = request.session.get("active_ecole_id")
        if ecole_id:
            request.ecole = Ecole.objects.filter(id=ecole_id, is_active=True).first()

        # si connecté, charger profile + membership
        if request.user.is_authenticated:
            request.portal_role = request.session.get(PORTAL_ROLE_SESSION_KEY)
            request.profile, _ = UserProfile.objects.get_or_create(user=request.user)

            if request.portal_role == PORTAL_ROLE_TEACHER:
                teacher_id = request.session.get(TEACHER_SESSION_KEY)
                request.teacher_profile = (
                    Enseignant.objects.select_related("ecole", "matiere", "compte_utilisateur")
                    .filter(pk=teacher_id, compte_utilisateur=request.user)
                    .first()
                )
                if request.teacher_profile is None:
                    request.teacher_profile = getattr(request.user, "enseignant_profile", None)
                if request.teacher_profile and request.ecole is None:
                    request.ecole = request.teacher_profile.ecole
                    request.session["active_ecole_id"] = request.teacher_profile.ecole_id
                    request.session.modified = True

            if request.portal_role == PORTAL_ROLE_PARENT:
                student_id = request.session.get(PARENT_SESSION_KEY)
                request.parent_student = (
                    Eleve.objects.select_related("ecole", "classe", "parent_user")
                    .filter(pk=student_id, parent_user=request.user)
                    .first()
                )
                if request.parent_student is None:
                    request.parent_student = getattr(request.user, "parent_access_student", None)
                if request.parent_student and request.ecole is None:
                    request.ecole = request.parent_student.ecole
                    request.session["active_ecole_id"] = request.parent_student.ecole_id
                    request.session.modified = True

            if request.ecole:
                request.membership = UserEcole.objects.filter(
                    user=request.user, ecole=request.ecole, actif=True
                ).first()

            # forcer sélection d'école si pas d'école active
            path = request.path
            if request.ecole is None and not path.startswith(allowed_prefixes):
                return redirect(reverse("ecoles:selectionner_ecole"))

        return self.get_response(request)
