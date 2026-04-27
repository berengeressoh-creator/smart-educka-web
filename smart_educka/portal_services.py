from __future__ import annotations

from typing import Iterable

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from classes.models import Classe
from ecoles.models import UserEcole, UserProfile
from enseignements.models import Cours, Enseignant, Evaluation, FaireCourEns, SouMatiere
from smart_educka.utils import get_annee_active
from students.models import Eleve


PORTAL_ROLE_SESSION_KEY = "auth_portal_role"
TEACHER_SESSION_KEY = "teacher_access_id"
PARENT_SESSION_KEY = "parent_access_student_id"

PORTAL_ROLE_ADMIN = "ADMIN"
PORTAL_ROLE_TEACHER = "TEACHER"
PORTAL_ROLE_PARENT = "PARENT"


def clear_portal_session(request) -> None:
    for key in (PORTAL_ROLE_SESSION_KEY, TEACHER_SESSION_KEY, PARENT_SESSION_KEY):
        request.session.pop(key, None)


def activate_admin_session(request) -> None:
    clear_portal_session(request)
    request.session.pop("active_ecole_id", None)
    request.session.modified = True


def activate_teacher_session(request, teacher: Enseignant) -> None:
    clear_portal_session(request)
    request.session[PORTAL_ROLE_SESSION_KEY] = PORTAL_ROLE_TEACHER
    request.session[TEACHER_SESSION_KEY] = teacher.pk
    request.session["active_ecole_id"] = teacher.ecole_id
    request.session.modified = True


def activate_parent_session(request, student: Eleve) -> None:
    clear_portal_session(request)
    request.session[PORTAL_ROLE_SESSION_KEY] = PORTAL_ROLE_PARENT
    request.session[PARENT_SESSION_KEY] = student.pk
    request.session["active_ecole_id"] = student.ecole_id
    request.session.modified = True


def teacher_password_configured(teacher: Enseignant) -> bool:
    return bool((teacher.mot_de_passe_professeur or "").strip())


def parent_password_configured(student: Eleve) -> bool:
    return bool((student.mot_de_passe_parent or "").strip())


def lookup_teacher(identifier: str) -> Enseignant | None:
    return (
        Enseignant.objects.select_related("ecole", "compte_utilisateur", "matiere")
        .filter(identifiant_unique_professeur__iexact=(identifier or "").strip())
        .first()
    )


def lookup_parent_student(identifier: str) -> Eleve | None:
    return (
        Eleve.objects.select_related("ecole", "classe", "parent_user")
        .filter(identifiant_unique_eleve__iexact=(identifier or "").strip())
        .first()
    )


def _ensure_profile_membership(user: User, role: str, ecole_id: int) -> None:
    UserProfile.objects.get_or_create(user=user)
    UserEcole.objects.update_or_create(
        user=user,
        ecole_id=ecole_id,
        defaults={
            "role": role,
            "actif": True,
            "peut_gerer_ecole": False,
            "peut_gerer_finances": False,
            "peut_modifier_paiements": False,
            "peut_supprimer_paiements": False,
            "peut_gerer_eleves": False,
            "peut_gerer_classes": False,
        },
    )


def ensure_teacher_portal_user(teacher: Enseignant) -> User:
    if not teacher.identifiant_unique_professeur:
        teacher.save()
        teacher.refresh_from_db(fields=["identifiant_unique_professeur"])

    user = teacher.compte_utilisateur
    if user is None:
        user, _ = User.objects.get_or_create(
            username=teacher.identifiant_unique_professeur,
            defaults={
                "first_name": teacher.nom_ens,
                "last_name": teacher.prenom_ens,
                "email": teacher.email or "",
                "is_staff": False,
                "is_superuser": False,
                "is_active": True,
            },
        )
        teacher.compte_utilisateur = user

    user.username = teacher.identifiant_unique_professeur
    user.first_name = teacher.nom_ens
    user.last_name = teacher.prenom_ens
    user.email = teacher.email or ""
    user.is_staff = False
    user.is_superuser = False
    user.is_active = True

    if teacher_password_configured(teacher):
        user.password = teacher.mot_de_passe_professeur
    else:
        user.set_unusable_password()

    user.save()
    if teacher.compte_utilisateur_id != user.id:
        teacher.compte_utilisateur = user
        teacher.save(update_fields=["compte_utilisateur"])

    _ensure_profile_membership(user, "PROF", teacher.ecole_id)
    return user


def ensure_parent_portal_user(student: Eleve) -> User:
    if not student.identifiant_unique_eleve:
        student.save()
        student.refresh_from_db(fields=["identifiant_unique_eleve"])

    user = student.parent_user
    if user is None:
        user, _ = User.objects.get_or_create(
            username=student.identifiant_unique_eleve,
            defaults={
                "first_name": "Parent",
                "last_name": f"de {student.nom} {student.prenoms}".strip()[:150],
                "email": student.email or "",
                "is_staff": False,
                "is_superuser": False,
                "is_active": True,
            },
        )
        student.parent_user = user

    user.username = student.identifiant_unique_eleve
    user.first_name = "Parent"
    user.last_name = f"de {student.nom} {student.prenoms}".strip()[:150]
    user.email = student.email or ""
    user.is_staff = False
    user.is_superuser = False
    user.is_active = True

    if parent_password_configured(student):
        user.password = student.mot_de_passe_parent
    else:
        user.set_unusable_password()

    user.save()
    if student.parent_user_id != user.id:
        student.parent_user = user
        student.save(update_fields=["parent_user"])

    _ensure_profile_membership(user, "PARENT", student.ecole_id)
    return user


