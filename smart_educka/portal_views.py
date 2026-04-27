from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from classes.models import AnneeScolaire, Periode
from ecoles.views import _ecoles_accessibles
from enseignements.forms import EvaluationForm
from enseignements.models import AbsenceEleve, Bulletin, Cours, Evaluation, Jour, NoteEvaluation, PlageHoraire
from paiements.models import FraisScolarite, Paiement
from smart_educka.portal_access import parent_required, teacher_required
from smart_educka.portal_forms import (
    AccessIdentifierLookupForm,
    AccessPasswordLoginForm,
    AccessSetPasswordForm,
    AdminLoginForm,
)
from smart_educka.portal_services import (
    PORTAL_ROLE_PARENT,
    PORTAL_ROLE_TEACHER,
    activate_admin_session,
    activate_parent_session,
    activate_teacher_session,
    ensure_parent_portal_user,
    ensure_teacher_portal_user,
    is_admin_login_allowed,
    lookup_parent_student,
    lookup_teacher,
    normalize_password_errors,
    parent_password_configured,
    set_parent_portal_password,
    set_teacher_portal_password,
    teacher_classes_qs,
    teacher_evaluations_qs,
    teacher_password_configured,
    teacher_soumatieres_qs,
    teacher_students_qs,
)
from smart_educka.utils import get_annee_active


LIST_PAGE_SIZE = 50


def _safe_redirect_target(request, fallback_name: str) -> str:
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return candidate
    return reverse(fallback_name)


def _portal_home_for_request(request) -> str:
    role = getattr(request, "portal_role", None)
    if role == PORTAL_ROLE_TEACHER:
        return reverse("teacher_dashboard")
    if role == PORTAL_ROLE_PARENT:
        return reverse("parent_dashboard")
    return reverse("dashboard")


def _paginate(request, queryset, per_page=LIST_PAGE_SIZE):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get("page") or 1)


def _jour_ordre_portal(libelle: str) -> int:
    ordre = {
        "lundi": 1,
        "mardi": 2,
        "mercredi": 3,
        "jeudi": 4,
        "vendredi": 5,
        "samedi": 6,
        "dimanche": 7,
    }
    return ordre.get((libelle or "").strip().lower(), 99)


def _parent_planning_context(ecole, classe, annee):
    jours = list(Jour.objects.all())
    jours.sort(key=lambda item: (_jour_ordre_portal(item.jour), item.jour))

    plages = list(PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee).order_by("heure_debut"))
    cours_rows = sorted(
        list(
            Cours.objects.filter(ecole=ecole, classe_de_cour=classe)
            .select_related("jour", "plage_horaire", "enseignant", "matiere", "salle_de_cour")
        ),
        key=lambda item: (_jour_ordre_portal(item.jour.jour), item.plage_horaire.heure_debut),
    )

    cells = {}
    for cours in cours_rows:
        cells[(cours.plage_horaire_id, cours.jour_id)] = cours

    edt_rows = []
    for plage in plages:
        row_cells = []
        for jour in jours:
            row_cells.append(cells.get((plage.id, jour.id)))
        edt_rows.append({"plage": plage, "cells": row_cells})

    return {
        "planning_jours": jours,
        "planning_rows": cours_rows,
        "planning_grid_rows": edt_rows,
        "planning_has_data": bool(plages and cours_rows),
    }