def set_teacher_portal_password(teacher: Enseignant, raw_password: str) -> User:
    user = ensure_teacher_portal_user(teacher)
    validate_password(raw_password, user=user)
    user.set_password(raw_password)
    user.save(update_fields=["password"])
    teacher.mot_de_passe_professeur = user.password
    teacher.compte_utilisateur = user
    teacher.save(update_fields=["mot_de_passe_professeur", "compte_utilisateur"])
    return user


def set_parent_portal_password(student: Eleve, raw_password: str) -> User:
    user = ensure_parent_portal_user(student)
    validate_password(raw_password, user=user)
    user.set_password(raw_password)
    user.save(update_fields=["password"])
    student.mot_de_passe_parent = user.password
    student.parent_user = user
    student.save(update_fields=["mot_de_passe_parent", "parent_user"])
    return user


def teacher_classes_qs(teacher: Enseignant):
    annee_active = get_annee_active(teacher.ecole)
    course_qs = Cours.objects.filter(
        ecole=teacher.ecole,
        enseignant=teacher,
        classe_de_cour__is_active=True,
    )
    teaching_qs = FaireCourEns.objects.filter(
        enseignant=teacher,
        classe_de_cour__isnull=False,
        classe_de_cour__is_active=True,
    )
    if annee_active:
        course_qs = course_qs.filter(classe_de_cour__annee_scolaire=annee_active)
        teaching_qs = teaching_qs.filter(classe_de_cour__annee_scolaire=annee_active)

    class_ids = set(course_qs.values_list("classe_de_cour_id", flat=True))
    class_ids.update(teaching_qs.values_list("classe_de_cour_id", flat=True))
    queryset = Classe.objects.filter(pk__in=class_ids, ecole=teacher.ecole).select_related("niveau", "annee_scolaire")
    if annee_active:
        queryset = queryset.filter(annee_scolaire=annee_active)
    return queryset.order_by("libelle")


def teacher_matiere_ids(teacher: Enseignant, classe_ids: Iterable[int] | None = None) -> list[int]:
    course_qs = Cours.objects.filter(ecole=teacher.ecole, enseignant=teacher, matiere__isnull=False)
    teaching_qs = FaireCourEns.objects.filter(enseignant=teacher, matiere__isnull=False)
    if classe_ids is not None:
        course_qs = course_qs.filter(classe_de_cour_id__in=classe_ids)
        teaching_qs = teaching_qs.filter(classe_de_cour_id__in=classe_ids)

    ids = set(course_qs.values_list("matiere_id", flat=True))
    ids.update(teaching_qs.values_list("matiere_id", flat=True))
    if teacher.matiere_id:
        ids.add(teacher.matiere_id)
    return [value for value in ids if value]


def teacher_soumatieres_qs(teacher: Enseignant, classe_ids: Iterable[int] | None = None):
    return SouMatiere.objects.filter(matiere_id__in=teacher_matiere_ids(teacher, classe_ids)).order_by("libelle_soumatiere")


def teacher_evaluations_qs(teacher: Enseignant):
    annee_active = get_annee_active(teacher.ecole)
    queryset = Evaluation.objects.filter(ecole=teacher.ecole, professeur=teacher).select_related(
        "classe_de_cour",
        "soumatiere",
        "periode",
        "annee_scolaire",
        "professeur",
    )
    if annee_active:
        queryset = queryset.filter(annee_scolaire=annee_active)
    return queryset.order_by("-date_evaluation", "classe_de_cour__libelle", "libelle_evaluation")


def teacher_students_qs(teacher: Enseignant, classe_ids: Iterable[int] | None = None):
    allowed_classes = teacher_classes_qs(teacher)
    if classe_ids is not None:
        allowed_classes = allowed_classes.filter(pk__in=classe_ids)
    return (
        Eleve.objects.filter(ecole=teacher.ecole, classe__in=allowed_classes)
        .select_related("classe", "classe__niveau")
        .order_by("classe__libelle", "nom", "prenoms")
    )


def is_admin_login_allowed(user: User) -> bool:
    if user.is_superuser or user.is_staff:
        return True
    if hasattr(user, "personnel_admin_profile"):
        return True
    return not (hasattr(user, "enseignant_profile") or hasattr(user, "parent_access_student"))


def normalize_password_errors(exc: ValidationError) -> list[str]:
    if hasattr(exc, "messages"):
        return list(exc.messages)
    return ["Le mot de passe n'est pas valide."]