def multi_portal_login(request):
    if request.user.is_authenticated:
        return redirect(_portal_home_for_request(request))

    admin_form = AdminLoginForm(prefix="admin")
    teacher_lookup_form = AccessIdentifierLookupForm(prefix="teacher_lookup")
    teacher_login_form = AccessPasswordLoginForm(prefix="teacher_login")
    teacher_set_form = AccessSetPasswordForm(prefix="teacher_set")
    parent_lookup_form = AccessIdentifierLookupForm(prefix="parent_lookup")
    parent_login_form = AccessPasswordLoginForm(prefix="parent_login")
    parent_set_form = AccessSetPasswordForm(prefix="parent_set")

    active_portal = (request.GET.get("portal") or "admin").strip().lower()
    teacher_state = {}
    parent_state = {}
    teacher_mode = "lookup"
    parent_mode = "lookup"

    if request.method == "POST":
        portal = (request.POST.get("portal") or "admin").strip().lower()
        action = (request.POST.get("action") or "").strip().lower()
        active_portal = portal

        if portal == "admin" and action == "login":
            admin_form = AdminLoginForm(request.POST, prefix="admin")
            if admin_form.is_valid():
                user = authenticate(
                    request,
                    username=admin_form.cleaned_data["username"],
                    password=admin_form.cleaned_data["password"],
                )
                if user is None:
                    admin_form.add_error(None, "Nom d'utilisateur ou mot de passe incorrect.")
                elif not is_admin_login_allowed(user):
                    admin_form.add_error(None, "Utilisez le mode de connexion correspondant a votre profil.")
                else:
                    login(request, user)
                    activate_admin_session(request)
                    accessible = _ecoles_accessibles(user)
                    if accessible.count() == 1:
                        request.session["active_ecole_id"] = accessible.first().id
                        request.session.modified = True
                    next_url = _safe_redirect_target(request, "ecoles:selectionner_ecole")
                    return redirect(next_url)

        if portal == "teacher":
            if action == "lookup":
                teacher_lookup_form = AccessIdentifierLookupForm(request.POST, prefix="teacher_lookup")
                if teacher_lookup_form.is_valid():
                    teacher = lookup_teacher(teacher_lookup_form.cleaned_data["identifier"])
                    if teacher is None:
                        teacher_lookup_form.add_error("identifier", "Identifiant professeur introuvable.")
                    else:
                        teacher_state = {
                            "identifier": teacher.identifiant_unique_professeur,
                            "display_name": f"{teacher.nom_ens} {teacher.prenom_ens}".strip(),
                            "password_set": teacher_password_configured(teacher),
                        }
                        if teacher_state["password_set"]:
                            teacher_mode = "login"
                            teacher_login_form = AccessPasswordLoginForm(
                                prefix="teacher_login",
                                initial={"identifier": teacher.identifiant_unique_professeur},
                            )
                        else:
                            teacher_mode = "set_password"
                            teacher_set_form = AccessSetPasswordForm(
                                prefix="teacher_set",
                                initial={"identifier": teacher.identifiant_unique_professeur},
                            )
            elif action == "login":
                teacher_mode = "login"
                teacher_login_form = AccessPasswordLoginForm(request.POST, prefix="teacher_login")
                teacher_identifier = (request.POST.get("teacher_login-identifier") or "").strip()
                teacher = lookup_teacher(teacher_identifier) if teacher_identifier else None
                if teacher is not None:
                    teacher_state = {
                        "identifier": teacher.identifiant_unique_professeur,
                        "display_name": f"{teacher.nom_ens} {teacher.prenom_ens}".strip(),
                        "password_set": teacher_password_configured(teacher),
                    }
                if teacher_login_form.is_valid():
                    teacher = lookup_teacher(teacher_login_form.cleaned_data["identifier"])
                    if teacher is None:
                        teacher_login_form.add_error("identifier", "Identifiant professeur introuvable.")
                    elif not teacher_password_configured(teacher):
                        teacher_login_form.add_error(None, "Aucun mot de passe n'est defini. Creez-le d'abord.")
                        teacher_state = {
                            "identifier": teacher.identifiant_unique_professeur,
                            "display_name": f"{teacher.nom_ens} {teacher.prenom_ens}".strip(),
                            "password_set": False,
                        }
                        teacher_set_form = AccessSetPasswordForm(
                            prefix="teacher_set",
                            initial={"identifier": teacher.identifiant_unique_professeur},
                        )
                    else:
                        user = ensure_teacher_portal_user(teacher)
                        if not user.check_password(teacher_login_form.cleaned_data["password"]):
                            teacher_login_form.add_error("password", "Mot de passe incorrect.")
                            teacher_state = {
                                "identifier": teacher.identifiant_unique_professeur,
                                "display_name": f"{teacher.nom_ens} {teacher.prenom_ens}".strip(),
                                "password_set": True,
                            }
                        else:
                            login(request, user)
                            activate_teacher_session(request, teacher)
                            messages.success(request, f"Bienvenue {teacher.nom_ens} {teacher.prenom_ens}.")
                            return redirect(_safe_redirect_target(request, "teacher_dashboard"))
            elif action == "set_password":
                teacher_mode = "set_password"
                teacher_set_form = AccessSetPasswordForm(request.POST, prefix="teacher_set")
                teacher_identifier = (request.POST.get("teacher_set-identifier") or "").strip()
                teacher = lookup_teacher(teacher_identifier) if teacher_identifier else None
                if teacher is not None:
                    teacher_state = {
                        "identifier": teacher.identifiant_unique_professeur,
                        "display_name": f"{teacher.nom_ens} {teacher.prenom_ens}".strip(),
                        "password_set": teacher_password_configured(teacher),
                    }
                if teacher_set_form.is_valid():
                    teacher = lookup_teacher(teacher_set_form.cleaned_data["identifier"])
                    if teacher is None:
                        teacher_set_form.add_error("identifier", "Identifiant professeur introuvable.")
                    else:
                        try:
                            user = set_teacher_portal_password(teacher, teacher_set_form.cleaned_data["password1"])
                        except ValidationError as exc:
                            for message_text in normalize_password_errors(exc):
                                teacher_set_form.add_error("password1", message_text)
                        else:
                            login(request, user)
                            activate_teacher_session(request, teacher)
                            messages.success(request, "Votre mot de passe professeur a ete cree avec succes.")
                            return redirect(_safe_redirect_target(request, "teacher_dashboard"))

        if portal == "parent":
            if action == "lookup":
                parent_lookup_form = AccessIdentifierLookupForm(request.POST, prefix="parent_lookup")
                if parent_lookup_form.is_valid():
                    student = lookup_parent_student(parent_lookup_form.cleaned_data["identifier"])
                    if student is None:
                        parent_lookup_form.add_error("identifier", "Code parent introuvable.")
                    else:
                        parent_state = {
                            "identifier": student.identifiant_unique_eleve,
                            "display_name": f"{student.nom} {student.prenoms}".strip(),
                            "password_set": parent_password_configured(student),
                        }
                        if parent_state["password_set"]:
                            parent_mode = "login"
                            parent_login_form = AccessPasswordLoginForm(
                                prefix="parent_login",
                                initial={"identifier": student.identifiant_unique_eleve},
                            )
                        else:
                            parent_mode = "set_password"
                            parent_set_form = AccessSetPasswordForm(
                                prefix="parent_set",
                                initial={"identifier": student.identifiant_unique_eleve},
                            )
            elif action == "login":
                parent_mode = "login"
                parent_login_form = AccessPasswordLoginForm(request.POST, prefix="parent_login")
                parent_identifier = (request.POST.get("parent_login-identifier") or "").strip()
                student = lookup_parent_student(parent_identifier) if parent_identifier else None
                if student is not None:
                    parent_state = {
                        "identifier": student.identifiant_unique_eleve,
                        "display_name": f"{student.nom} {student.prenoms}".strip(),
                        "password_set": parent_password_configured(student),
                    }
                if parent_login_form.is_valid():
                    student = lookup_parent_student(parent_login_form.cleaned_data["identifier"])
                    if student is None:
                        parent_login_form.add_error("identifier", "Code parent introuvable.")
                    elif not parent_password_configured(student):
                        parent_login_form.add_error(None, "Aucun mot de passe parent n'est defini. Creez-le d'abord.")
                        parent_state = {
                            "identifier": student.identifiant_unique_eleve,
                            "display_name": f"{student.nom} {student.prenoms}".strip(),
                            "password_set": False,
                        }
                        parent_set_form = AccessSetPasswordForm(
                            prefix="parent_set",
                            initial={"identifier": student.identifiant_unique_eleve},
                        )
                    else:
                        user = ensure_parent_portal_user(student)
                        if not user.check_password(parent_login_form.cleaned_data["password"]):
                            parent_login_form.add_error("password", "Mot de passe incorrect.")
                            parent_state = {
                                "identifier": student.identifiant_unique_eleve,
                                "display_name": f"{student.nom} {student.prenoms}".strip(),
                                "password_set": True,
                            }
                        else:
                            login(request, user)
                            activate_parent_session(request, student)
                            messages.success(request, f"Bienvenue dans l'espace parent de {student.nom} {student.prenoms}.")
                            return redirect(_safe_redirect_target(request, "parent_dashboard"))
            elif action == "set_password":
                parent_mode = "set_password"
                parent_set_form = AccessSetPasswordForm(request.POST, prefix="parent_set")
                parent_identifier = (request.POST.get("parent_set-identifier") or "").strip()
                student = lookup_parent_student(parent_identifier) if parent_identifier else None
                if student is not None:
                    parent_state = {
                        "identifier": student.identifiant_unique_eleve,
                        "display_name": f"{student.nom} {student.prenoms}".strip(),
                        "password_set": parent_password_configured(student),
                    }
                if parent_set_form.is_valid():
                    student = lookup_parent_student(parent_set_form.cleaned_data["identifier"])
                    if student is None:
                        parent_set_form.add_error("identifier", "Code parent introuvable.")
                    else:
                        try:
                            user = set_parent_portal_password(student, parent_set_form.cleaned_data["password1"])
                        except ValidationError as exc:
                            for message_text in normalize_password_errors(exc):
                                parent_set_form.add_error("password1", message_text)
                        else:
                            login(request, user)
                            activate_parent_session(request, student)
                            messages.success(request, "Votre mot de passe parent a ete cree avec succes.")
                            return redirect(_safe_redirect_target(request, "parent_dashboard"))

    return render(
        request,
        "registration/login.html",
        {
            "active_portal": active_portal,
            "admin_form": admin_form,
            "teacher_lookup_form": teacher_lookup_form,
            "teacher_login_form": teacher_login_form,
            "teacher_set_form": teacher_set_form,
            "parent_lookup_form": parent_lookup_form,
            "parent_login_form": parent_login_form,
            "parent_set_form": parent_set_form,
            "teacher_state": teacher_state,
            "parent_state": parent_state,
            "teacher_mode": teacher_mode,
            "parent_mode": parent_mode,
            "next": request.GET.get("next", ""),
        },
    )


def _teacher_portal_context(request, title: str):
    teacher = request.teacher_profile
    classes = teacher_classes_qs(teacher)
    return {
        "portal_title": title,
        "teacher": teacher,
        "teacher_classes": classes,
        "teacher_classes_count": classes.count(),
        "teacher_students_count": teacher_students_qs(teacher).count(),
        "teacher_evaluations_count": teacher_evaluations_qs(teacher).count(),
    }


@teacher_required
def teacher_dashboard(request):
    teacher = request.teacher_profile
    classes = teacher_classes_qs(teacher)
    class_ids = list(classes.values_list("id", flat=True))
    recent_evaluations = teacher_evaluations_qs(teacher)[:8]
    recent_notes = (
        NoteEvaluation.objects.filter(ecole=teacher.ecole, evaluation__professeur=teacher)
        .select_related("eleve", "evaluation", "evaluation__soumatiere", "evaluation__classe_de_cour")
        .order_by("-evaluation__date_evaluation", "-id")[:10]
    )
    recent_absences = (
        AbsenceEleve.objects.filter(ecole=teacher.ecole, classe_de_cour_id__in=class_ids)
        .select_related("eleve", "classe_de_cour", "periode")
        .order_by("-date_absence", "-id")[:10]
    )
    class_cards = []
    student_totals = {
        row["classe_id"]: row["total"]
        for row in teacher_students_qs(teacher).values("classe_id").annotate(total=Count("id"))
    }
    for classe in classes[:6]:
        class_cards.append(
            {
                "classe": classe,
                "effectif": student_totals.get(classe.id, 0),
                "soumatieres": teacher_soumatieres_qs(teacher, [classe.id])[:6],
            }
        )

    context = _teacher_portal_context(request, "Espace professeur")
    context.update(
        {
            "recent_evaluations": recent_evaluations,
            "recent_notes": recent_notes,
            "recent_absences": recent_absences,
            "class_cards": class_cards,
        }
    )
    return render(request, "portals/teacher_dashboard.html", context)


@teacher_required
def teacher_classes(request):
    teacher = request.teacher_profile
    classes = teacher_classes_qs(teacher)
    student_totals = {
        row["classe_id"]: row["total"]
        for row in teacher_students_qs(teacher).values("classe_id").annotate(total=Count("id"))
    }
    rows = []
    for classe in classes:
        rows.append(
            {
                "classe": classe,
                "effectif": student_totals.get(classe.id, 0),
                "soumatieres": teacher_soumatieres_qs(teacher, [classe.id]),
            }
        )

    context = _teacher_portal_context(request, "Mes classes")
    context["rows"] = rows
    return render(request, "portals/teacher_classes.html", context)


@teacher_required
def teacher_students(request):
    teacher = request.teacher_profile
    classes = teacher_classes_qs(teacher)
    selected_class_id = (request.GET.get("classe") or "").strip()
    selected_class = classes.filter(pk=selected_class_id).first() if selected_class_id else None
    class_ids = [selected_class.id] if selected_class else list(classes.values_list("id", flat=True))
    students = teacher_students_qs(teacher, class_ids)
    q = (request.GET.get("q") or "").strip()
    if q:
        students = students.filter(
            Q(matricule__icontains=q)
            | Q(nom__icontains=q)
            | Q(prenoms__icontains=q)
        )
    page_obj = _paginate(request, students)

    context = _teacher_portal_context(request, "Mes eleves")
    context.update(
        {
            "page_obj": page_obj,
            "students": page_obj,
            "classes": classes,
            "selected_class_id": selected_class_id,
            "q": q,
        }
    )
    return render(request, "portals/teacher_students.html", context)


def _configure_teacher_evaluation_form(form: EvaluationForm, teacher, classes_qs, active_year):
    class_ids = list(classes_qs.values_list("id", flat=True))
    form.fields["classe_de_cour"].queryset = classes_qs
    form.fields["professeur"].queryset = teacher.__class__.objects.filter(pk=teacher.pk)
    form.fields["professeur"].initial = teacher.pk
    form.fields["professeur"].widget.input_type = "hidden"

    if active_year:
        form.fields["annee_scolaire"].queryset = AnneeScolaire.objects.filter(pk=active_year.pk)
        form.fields["annee_scolaire"].initial = active_year.pk
        form.fields["annee_scolaire"].widget.input_type = "hidden"
    else:
        form.fields["annee_scolaire"].queryset = AnneeScolaire.objects.none()

    selected_class_id = form.data.get("classe_de_cour") or (form.instance.classe_de_cour_id if form.instance.pk else None)
    if selected_class_id:
        try:
            selected_class_id = int(selected_class_id)
        except (TypeError, ValueError):
            selected_class_id = None

    soumatiere_class_ids = [selected_class_id] if selected_class_id else class_ids
    form.fields["soumatiere"].queryset = teacher_soumatieres_qs(teacher, soumatiere_class_ids)


@teacher_required
def teacher_evaluations(request):
    teacher = request.teacher_profile
    ecole = teacher.ecole
    active_year = get_annee_active(ecole)
    classes = teacher_classes_qs(teacher)

    edit_id = request.GET.get("edit")
    instance = teacher_evaluations_qs(teacher).filter(pk=edit_id).first() if edit_id and str(edit_id).isdigit() else None

    if request.method == "POST":
        posted_id = request.POST.get("evaluation_id")
        posted_instance = teacher_evaluations_qs(teacher).filter(pk=posted_id).first() if posted_id and str(posted_id).isdigit() else None
        form = EvaluationForm(request.POST, instance=posted_instance, ecole=ecole)
        _configure_teacher_evaluation_form(form, teacher, classes, active_year)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.professeur = teacher
            if active_year:
                obj.annee_scolaire = active_year
            obj.save()
            messages.success(request, "Evaluation enregistree.")
            return redirect("teacher_evaluations")
    else:
        form = EvaluationForm(instance=instance, ecole=ecole)
        _configure_teacher_evaluation_form(form, teacher, classes, active_year)
        if not instance and active_year:
            form.fields["annee_scolaire"].initial = active_year.pk

    filters = {
        "date": (request.GET.get("date") or "").strip(),
        "classe": (request.GET.get("classe") or "").strip(),
        "soumatiere": (request.GET.get("soumatiere") or "").strip(),
        "periode": (request.GET.get("periode") or "").strip(),
        "q": (request.GET.get("q") or "").strip(),
    }
    items = teacher_evaluations_qs(teacher)
    if filters["date"]:
        items = items.filter(date_evaluation=filters["date"])
    if filters["classe"]:
        items = items.filter(classe_de_cour_id=filters["classe"])
    if filters["soumatiere"]:
        items = items.filter(soumatiere_id=filters["soumatiere"])
    if filters["periode"]:
        items = items.filter(periode_id=filters["periode"])
    if filters["q"]:
        items = items.filter(libelle_evaluation__icontains=filters["q"])
    page_obj = _paginate(request, items)

    context = _teacher_portal_context(request, "Mes evaluations")
    context.update(
        {
            "form": form,
            "editing": bool(instance),
            "evaluation_courante_id": instance.id if instance else None,
            "object_list": page_obj,
            "page_obj": page_obj,
            "classes": classes,
            "soumatieres": teacher_soumatieres_qs(teacher, classes.values_list("id", flat=True)),
            "periodes": Periode.objects.filter(ecole=ecole).order_by("ordre"),
            "selected_filters": filters,
        }
    )
    return render(request, "portals/teacher_evaluations.html", context)


@teacher_required
def teacher_evaluation_form_options(request):
    teacher = request.teacher_profile
    classe_id = (request.GET.get("classe_id") or "").strip()
    classes = teacher_classes_qs(teacher)
    if not classe_id or not classes.filter(pk=classe_id).exists():
        return JsonResponse({"soumatieres": [], "professeurs": []})

    soumatieres = teacher_soumatieres_qs(teacher, [int(classe_id)])
    return JsonResponse(
        {
            "soumatieres": [{"id": item.id, "libelle": item.libelle_soumatiere} for item in soumatieres],
            "professeurs": [{"id": teacher.id, "libelle": f"{teacher.nom_ens} {teacher.prenom_ens}".strip()}],
        }
    )


@teacher_required
def teacher_evaluation_notes(request, pk: int):
    teacher = request.teacher_profile
    ecole = teacher.ecole
    evaluation = get_object_or_404(teacher_evaluations_qs(teacher), pk=pk)
    eleves = teacher_students_qs(teacher, [evaluation.classe_de_cour_id]).order_by("nom", "prenoms")

    if request.method == "POST":
        has_error = False
        for eleve in eleves:
            raw = (request.POST.get(f"note_{eleve.id}") or "").strip()
            if raw == "":
                continue
            try:
                valeur = Decimal(raw.replace(",", "."))
            except InvalidOperation:
                messages.error(request, f"Note invalide pour {eleve.nom} {eleve.prenoms}.")
                has_error = True
                continue

            if valeur < 0 or valeur > evaluation.bareme:
                messages.error(request, f"Note hors bareme pour {eleve.nom} {eleve.prenoms}.")
                has_error = True
                continue

            NoteEvaluation.objects.update_or_create(
                evaluation=evaluation,
                eleve=eleve,
                defaults={"ecole": ecole, "note": valeur},
            )

        if not has_error:
            messages.success(request, "Notes enregistrees.")
            return redirect("teacher_evaluation_notes", pk=evaluation.pk)

    notes_map = {
        note.eleve_id: note
        for note in NoteEvaluation.objects.filter(ecole=ecole, evaluation=evaluation).select_related("eleve")
    }
    rows = [{"eleve": eleve, "note": str(notes_map[eleve.id].note) if eleve.id in notes_map else ""} for eleve in eleves]

    context = _teacher_portal_context(request, "Saisie des notes")
    context.update({"evaluation": evaluation, "rows": rows, "notes_count": len(notes_map)})
    return render(request, "portals/teacher_evaluation_notes.html", context)


@teacher_required
def teacher_notes(request):
    teacher = request.teacher_profile
    classes = teacher_classes_qs(teacher)
    class_ids = list(classes.values_list("id", flat=True))
    filters = {
        "classe": (request.GET.get("classe") or "").strip(),
        "soumatiere": (request.GET.get("soumatiere") or "").strip(),
        "periode": (request.GET.get("periode") or "").strip(),
        "evaluation": (request.GET.get("evaluation") or "").strip(),
        "eleve": (request.GET.get("eleve") or "").strip(),
        "q": (request.GET.get("q") or "").strip(),
    }

    selected_classe = classes.filter(pk=filters["classe"]).first() if filters["classe"] else None
    scoped_class_ids = [selected_classe.id] if selected_classe else class_ids
    soumatieres = teacher_soumatieres_qs(teacher, scoped_class_ids)
    evaluations = teacher_evaluations_qs(teacher)
    if selected_classe:
        evaluations = evaluations.filter(classe_de_cour=selected_classe)
    if filters["soumatiere"]:
        evaluations = evaluations.filter(soumatiere_id=filters["soumatiere"])
    if filters["periode"]:
        evaluations = evaluations.filter(periode_id=filters["periode"])

    selected_soumatiere = soumatieres.filter(pk=filters["soumatiere"]).first() if filters["soumatiere"] else None
    can_show_results = selected_classe is not None and selected_soumatiere is not None
    eleves = teacher_students_qs(teacher, [selected_classe.id]) if selected_classe else teacher_students_qs(teacher, scoped_class_ids)

    notes_qs = NoteEvaluation.objects.none()
    if can_show_results:
        notes_qs = (
            NoteEvaluation.objects.filter(
                ecole=teacher.ecole,
                evaluation__professeur=teacher,
                evaluation__classe_de_cour=selected_classe,
                evaluation__soumatiere=selected_soumatiere,
            )
            .select_related(
                "eleve",
                "evaluation",
                "evaluation__classe_de_cour",
                "evaluation__soumatiere",
                "evaluation__periode",
            )
            .order_by("-evaluation__date_evaluation", "eleve__nom", "eleve__prenoms")
        )
        if filters["periode"]:
            notes_qs = notes_qs.filter(evaluation__periode_id=filters["periode"])
        if filters["evaluation"]:
            notes_qs = notes_qs.filter(evaluation_id=filters["evaluation"])
        if filters["eleve"]:
            notes_qs = notes_qs.filter(eleve_id=filters["eleve"])
        if filters["q"]:
            notes_qs = notes_qs.filter(
                Q(eleve__nom__icontains=filters["q"])
                | Q(eleve__prenoms__icontains=filters["q"])
                | Q(eleve__matricule__icontains=filters["q"])
                | Q(evaluation__libelle_evaluation__icontains=filters["q"])
            )
    page_obj = _paginate(request, notes_qs)

    context = _teacher_portal_context(request, "Liste des notes")
    context.update(
        {
            "notes": page_obj,
            "page_obj": page_obj,
            "classes": classes,
            "periodes": Periode.objects.filter(ecole=teacher.ecole).order_by("ordre"),
            "soumatieres": soumatieres,
            "evaluations": evaluations,
            "eleves": eleves,
            "selected": filters,
            "can_show_results": can_show_results,
        }
    )
    return render(request, "portals/teacher_notes.html", context)


@teacher_required
def teacher_absences(request):
    teacher = request.teacher_profile
    ecole = teacher.ecole
    active_year = get_annee_active(ecole)
    if active_year is None:
        messages.error(request, "Aucune annee scolaire active n'est definie pour cette ecole.")
        return redirect("teacher_dashboard")

    classes = teacher_classes_qs(teacher)
    periodes = Periode.objects.filter(ecole=ecole).order_by("ordre")
    selected_classe_id = (request.POST.get("classe_id") if request.method == "POST" else request.GET.get("classe_id")) or ""
    selected_periode_id = (request.POST.get("periode_id") if request.method == "POST" else request.GET.get("periode_id")) or ""
    selected_date = (request.POST.get("date_absence") if request.method == "POST" else request.GET.get("date_absence")) or date.today().isoformat()

    selected_classe = classes.filter(pk=selected_classe_id).first() if selected_classe_id else None
    selected_periode = periodes.filter(pk=selected_periode_id).first() if selected_periode_id else None
    motif_options = ["Maladie", "Rendez-vous medical", "Deuil familial", "Retard transport", "Sortie autorisee"]

    rows = []
    if selected_classe and selected_periode:
        eleves = teacher_students_qs(teacher, [selected_classe.id]).order_by("nom", "prenoms")
        if request.method == "POST" and request.POST.get("action") == "save":
            has_error = False
            for eleve in eleves:
                raw_h = (request.POST.get(f"h_{eleve.id}") or "").strip()
                justif = request.POST.get(f"j_{eleve.id}") == "1"
                motif_type = (request.POST.get(f"mt_{eleve.id}") or "").strip()
                motif_custom = (request.POST.get(f"mc_{eleve.id}") or "").strip()
                motif = motif_custom if motif_type == "__other__" else (motif_type or motif_custom)

                if not raw_h:
                    AbsenceEleve.objects.filter(
                        ecole=ecole,
                        annee_scolaire=active_year,
                        periode=selected_periode,
                        classe_de_cour=selected_classe,
                        eleve=eleve,
                        date_absence=selected_date,
                    ).delete()
                    continue

                try:
                    heures_val = Decimal(raw_h.replace(",", "."))
                except InvalidOperation:
                    messages.error(request, f"Heures invalides pour {eleve.nom} {eleve.prenoms}.")
                    has_error = True
                    continue

                if heures_val < 0 or heures_val > 24:
                    messages.error(request, f"Heures invalides pour {eleve.nom} {eleve.prenoms}.")
                    has_error = True
                    continue

                AbsenceEleve.objects.update_or_create(
                    ecole=ecole,
                    annee_scolaire=active_year,
                    periode=selected_periode,
                    classe_de_cour=selected_classe,
                    eleve=eleve,
                    date_absence=selected_date,
                    defaults={"heures": heures_val, "est_justifiee": justif, "motif": motif},
                )

            if not has_error:
                messages.success(request, "Absences mises a jour.")
                return redirect(
                    f"{reverse('teacher_absences')}?classe_id={selected_classe.id}&periode_id={selected_periode.id}&date_absence={selected_date}"
                )

        absences_map = {
            a.eleve_id: a
            for a in AbsenceEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=active_year,
                periode=selected_periode,
                classe_de_cour=selected_classe,
                date_absence=selected_date,
            )
        }
        for eleve in eleves:
            abs_obj = absences_map.get(eleve.id)
            rows.append(
                {
                    "eleve": eleve,
                    "heures": str(abs_obj.heures) if abs_obj else "",
                    "est_justifiee": abs_obj.est_justifiee if abs_obj else False,
                    "motif_type": abs_obj.motif if (abs_obj and abs_obj.motif in motif_options) else ("__other__" if abs_obj and abs_obj.motif else ""),
                    "motif_custom": abs_obj.motif if (abs_obj and abs_obj.motif not in motif_options) else "",
                }
            )

    context = _teacher_portal_context(request, "Absences")
    context.update(
        {
            "classes": classes,
            "periodes": periodes,
            "selected_classe": selected_classe,
            "selected_periode": selected_periode,
            "selected_date": selected_date,
            "rows": rows,
            "motif_options": motif_options,
            "selected_annee": active_year,
        }
    )
    return render(request, "portals/teacher_absences.html", context)


@parent_required
def parent_dashboard(request):
    student = request.parent_student
    selected_section = (request.GET.get("section") or "overview").strip().lower()
    allowed_sections = {"overview", "notes", "absences", "evaluations", "paiements", "bulletins", "emploi_du_temps"}
    if selected_section not in allowed_sections:
        selected_section = "overview"
    current_year = get_annee_active(student.ecole)
    notes = (
        NoteEvaluation.objects.filter(ecole=student.ecole, eleve=student)
        .select_related("evaluation", "evaluation__soumatiere", "evaluation__periode", "evaluation__classe_de_cour")
        .order_by("-evaluation__date_evaluation", "-id")
    )
    absences = (
        AbsenceEleve.objects.filter(ecole=student.ecole, eleve=student)
        .select_related("classe_de_cour", "periode", "annee_scolaire")
        .order_by("-date_absence", "-id")
    )
    evaluations = Evaluation.objects.none()
    if student.classe_id:
        evaluations = (
            Evaluation.objects.filter(ecole=student.ecole, classe_de_cour=student.classe)
            .select_related("soumatiere", "periode", "professeur")
            .order_by("-date_evaluation", "-id")
        )
    payments = (
        Paiement.objects.filter(ecole=student.ecole, eleve=student)
        .select_related("frais", "frais__scolarite", "annee_scolaire")
        .order_by("-date_paiement", "-id")
    )
    fees = (
        FraisScolarite.objects.filter(ecole=student.ecole, eleve=student, actif=True)
        .select_related("scolarite", "annee_scolaire")
        .order_by("-annee_scolaire__libelle")
    )
    bulletins = Bulletin.objects.filter(ecole=student.ecole, eleve=student, verifie_enregistrement=True).select_related(
        "periode",
        "annee_scolaire",
        "classe_de_cour",
    )
    if current_year is not None:
        bulletins = bulletins.filter(annee_scolaire=current_year)
    bulletins = bulletins.order_by("-periode__ordre", "-id")
    latest_bulletin = bulletins.first()
    planning_context = {
        "planning_jours": [],
        "planning_rows": [],
        "planning_grid_rows": [],
        "planning_has_data": False,
    }
    if student.classe_id and current_year is not None:
        planning_context = _parent_planning_context(student.ecole, student.classe, current_year)

    total_paid = payments.aggregate(total=Sum("montant"))["total"] or 0
    total_due = sum((fee.scolarite.montant_total for fee in fees), 0)
    total_balance = total_due - total_paid
    if total_balance < 0:
        total_balance = 0

    return render(
        request,
        "portals/parent_dashboard.html",
        {
            "portal_title": "Espace parent",
            "student": student,
            "current_year": current_year,
            "notes": notes[:20],
            "absences": absences[:20],
            "evaluations": evaluations[:20],
            "payments": payments[:20],
            "fees": fees,
            "total_paid": total_paid,
            "total_due": total_due,
            "total_balance": total_balance,
            "latest_bulletin": latest_bulletin,
            "bulletins": bulletins[:20],
            "parent_section": selected_section,
            **planning_context,
        },
    )


@parent_required
def parent_bulletin_print(request, pk):
    student = request.parent_student
    bulletin = get_object_or_404(
        Bulletin.objects.select_related("eleve", "classe_de_cour", "periode", "annee_scolaire"),
        pk=pk,
        ecole=student.ecole,
        eleve=student,
        verifie_enregistrement=True,
    )

    request.ecole = student.ecole
    from enseignements.views import bulletin_print

    return bulletin_print(request, bulletin.pk)
