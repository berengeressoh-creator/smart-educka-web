from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re
from datetime import date, datetime
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from classes.models import AnneeScolaire, Classe, Niveau, Periode, SalleDeCours
from classes.utils import annee_active_pour_ecole
from ecoles.models import FonctionAdmin
from students.models import Eleve

from .forms import (
    AffectationNiveauEnseignantForm,
    BesoinHoraireClasseForm,
    BesoinHoraireNiveauForm,
    ClasseDeCourSoumatiereForm,
    ConfigurationPedagogiqueMatiereForm,
    CoursForm,
    DisponibiliteProfesseurFilterForm,
    EvaluationForm,
    EnseignantForm,
    FaireCourEnsForm,
    FonctionAdminForm,
    JourForm,
    MatiereForm,
    PlageHoraireForm,
    ManualPointageForm,
    PointageForm,
    PointageHoursRangeForm,
    PointageHoursTeacherForm,
    SalaryGenerationForm,
    TauxHoraireForm,
    TauxPermanentForm,
    AvanceSalaireForm,
    CotisationExceptionnelleForm,
    SalaireEnseignantForm,
    SalairePersonnelAdministratifForm,
    PersonnelAdministratifForm,
    RegroupementMatiereForm,
    HoraireOfficielNiveauForm,
    OfficialHoursLoadForm,
    SoumatiereNiveauCoefForm,
    SouMatiereForm,
    TimetableGenerationForm,
    TimetableManualMoveForm,
)
from .models import (
    AbsenceEleve,
    AffectationNiveauEnseignant,
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    Bulletin,
    ConfigurationPedagogiqueMatiere,
    CoefficientSoumatiereNiveau,
    ClasseDeCourSoumatiere,
    ConduiteEleve,
    Cours,
    CoursNonPlace,
    DisponibiliteProfesseur,
    Evaluation,
    Enseignant,
    FaireCourEns,
    GenerationEmploiDuTempsLog,
    HoraireOfficielNiveau,
    Jour,
    Matiere,
    MoyenneEleve,
    NoteEvaluation,
    PersonnelAdministratif,
    PlageHoraire,
    Pointage,
    RegroupementMatiere,
    SalaireEnseignant,
    SalairePersonnelAdministratif,
    SouMatiere,
    TauxHoraire,
    TauxPermanent,
    AvanceSalaire,
    CotisationExceptionnelle,
)
from .services.official_hours import (
    infer_serie_from_niveau_label,
    load_official_hours_to_level_requirements,
)
from .services.timetable_generator import generate_timetable
from .services_evaluations import calculer_moyennes_classe, eleves_actifs_qs, generer_bulletins_classe

NOTE_LIST_SEARCH_SESSION_KEY = "enseignements_note_list_last_search"
NOTE_LIST_FILTER_FIELDS = ("classe", "soumatiere", "periode", "evaluation", "eleve", "q")
LIST_PAGE_SIZE = 100


def _crud_context(title, item_label, list_url, form=None, object_list=None, object_name=None):
    return {
        "title": title,
        "item_label": item_label,
        "list_url": list_url,
        "form": form,
        "object_list": object_list,
        "object_name": object_name,
    }


def _pagination_query(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _paginate_items(request, items, per_page=LIST_PAGE_SIZE):
    paginator = Paginator(items, per_page)
    return paginator.get_page(request.GET.get("page") or 1)


def _handle_create_update(
    request,
    form_class,
    template_title,
    item_label,
    list_url_name,
    instance=None,
    template_name="enseignements/generic_form.html",
):
    ecole = getattr(request, "ecole", None)
    form = form_class(request.POST or None, request.FILES or None, instance=instance, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if hasattr(obj, "ecole_id"):
            if not ecole:
                messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
                return redirect("ecoles:selectionner_ecole")
            obj.ecole = ecole
        obj.save()
        form.save_m2m()
        messages.success(request, f"{item_label} enregistr?.")
        return redirect(list_url_name)
    return render(
        request,
        template_name,
        _crud_context(template_title, item_label, list_url_name, form=form),
    )


def _handle_delete(request, model, pk, item_label, list_url_name):
    ecole = getattr(request, "ecole", None)
    if hasattr(model, "ecole"):
        obj = get_object_or_404(model, pk=pk, ecole=ecole)
    else:
        obj = get_object_or_404(model, pk=pk)
    if request.method == "POST":
        obj.delete()
        messages.success(request, f"{item_label} supprim?.")
        return redirect(list_url_name)
    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        _crud_context(f"Supprimer {item_label}", item_label, list_url_name, object_name=obj),
    )


@login_required
def index(request):
    return render(request, "enseignements/index.html")


def _jour_ordre(libelle):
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


def _default_professor_availability(jour):
    return (getattr(jour, "jour", "") or "").strip().lower() != "samedi"


def _planning_context(ecole, classe, annee):
    jours = list(Jour.objects.all())
    jours.sort(key=lambda j: (_jour_ordre(j.jour), j.jour))

    plages = list(
        PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee).order_by("heure_debut")
    )

    cours_qs = (
        Cours.objects.filter(ecole=ecole, classe_de_cour=classe)
        .select_related("jour", "plage_horaire", "enseignant", "matiere", "salle_de_cour")
    )
    cours_rows = sorted(
        list(cours_qs),
        key=lambda c: (_jour_ordre(c.jour.jour), c.plage_horaire.heure_debut),
    )

    cells = {}
    for cours in cours_rows:
        cells[(cours.plage_horaire_id, cours.jour_id)] = cours

    edt_rows = []
    for p in plages:
        row_cells = []
        for j in jours:
            row_cells.append(cells.get((p.id, j.id)))
        edt_rows.append({"plage": p, "cells": row_cells})

    return {
        "jours": jours,
        "plages": plages,
        "cours_classe": cours_rows,
        "edt_rows": edt_rows,
    }


def _teacher_planning_context(ecole, enseignant, annee):
    jours = list(Jour.objects.all())
    jours.sort(key=lambda j: (_jour_ordre(j.jour), j.jour))
    plages = list(PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee, actif=True).order_by("ordre_creneau", "heure_debut"))
    cours_qs = (
        Cours.objects.filter(ecole=ecole, enseignant=enseignant, classe_de_cour__annee_scolaire=annee)
        .select_related("jour", "plage_horaire", "enseignant", "matiere", "classe_de_cour", "salle_de_cour")
    )
    cours_rows = sorted(list(cours_qs), key=lambda c: (_jour_ordre(c.jour.jour), c.plage_horaire.heure_debut))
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
        "jours": jours,
        "plages": plages,
        "cours_professeur": cours_rows,
        "edt_rows": edt_rows,
    }


def _sync_level_need_to_classes(besoin_niveau):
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


def _delete_level_need_from_classes(besoin_niveau):
    return BesoinHoraireClasse.objects.filter(
        ecole=besoin_niveau.ecole,
        annee_scolaire=besoin_niveau.annee_scolaire,
        classe__niveau=besoin_niveau.niveau,
        matiere=besoin_niveau.matiere,
    ).delete()[0]


@login_required
def planning_cours(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune ann?e scolaire active. S?lectionne d'abord une annee.")
        return redirect("classes:annee_list")

    classes_qs = (
        Classe.objects.filter(ecole=ecole, is_active=True, annee_scolaire=annee_active)
        .select_related("annee_scolaire", "niveau", "salle")
        .order_by("libelle")
    )

    selected_classe_id = request.GET.get("classe")
    if request.method == "POST":
        selected_classe_id = request.POST.get("classe") or selected_classe_id

    classe = None
    if selected_classe_id:
        classe = get_object_or_404(classes_qs, pk=selected_classe_id)

    enseignants_avec_heures_qs = (
        Enseignant.objects.filter(ecole=ecole)
        .filter(
            Q(volume_horaire__gt=0)
            | Q(faire_cours__actif=True, faire_cours__nombre_heures_par_semaine__gt=0)
        )
        .distinct()
        .order_by("nom_ens", "prenom_ens")
    )

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update_slot":
            cours_id = request.POST.get("cours_id")
            if not classe:
                messages.error(request, "S?lectionne une classe.")
                return redirect("enseignements:planning_cours")

            cours = get_object_or_404(Cours, pk=cours_id, ecole=ecole, classe_de_cour=classe)
            matiere_id = request.POST.get("matiere_id") or None
            enseignant_id = request.POST.get("enseignant_id") or None
            salle_id = request.POST.get("salle_id") or None

            if matiere_id:
                cours.matiere = get_object_or_404(Matiere, pk=matiere_id)
            else:
                cours.matiere = None

            if enseignant_id:
                cours.enseignant = get_object_or_404(enseignants_avec_heures_qs, pk=enseignant_id)
            else:
                cours.enseignant = None

            if salle_id:
                cours.salle_de_cour = get_object_or_404(SalleDeCours, pk=salle_id, ecole=ecole)
            else:
                cours.salle_de_cour = None

            if cours.matiere:
                cours.libelle_cour = cours.matiere.libelle_matiere
            elif cours.classe_de_cour and cours.jour and cours.plage_horaire:
                cours.libelle_cour = f"{cours.classe_de_cour.libelle} {cours.jour.jour} {cours.plage_horaire.plage_horaire}"

            cours.genere_automatiquement = False
            cours.valide_manuellement = bool(cours.matiere_id or cours.enseignant_id)
            if not cours.valide_manuellement:
                cours.date_generation = None

            try:
                cours.save(
                    update_fields=[
                        "matiere",
                        "enseignant",
                        "salle_de_cour",
                        "libelle_cour",
                        "genere_automatiquement",
                        "valide_manuellement",
                        "date_generation",
                    ]
                )
            except ValidationError as exc:
                message = "; ".join(
                    error
                    for errors in exc.message_dict.values()
                    for error in (errors if isinstance(errors, list) else [errors])
                ) or "Affectation invalide."
                if request.headers.get("x-requested-with") == "XMLHttpRequest":
                    return JsonResponse({"ok": False, "error": message}, status=400)
                messages.error(request, message)
                return redirect(f"{request.path}?classe={selected_classe_id}" if selected_classe_id else request.path)
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({"ok": True})
            messages.success(request, "Cours mis a jour.")
            return redirect(f"{request.path}?classe={selected_classe_id}" if selected_classe_id else request.path)

        if action == "initialiser":
            if not Jour.objects.exists():
                messages.error(request, "Impossible d'initialiser: ajoute d'abord les jours.")
                return redirect(f"{request.path}?classe={selected_classe_id}" if selected_classe_id else request.path)
            if not PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_active).exists():
                messages.error(request, "Impossible d'initialiser: ajoute d'abord les plages horaires.")
                return redirect(f"{request.path}?classe={selected_classe_id}" if selected_classe_id else request.path)

            jours = list(Jour.objects.all())
            plages = list(
                PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_active).order_by("heure_debut")
            )
            classes = list(
                Classe.objects.filter(ecole=ecole, is_active=True, annee_scolaire=annee_active)
                .select_related("annee_scolaire", "salle")
                .order_by("libelle")
            )

            with transaction.atomic():
                Cours.objects.filter(ecole=ecole, classe_de_cour__annee_scolaire=annee_active).delete()
                bulk = []
                for c in classes:
                    for j in jours:
                        for p in plages:
                            bulk.append(
                                Cours(
                                    libelle_cour=f"{c.libelle} {j.jour} {p.plage_horaire}",
                                    classe_de_cour=c,
                                    salle_de_cour=c.salle,
                                    ecole=ecole,
                                    jour=j,
                                    plage_horaire=p,
                                    libelle_annee_scolaire=c.annee_scolaire.libelle,
                                )
                            )
                Cours.objects.bulk_create(bulk, batch_size=1000)

            messages.success(request, "Initialisation des emplois du temps executee avec succes.")
            return redirect(f"{request.path}?classe={selected_classe_id}" if selected_classe_id else request.path)

    context = {
        "classes": classes_qs,
        "selected_classe": classe,
        "matieres": Matiere.objects.order_by("libelle_matiere"),
        "enseignants": enseignants_avec_heures_qs,
        "salles": SalleDeCours.objects.filter(ecole=ecole).order_by("libelle"),
    }
    if classe:
        context.update(_planning_context(ecole, classe, annee_active))

    return render(request, "enseignements/planning_form.html", context)


@login_required
def planning_cours_print(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")
    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune ann?e scolaire active.")
        return redirect("classes:annee_list")

    classe_id = request.GET.get("classe")
    if not classe_id:
        messages.error(request, "S?lectionne une classe a imprimer.")
        return redirect("enseignements:planning_cours")

    classe = get_object_or_404(Classe.objects.filter(ecole=ecole, annee_scolaire=annee_active), pk=classe_id)
    context = {"selected_classe": classe}
    context.update(_planning_context(ecole, classe, annee_active))
    return render(request, "enseignements/planning_print.html", context)


@login_required
def timetable_requirement_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    selected_annee_id = request.GET.get("annee_id")
    selected_niveau_id = request.GET.get("niveau_id")
    selected_classe_id = request.GET.get("classe_id")
    active_tab = request.GET.get("tab") or "niveau"
    active_year = annee_active_pour_ecole(ecole)

    annees = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
    selected_annee = active_year
    if selected_annee_id:
        selected_annee = get_object_or_404(annees, pk=selected_annee_id)

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).select_related("annee_scolaire", "niveau").order_by("libelle")
    filtered_classes_qs = classes_qs.filter(annee_scolaire=selected_annee) if selected_annee else classes_qs.none()
    niveaux = Niveau.objects.filter(id__in=filtered_classes_qs.values_list("niveau_id", flat=True).distinct()).order_by("libelle")
    selected_niveau = None
    if selected_niveau_id:
        selected_niveau = get_object_or_404(niveaux, pk=selected_niveau_id)
        filtered_classes_qs = filtered_classes_qs.filter(niveau=selected_niveau)

    selected_classe = None
    if selected_classe_id and selected_annee:
        selected_classe = get_object_or_404(filtered_classes_qs, pk=selected_classe_id)

    level_needs = BesoinHoraireNiveau.objects.filter(ecole=ecole).select_related("annee_scolaire", "niveau", "matiere")
    class_needs = BesoinHoraireClasse.objects.filter(ecole=ecole).select_related("annee_scolaire", "classe__niveau", "matiere")
    if selected_annee:
        level_needs = level_needs.filter(annee_scolaire=selected_annee)
        class_needs = class_needs.filter(annee_scolaire=selected_annee)
    if selected_niveau:
        level_needs = level_needs.filter(niveau=selected_niveau)
        class_needs = class_needs.filter(classe__niveau=selected_niveau)
    if selected_classe:
        level_needs = level_needs.filter(niveau=selected_classe.niveau)
        class_needs = class_needs.filter(classe=selected_classe)

    level_items = []
    for item in level_needs.order_by("niveau__libelle", "matiere__libelle_matiere"):
        target_count = filtered_classes_qs.filter(niveau=item.niveau).count() if selected_annee else 0
        level_items.append(
            {
                "type": "niveau",
                "source": item,
                "annee": item.annee_scolaire,
                "niveau": item.niveau,
                "classe": None,
                "matiere": item.matiere,
                "nombre_heures": item.nombre_heures,
                "target_count": target_count,
                "edit_url": reverse("enseignements:timetable_requirement_update", args=[item.pk]),
            }
        )
    class_items = []
    for item in class_needs.order_by("classe__libelle", "matiere__libelle_matiere"):
        class_items.append(
            {
                "type": "classe",
                "source": item,
                "annee": item.annee_scolaire,
                "niveau": item.classe.niveau,
                "classe": item.classe,
                "matiere": item.matiere,
                "nombre_heures": item.nombre_heures,
                "target_count": 1,
                "edit_url": reverse("enseignements:timetable_requirement_class_update", args=[item.pk]),
            }
        )

    context = {
        "title": "Besoins horaires",
        "active_tab": active_tab if active_tab in {"niveau", "classe"} else "niveau",
        "level_items": level_items,
        "class_items": class_items,
        "annees": annees,
        "niveaux": niveaux,
        "classes": filtered_classes_qs,
        "selected_annee": selected_annee,
        "selected_niveau": selected_niveau,
        "selected_classe": selected_classe,
    }
    return render(request, "enseignements/timetable_requirement_list.html", context)


def _official_series_choices(ecole, annee_scolaire, niveau):
    if not annee_scolaire or not niveau:
        return []
    rows = (
        HoraireOfficielNiveau.objects.filter(annee_scolaire=annee_scolaire, niveau=niveau, actif=True)
        .filter(Q(ecole=ecole) | Q(ecole__isnull=True))
        .exclude(serie__exact="")
        .values_list("serie", flat=True)
        .distinct()
    )
    return sorted({serie for serie in rows if serie})


@login_required
def official_hours_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    active_year = annee_active_pour_ecole(ecole)
    selected_annee_id = request.GET.get("annee_id")
    selected_niveau_id = request.GET.get("niveau_id")
    selected_serie = (request.GET.get("serie") or "").strip()

    annees = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
    selected_annee = active_year
    if selected_annee_id:
        selected_annee = get_object_or_404(annees, pk=selected_annee_id)

    niveaux = Niveau.objects.filter(
        id__in=HoraireOfficielNiveau.objects.values_list("niveau_id", flat=True).distinct()
    ).order_by("libelle")
    selected_niveau = get_object_or_404(niveaux, pk=selected_niveau_id) if selected_niveau_id else None

    items = (
        HoraireOfficielNiveau.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True))
        .select_related("annee_scolaire", "niveau", "matiere", "ecole")
        .order_by("-annee_scolaire__libelle", "niveau__libelle", "serie", "matiere__libelle_matiere")
    )
    if selected_annee:
        items = items.filter(annee_scolaire=selected_annee)
    if selected_niveau:
        items = items.filter(niveau=selected_niveau)
    if selected_serie:
        items = items.filter(serie__iexact=selected_serie)

    series_choices = sorted(
        {
            serie
            for serie in HoraireOfficielNiveau.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True))
            .exclude(serie__exact="")
            .values_list("serie", flat=True)
        }
    )

    return render(
        request,
        "enseignements/official_hours_list.html",
        {
            "title": "Horaires officiels",
            "items": items,
            "annees": annees,
            "niveaux": niveaux,
            "series_choices": series_choices,
            "selected_annee": selected_annee,
            "selected_niveau": selected_niveau,
            "selected_serie": selected_serie,
        },
    )


@login_required
def official_hours_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    form = HoraireOfficielNiveauForm(request.POST or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole if form.cleaned_data.get("portee") == "ecole" else None
        obj.save()
        messages.success(request, "Horaire officiel enregistre.")
        return redirect("enseignements:official_hours_list")

    return render(
        request,
        "enseignements/generic_form.html",
        _crud_context("Ajouter un horaire officiel", "horaire officiel", "enseignements:official_hours_list", form=form),
    )


@login_required
def official_hours_update(request, pk):
    ecole = getattr(request, "ecole", None)
    item = get_object_or_404(HoraireOfficielNiveau.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True)), pk=pk)
    form = HoraireOfficielNiveauForm(request.POST or None, instance=item, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole if form.cleaned_data.get("portee") == "ecole" else None
        obj.save()
        messages.success(request, "Horaire officiel mis a jour.")
        return redirect("enseignements:official_hours_list")
    return render(
        request,
        "enseignements/generic_form.html",
        _crud_context("Modifier un horaire officiel", "horaire officiel", "enseignements:official_hours_list", form=form),
    )


@login_required
def official_hours_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    item = get_object_or_404(HoraireOfficielNiveau.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True)), pk=pk)
    if request.method == "POST":
        item.delete()
        messages.success(request, "Horaire officiel supprime.")
        return redirect("enseignements:official_hours_list")
    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        {
            "title": "Supprimer un horaire officiel",
            "object_name": item,
            "list_url": "enseignements:official_hours_list",
        },
    )


@login_required
def pedagogical_rule_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    active_year = annee_active_pour_ecole(ecole)
    selected_annee_id = request.GET.get("annee_id")
    selected_niveau_id = request.GET.get("niveau_id")
    selected_matiere_id = request.GET.get("matiere_id")

    annees = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
    selected_annee = active_year
    if selected_annee_id:
        selected_annee = get_object_or_404(annees, pk=selected_annee_id)

    niveaux = Niveau.objects.filter(
        id__in=ConfigurationPedagogiqueMatiere.objects.values_list("niveau_id", flat=True).distinct()
    ).order_by("libelle")
    matieres = Matiere.objects.filter(
        id__in=ConfigurationPedagogiqueMatiere.objects.values_list("matiere_id", flat=True).distinct()
    ).order_by("libelle_matiere")

    selected_niveau = get_object_or_404(niveaux, pk=selected_niveau_id) if selected_niveau_id else None
    selected_matiere = get_object_or_404(matieres, pk=selected_matiere_id) if selected_matiere_id else None

    items = (
        ConfigurationPedagogiqueMatiere.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True))
        .select_related("annee_scolaire", "niveau", "matiere", "ecole")
        .order_by("-annee_scolaire__libelle", "niveau__libelle", "matiere__libelle_matiere")
    )
    if selected_annee:
        items = items.filter(annee_scolaire=selected_annee)
    if selected_niveau:
        items = items.filter(niveau=selected_niveau)
    if selected_matiere:
        items = items.filter(matiere=selected_matiere)

    return render(
        request,
        "enseignements/pedagogical_rule_list.html",
        {
            "title": "Configurations pedagogiques",
            "items": items,
            "annees": annees,
            "niveaux": niveaux,
            "matieres": matieres,
            "selected_annee": selected_annee,
            "selected_niveau": selected_niveau,
            "selected_matiere": selected_matiere,
        },
    )


@login_required
def pedagogical_rule_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    form = ConfigurationPedagogiqueMatiereForm(request.POST or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole if form.cleaned_data.get("portee") == "ecole" else None
        obj.save()
        messages.success(request, "Configuration pedagogique enregistree.")
        return redirect("enseignements:pedagogical_rule_list")

    return render(
        request,
        "enseignements/generic_form.html",
        _crud_context("Ajouter une configuration pedagogique", "configuration pedagogique", "enseignements:pedagogical_rule_list", form=form),
    )


@login_required
def pedagogical_rule_update(request, pk):
    ecole = getattr(request, "ecole", None)
    item = get_object_or_404(ConfigurationPedagogiqueMatiere.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True)), pk=pk)
    form = ConfigurationPedagogiqueMatiereForm(request.POST or None, instance=item, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole if form.cleaned_data.get("portee") == "ecole" else None
        obj.save()
        messages.success(request, "Configuration pedagogique mise a jour.")
        return redirect("enseignements:pedagogical_rule_list")
    return render(
        request,
        "enseignements/generic_form.html",
        _crud_context("Modifier une configuration pedagogique", "configuration pedagogique", "enseignements:pedagogical_rule_list", form=form),
    )


@login_required
def pedagogical_rule_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    item = get_object_or_404(ConfigurationPedagogiqueMatiere.objects.filter(Q(ecole=ecole) | Q(ecole__isnull=True)), pk=pk)
    if request.method == "POST":
        item.delete()
        messages.success(request, "Configuration pedagogique supprimee.")
        return redirect("enseignements:pedagogical_rule_list")
    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        {
            "title": "Supprimer une configuration pedagogique",
            "object_name": item,
            "list_url": "enseignements:pedagogical_rule_list",
        },
    )


@login_required
def timetable_requirement_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    action = request.POST.get("action")
    form_data = request.POST if action != "load_official" else None
    form = BesoinHoraireNiveauForm(form_data, ecole=ecole)
    load_form_data = request.POST if action == "load_official" else None
    load_form = OfficialHoursLoadForm(load_form_data, ecole=ecole)

    if request.method == "POST" and action == "load_official":
        if load_form.is_valid():
            annee = load_form.cleaned_data["annee_scolaire"]
            niveau = load_form.cleaned_data["niveau"]
            overwrite_existing = load_form.cleaned_data["overwrite_existing"]
            update_missing_only = load_form.cleaned_data["update_missing_only"]
            serie = request.POST.get("official_serie") or infer_serie_from_niveau_label(niveau.libelle)
            result = load_official_hours_to_level_requirements(
                ecole=ecole,
                annee_scolaire=annee,
                niveau=niveau,
                serie=serie,
                overwrite=overwrite_existing,
                update_missing_only=update_missing_only,
            )
            if not result.total_reference_rows:
                messages.warning(request, "Aucun horaire officiel actif n'existe pour ce niveau sur l'annee choisie.")
            else:
                message = (
                    f"{result.total_reference_rows} reference(s) officielle(s) trouvee(s), "
                    f"{result.created_level_needs} besoin(s) cree(s), "
                    f"{result.updated_level_needs} besoin(s) mis a jour, "
                    f"{result.synced_class_needs} ligne(s) classe synchronisee(s)."
                )
                if result.rounded_rows:
                    message += f" {result.rounded_rows} volume(s) fractionnaire(s) ont ete arrondis a l'heure superieure pour les besoins actifs."
                if result.skipped_existing_rows:
                    message += f" {result.skipped_existing_rows} ligne(s) existante(s) conservee(s)."
                messages.success(request, message)

            initial = {"annee_scolaire": annee, "niveau": niveau}
            form = BesoinHoraireNiveauForm(ecole=ecole, initial=initial)
            load_form = OfficialHoursLoadForm(ecole=ecole, initial=initial)
    elif request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.save()
        count = _sync_level_need_to_classes(obj)
        messages.success(request, f"Besoin horaire enregistre et applique a {count} classe(s) du niveau {obj.niveau}.")
        initial = {"annee_scolaire": obj.annee_scolaire, "niveau": obj.niveau}
        form = BesoinHoraireNiveauForm(ecole=ecole, initial=initial)
        load_form = OfficialHoursLoadForm(ecole=ecole, initial=initial)

    recent_items = (
        BesoinHoraireNiveau.objects.filter(ecole=ecole)
        .select_related("annee_scolaire", "niveau", "matiere")
        .order_by("-date_modification", "-id")[:20]
    )
    load_selected_annee = None
    load_selected_niveau = None
    load_annee_value = load_form["annee_scolaire"].value()
    load_niveau_value = load_form["niveau"].value()
    if load_annee_value:
        load_selected_annee = AnneeScolaire.objects.filter(pk=load_annee_value).first()
    elif getattr(load_form.initial.get("annee_scolaire"), "pk", None):
        load_selected_annee = load_form.initial.get("annee_scolaire")

    if load_niveau_value:
        load_selected_niveau = Niveau.objects.filter(pk=load_niveau_value).first()
    elif getattr(load_form.initial.get("niveau"), "pk", None):
        load_selected_niveau = load_form.initial.get("niveau")

    return render(
        request,
        "enseignements/timetable_requirement_form.html",
        {
            "title": "Ajouter un besoin horaire par niveau",
            "form": form,
            "load_form": load_form,
            "recent_items": recent_items,
            "list_url": "enseignements:timetable_requirement_list",
            "mode": "niveau",
            "official_series_choices": _official_series_choices(ecole, load_selected_annee, load_selected_niveau),
            "selected_official_serie": request.POST.get("official_serie", ""),
        },
    )


@login_required
def timetable_requirement_update(request, pk):
    ecole = getattr(request, "ecole", None)
    instance = get_object_or_404(BesoinHoraireNiveau, pk=pk, ecole=ecole)
    form = BesoinHoraireNiveauForm(request.POST or None, instance=instance, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.save()
        count = _sync_level_need_to_classes(obj)
        messages.success(request, f"Besoin horaire du niveau mis a jour pour {count} classe(s).")
        return redirect("enseignements:timetable_requirement_list")
    return render(request, "enseignements/generic_form.html", _crud_context("Modifier un besoin horaire par niveau", "besoin horaire", "enseignements:timetable_requirement_list", form=form))


@login_required
def timetable_requirement_class_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")
    form = BesoinHoraireClasseForm(request.POST or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.save()
        messages.success(request, "Surcharge horaire enregistree pour cette classe uniquement.")
        form = BesoinHoraireClasseForm(ecole=ecole)

    recent_items = (
        BesoinHoraireClasse.objects.filter(ecole=ecole)
        .select_related("annee_scolaire", "classe__niveau", "matiere")
        .order_by("-date_modification", "-id")[:20]
    )
    return render(
        request,
        "enseignements/timetable_requirement_form.html",
        {
            "title": "Personnaliser un besoin horaire par classe",
            "form": form,
            "recent_items": recent_items,
            "list_url": "enseignements:timetable_requirement_list",
            "mode": "classe",
        },
    )


@login_required
def timetable_requirement_class_update(request, pk):
    ecole = getattr(request, "ecole", None)
    instance = get_object_or_404(BesoinHoraireClasse, pk=pk, ecole=ecole)
    form = BesoinHoraireClasseForm(request.POST or None, instance=instance, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.save()
        messages.success(request, "Surcharge horaire de la classe mise a jour.")
        return redirect("enseignements:timetable_requirement_list")
    return render(request, "enseignements/generic_form.html", _crud_context("Modifier une surcharge horaire par classe", "besoin horaire classe", "enseignements:timetable_requirement_list", form=form))


@login_required
def timetable_requirement_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    obj = get_object_or_404(BesoinHoraireNiveau, pk=pk, ecole=ecole)
    if request.method == "POST":
        deleted_count = _delete_level_need_from_classes(obj)
        obj.delete()
        messages.success(request, f"Besoin horaire supprime avec {deleted_count} ligne(s) classe associee(s).")
        return redirect("enseignements:timetable_requirement_list")
    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        {
            "title": "Supprimer un besoin horaire",
            "object_name": obj,
            "list_url": "enseignements:timetable_requirement_list",
        },
    )


@login_required
def timetable_requirement_class_delete(request, pk):
    return _handle_delete(request, BesoinHoraireClasse, pk, "surcharge horaire", "enseignements:timetable_requirement_list")


@login_required
def timetable_teacher_level_assignment(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    initial = {}
    if request.GET.get("annee_scolaire"):
        initial["annee_scolaire"] = request.GET.get("annee_scolaire")
    if request.GET.get("professeur"):
        initial["professeur"] = request.GET.get("professeur")

    form_data = request.POST if request.method == "POST" else None
    form = AffectationNiveauEnseignantForm(form_data, ecole=ecole, initial=initial)
    if request.method == "POST" and form.is_valid():
        annee = form.cleaned_data["annee_scolaire"]
        professeur = form.cleaned_data["professeur"]
        niveaux = list(form.cleaned_data["niveaux"])
        AffectationNiveauEnseignant.objects.filter(ecole=ecole, annee_scolaire=annee, professeur=professeur).delete()
        for niveau in niveaux:
            AffectationNiveauEnseignant.objects.create(
                ecole=ecole,
                annee_scolaire=annee,
                professeur=professeur,
                niveau=niveau,
                actif=True,
            )
        messages.success(request, "Affectation des niveaux enregistree pour ce professeur.")
        query = urlencode({"annee_scolaire": annee.id})
        return redirect(f"{reverse('enseignements:timetable_teacher_level_assignment')}?{query}")

    if request.method == "GET" and initial:
        form = AffectationNiveauEnseignantForm(None, ecole=ecole, initial=initial)

    selected_annee = None
    selected_professeur = None
    rows = []
    if initial:
        selected_annee = AnneeScolaire.objects.filter(pk=initial.get("annee_scolaire")).first()
        selected_professeur = Enseignant.objects.filter(pk=initial.get("professeur"), ecole=ecole).first()
    elif request.method == "POST" and form.is_valid():
        selected_annee = form.cleaned_data.get("annee_scolaire")
        selected_professeur = form.cleaned_data.get("professeur")

    if selected_annee:
        qs = (
            AffectationNiveauEnseignant.objects.filter(ecole=ecole, annee_scolaire=selected_annee, actif=True)
            .select_related("professeur", "niveau")
            .order_by("professeur__nom_ens", "niveau__libelle")
        )
        grouped = defaultdict(list)
        for item in qs:
            grouped[item.professeur].append(item.niveau)
        rows = [{"professeur": professeur, "niveaux": niveaux} for professeur, niveaux in grouped.items()]

    return render(
        request,
        "enseignements/timetable_teacher_level_assignment.html",
        {
            "title": "Affectation des classes",
            "form": form,
            "selected_annee": selected_annee,
            "selected_professeur": selected_professeur,
            "rows": rows,
        },
    )


@login_required
def timetable_availability(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    filter_form = DisponibiliteProfesseurFilterForm(request.GET or None, ecole=ecole)
    active_year = annee_active_pour_ecole(ecole)
    selected_annee = active_year
    selected_professeur = None

    if filter_form.is_valid():
        selected_annee = filter_form.cleaned_data.get("annee_scolaire") or active_year
        selected_professeur = filter_form.cleaned_data.get("professeur")

    jours = list(Jour.objects.all().order_by("ordre_jour", "jour"))
    plages = list(PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=selected_annee, actif=True).order_by("ordre_creneau", "heure_debut")) if selected_annee else []

    if request.method == "POST":
        filter_form = DisponibiliteProfesseurFilterForm(request.POST, ecole=ecole)
        if filter_form.is_valid():
            selected_annee = filter_form.cleaned_data.get("annee_scolaire") or active_year
            selected_professeur = filter_form.cleaned_data.get("professeur")
            jours = list(Jour.objects.all().order_by("ordre_jour", "jour"))
            plages = list(PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=selected_annee, actif=True).order_by("ordre_creneau", "heure_debut")) if selected_annee else []
            if selected_professeur and selected_annee:
                volume_horaire = (request.POST.get("volume_horaire") or "").strip()
                if volume_horaire:
                    try:
                        selected_professeur.volume_horaire = Decimal(volume_horaire.replace(",", "."))
                        selected_professeur.save(update_fields=["volume_horaire"])
                    except (InvalidOperation, ValueError):
                        messages.error(request, "Le nombre d'heures par semaine est invalide.")
                        return redirect("enseignements:timetable_availability")
                checked_keys = set(request.POST.getlist("disponibilites"))
                existing = {
                    (item.jour_id, item.plage_horaire_id): item
                    for item in DisponibiliteProfesseur.objects.filter(
                        ecole=ecole,
                        annee_scolaire=selected_annee,
                        professeur=selected_professeur,
                    )
                }
                to_update = []
                to_create = []
                for jour in jours:
                    for plage in plages:
                        key = f"{jour.id}-{plage.id}"
                        is_available = key in checked_keys
                        instance = existing.get((jour.id, plage.id))
                        if instance:
                            if instance.disponible != is_available:
                                instance.disponible = is_available
                                to_update.append(instance)
                        else:
                            to_create.append(
                                DisponibiliteProfesseur(
                                    ecole=ecole,
                                    annee_scolaire=selected_annee,
                                    professeur=selected_professeur,
                                    jour=jour,
                                    plage_horaire=plage,
                                    disponible=is_available,
                                )
                            )
                if to_create:
                    DisponibiliteProfesseur.objects.bulk_create(to_create, batch_size=200)
                if to_update:
                    DisponibiliteProfesseur.objects.bulk_update(to_update, ["disponible"])
                messages.success(request, "Disponibilites du professeur mises a jour.")
                query = urlencode({"professeur": selected_professeur.id, "annee_scolaire": selected_annee.id})
                return redirect(f"{reverse('enseignements:timetable_availability')}?{query}")

    availability_map = {}
    if selected_professeur and selected_annee:
        for item in DisponibiliteProfesseur.objects.filter(
            ecole=ecole,
            annee_scolaire=selected_annee,
            professeur=selected_professeur,
        ):
            availability_map[(item.jour_id, item.plage_horaire_id)] = item.disponible

    grid_rows = []
    for plage in plages:
        cells = []
        for jour in jours:
            cells.append(
                {
                    "jour": jour,
                    "plage": plage,
                    "checked": availability_map.get((jour.id, plage.id), _default_professor_availability(jour)) is True,
                    "key": f"{jour.id}-{plage.id}",
                }
            )
        grid_rows.append({"plage": plage, "cells": cells})

    return render(
        request,
        "enseignements/timetable_availability.html",
        {
            "title": "Disponibilites professeurs",
            "filter_form": filter_form,
            "selected_annee": selected_annee,
            "selected_professeur": selected_professeur,
            "jours": jours,
            "grid_rows": grid_rows,
        },
    )


@login_required
def timetable_generation(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    report = None
    form = TimetableGenerationForm(request.POST or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        annee = form.cleaned_data["annee_scolaire"]
        niveau = form.cleaned_data.get("niveau")
        classes = list(form.cleaned_data["classes"])
        if niveau and not classes:
            classes = list(Classe.objects.filter(ecole=ecole, annee_scolaire=annee, niveau=niveau, is_active=True))
        dry_run = request.POST.get("action") == "simulate"
        report = generate_timetable(
            ecole=ecole,
            annee_scolaire=annee,
            classes=classes or None,
            dry_run=dry_run,
            cree_par=request.user if not dry_run else None,
        )
        if dry_run:
            messages.success(request, "Simulation terminee. Consulte le rapport avant enregistrement.")
        else:
            messages.success(request, "Generation automatique terminee et enregistree.")

    latest_logs = GenerationEmploiDuTempsLog.objects.filter(ecole=ecole).select_related("annee_scolaire", "cree_par")[:10]
    return render(
        request,
        "enseignements/timetable_generation.html",
        {
            "title": "Generation automatique des emplois du temps",
            "form": form,
            "report": report,
            "latest_logs": latest_logs,
        },
    )


@login_required
def timetable_visualization(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    active_year = annee_active_pour_ecole(ecole)
    annees = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
    selected_annee = active_year
    if request.GET.get("annee_id"):
        selected_annee = get_object_or_404(annees, pk=request.GET.get("annee_id"))

    classes = Classe.objects.filter(ecole=ecole, is_active=True).select_related("annee_scolaire", "niveau").order_by("libelle")
    enseignants = Enseignant.objects.filter(ecole=ecole).order_by("nom_ens", "prenom_ens")
    selected_classe = None
    selected_professeur = None
    mode = "classe"

    if request.GET.get("classe_id") and selected_annee:
        selected_classe = get_object_or_404(classes.filter(annee_scolaire=selected_annee), pk=request.GET.get("classe_id"))
    if request.GET.get("professeur_id"):
        selected_professeur = get_object_or_404(enseignants, pk=request.GET.get("professeur_id"))
        mode = "professeur"
    elif not selected_classe and selected_annee:
        selected_classe = classes.filter(annee_scolaire=selected_annee).first()

    context = {
        "title": "Visualisation des emplois du temps",
        "annees": annees,
        "selected_annee": selected_annee,
        "classes": classes.filter(annee_scolaire=selected_annee) if selected_annee else classes.none(),
        "enseignants": enseignants,
        "selected_classe": selected_classe,
        "selected_professeur": selected_professeur,
        "mode": mode,
    }
    if mode == "professeur" and selected_professeur and selected_annee:
        context.update(_teacher_planning_context(ecole, selected_professeur, selected_annee))
    elif selected_classe and selected_annee:
        context.update(_planning_context(ecole, selected_classe, selected_annee))

    return render(request, "enseignements/timetable_visualization.html", context)


@login_required
def timetable_manual_edit(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    active_year = annee_active_pour_ecole(ecole)
    form = TimetableManualMoveForm(request.POST or None, ecole=ecole, annee_scolaire=active_year)
    if request.method == "POST" and form.is_valid():
        cours = form.cleaned_data["cours"]
        cours.jour = form.cleaned_data["jour"]
        cours.plage_horaire = form.cleaned_data["plage_horaire"]
        salle = form.cleaned_data.get("salle_de_cour")
        if salle:
            cours.salle_de_cour = salle
        cours.genere_automatiquement = False
        cours.valide_manuellement = form.cleaned_data.get("valide_manuellement", False)
        try:
            cours.save(
                update_fields=[
                    "jour",
                    "plage_horaire",
                    "salle_de_cour",
                    "genere_automatiquement",
                    "valide_manuellement",
                    "updated_at",
                ]
            )
        except ValidationError as exc:
            for errors in exc.message_dict.values():
                for error in (errors if isinstance(errors, list) else [errors]):
                    form.add_error(None, error)
        else:
            messages.success(request, "Cours deplace avec succes.")
            query = urlencode({"annee_id": active_year.id, "classe_id": cours.classe_de_cour_id})
            return redirect(f"{reverse('enseignements:timetable_visualization')}?{query}")

    recent_courses = (
        Cours.objects.filter(ecole=ecole, classe_de_cour__annee_scolaire=active_year, matiere__isnull=False)
        .select_related("classe_de_cour", "jour", "plage_horaire", "matiere", "enseignant")
        .order_by("classe_de_cour__libelle", "jour__ordre_jour", "plage_horaire__ordre_creneau")[:40]
    )
    return render(
        request,
        "enseignements/timetable_manual_edit.html",
        {
            "title": "Correction manuelle de l'emploi du temps",
            "form": form,
            "recent_courses": recent_courses,
        },
    )


@login_required
def timetable_generation_report(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    logs = GenerationEmploiDuTempsLog.objects.filter(ecole=ecole).select_related("annee_scolaire", "cree_par")
    selected_log = logs.first()
    if request.GET.get("log_id"):
        selected_log = get_object_or_404(logs, pk=request.GET.get("log_id"))
    non_places = CoursNonPlace.objects.filter(log=selected_log).select_related("classe", "matiere", "professeur") if selected_log else CoursNonPlace.objects.none()
    return render(
        request,
        "enseignements/timetable_generation_report.html",
        {
            "title": "Rapports de generation EDT",
            "logs": logs[:30],
            "selected_log": selected_log,
            "non_places": non_places,
        },
    )


def _enseignant_filters_and_queryset(ecole, selected):
    classes_base_qs = (
        Classe.objects.filter(ecole=ecole)
        .select_related("niveau", "annee_scolaire")
        .order_by("-annee_scolaire__libelle", "niveau__libelle", "libelle")
    )
    annees = AnneeScolaire.objects.filter(classes__ecole=ecole).distinct().order_by("-libelle")
    niveaux = Niveau.objects.filter(classes__ecole=ecole).distinct().order_by("libelle")

    classes_qs = classes_base_qs
    niveaux_qs = niveaux
    if selected["annee_scolaire"]:
        classes_qs = classes_qs.filter(annee_scolaire_id=selected["annee_scolaire"])
        niveaux_qs = niveaux_qs.filter(classes__ecole=ecole, classes__annee_scolaire_id=selected["annee_scolaire"]).distinct()
    if selected["niveau"]:
        classes_qs = classes_qs.filter(niveau_id=selected["niveau"])
        annees = annees.filter(classes__ecole=ecole, classes__niveau_id=selected["niveau"]).distinct()

    teacher_links_qs = FaireCourEns.objects.filter(
        classe_de_cour__isnull=False,
        classe_de_cour__ecole=ecole,
    ).select_related("classe_de_cour", "classe_de_cour__niveau", "classe_de_cour__annee_scolaire")

    if selected["annee_scolaire"]:
        teacher_links_qs = teacher_links_qs.filter(classe_de_cour__annee_scolaire_id=selected["annee_scolaire"])
    if selected["niveau"]:
        teacher_links_qs = teacher_links_qs.filter(classe_de_cour__niveau_id=selected["niveau"])
    if selected["classe"]:
        teacher_links_qs = teacher_links_qs.filter(classe_de_cour_id=selected["classe"])

    enseignants_qs = (
        Enseignant.objects.filter(ecole=ecole)
        .select_related("matiere", "autre_matiere_1", "autre_matiere_2")
        .prefetch_related(Prefetch("faire_cours", queryset=teacher_links_qs.order_by("classe_de_cour__libelle")))
        .order_by("nom_ens", "prenom_ens")
    )
    if selected["annee_scolaire"]:
        enseignants_qs = enseignants_qs.filter(faire_cours__in=teacher_links_qs).distinct()

    rows = []
    for enseignant in enseignants_qs:
        links = []
        seen_class_ids = set()
        for link in enseignant.faire_cours.all():
            classe = link.classe_de_cour
            if not classe or classe.id in seen_class_ids:
                continue
            seen_class_ids.add(classe.id)
            links.append(classe)

        rows.append(
            {
                "enseignant": enseignant,
                "classes": links,
                "classes_labels": ", ".join(classe.libelle for classe in links) or "-",
                "niveaux_labels": ", ".join(dict.fromkeys(classe.niveau.libelle for classe in links if classe.niveau_id)) or "-",
                "annees_labels": ", ".join(
                    dict.fromkeys(classe.annee_scolaire.libelle for classe in links if classe.annee_scolaire_id)
                )
                or "-",
            }
        )

    print_query = _pointage_query_string(selected)
    return {
        "annees": annees,
        "niveaux": niveaux_qs,
        "classes": classes_qs,
        "rows": rows,
        "print_query": print_query,
    }


@login_required
def enseignant_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    default_annee = str(annee_active.id) if annee_active and "annee_scolaire" not in request.GET else ""
    selected = {
        "annee_scolaire": (request.GET.get("annee_scolaire", default_annee) or "").strip(),
        "niveau": (request.GET.get("niveau") or "").strip(),
        "classe": (request.GET.get("classe") or "").strip(),
    }
    data = _enseignant_filters_and_queryset(ecole, selected)
    page_obj = _paginate_items(request, data["rows"])

    return render(
        request,
        "enseignements/enseignant_list.html",
        {
            "title": "Liste des enseignants",
            "rows": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "annees": data["annees"],
            "niveaux": data["niveaux"],
            "classes": data["classes"],
            "selected": selected,
            "result_count": len(data["rows"]),
            "print_query": data["print_query"],
        },
    )


@login_required
def enseignant_list_print(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    default_annee = str(annee_active.id) if annee_active and "annee_scolaire" not in request.GET else ""
    selected = {
        "annee_scolaire": (request.GET.get("annee_scolaire", default_annee) or "").strip(),
        "niveau": (request.GET.get("niveau") or "").strip(),
        "classe": (request.GET.get("classe") or "").strip(),
    }
    data = _enseignant_filters_and_queryset(ecole, selected)

    selected_annee = data["annees"].filter(pk=selected["annee_scolaire"]).first() if selected["annee_scolaire"] else None
    selected_niveau = data["niveaux"].filter(pk=selected["niveau"]).first() if selected["niveau"] else None
    selected_classe = data["classes"].filter(pk=selected["classe"]).first() if selected["classe"] else None

    return render(
        request,
        "enseignements/enseignant_list_print.html",
        {
            "title": "Liste des enseignants",
            "ecole": ecole,
            "rows": data["rows"],
            "selected_annee": selected_annee,
            "selected_niveau": selected_niveau,
            "selected_classe": selected_classe,
            "show_niveau_column": selected_classe is None,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def enseignant_create(request):
    return _handle_create_update(
        request,
        EnseignantForm,
        "Ajouter un enseignant",
        "enseignant",
        "enseignements:enseignant_list",
        template_name="enseignements/enseignant_form.html",
    )


@login_required
def enseignant_update(request, pk):
    return _handle_create_update(
        request,
        EnseignantForm,
        "Modifier un enseignant",
        "enseignant",
        "enseignements:enseignant_list",
        instance=get_object_or_404(Enseignant, pk=pk, ecole=getattr(request, "ecole", None)),
        template_name="enseignements/enseignant_form.html",
    )


@login_required
def enseignant_delete(request, pk):
    return _handle_delete(request, Enseignant, pk, "enseignant", "enseignements:enseignant_list")


@login_required
def fonction_admin_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    items_qs = (
        FonctionAdmin.objects.filter(ecole=ecole)
        .select_related("annee_scolaire")
        .order_by("libelle_fonction")
    )

    edit_id = request.GET.get("edit") or request.POST.get("editing_id")
    editing = items_qs.filter(pk=edit_id).first() if edit_id else None
    if edit_id and not editing and request.method == "GET":
        messages.error(request, "Fonction introuvable.")
        return redirect("enseignements:fonction_admin_list")

    if request.method == "POST":
        action = request.POST.get("action", "save")

        if action == "delete":
            fonction_id = request.POST.get("fonction_id")
            fonction = get_object_or_404(items_qs, pk=fonction_id)
            fonction.delete()
            messages.success(request, "Fonction administrative supprim?e.")
            return redirect("enseignements:fonction_admin_list")

        form = FonctionAdminForm(request.POST, ecole=ecole, instance=editing)
        if form.is_valid():
            fonction = form.save(commit=False)
            fonction.ecole = ecole
            fonction.save()
            messages.success(
                request,
                "Fonction administrative mise ? jour." if editing else "Fonction administrative ajout?e.",
            )
            return redirect("enseignements:fonction_admin_list")
    else:
        form = FonctionAdminForm(ecole=ecole, instance=editing)
    page_obj = _paginate_items(request, items_qs)

    return render(
        request,
        "enseignements/fonction_admin_list.html",
        {
            "form": form,
            "fonctions": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "editing": editing,
        },
    )


@login_required
def personnel_admin_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    selected_annee_id = (request.GET.get("annee_scolaire") or (str(annee_active.id) if annee_active else "")).strip()
    annees_qs = AnneeScolaire.objects.filter(fonctions_admin__ecole=ecole).distinct().order_by("-libelle")
    personnels_qs = (
        PersonnelAdministratif.objects.filter(ecole=ecole)
        .select_related("fonction_admin", "fonction_admin__annee_scolaire", "user")
        .order_by("nom_personnel", "prenoms_personnel", "matricule_personnel")
    )
    if selected_annee_id:
        personnels_qs = personnels_qs.filter(fonction_admin__annee_scolaire_id=selected_annee_id)

    print_query = _pointage_query_string({"annee_scolaire": selected_annee_id})
    selected_annee = annees_qs.filter(pk=selected_annee_id).first() if selected_annee_id else None
    result_count = personnels_qs.count()
    page_obj = _paginate_items(request, personnels_qs)
    return render(
        request,
        "enseignements/personnel_admin_list.html",
        {
            "personnels": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "annees": annees_qs,
            "selected_annee_id": selected_annee_id,
            "selected_annee": selected_annee,
            "annee_active": annee_active,
            "result_count": result_count,
            "print_query": print_query,
        },
    )


@login_required
def personnel_admin_list_print(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    selected_annee_id = (request.GET.get("annee_scolaire") or (str(annee_active.id) if annee_active else "")).strip()
    annees_qs = AnneeScolaire.objects.filter(fonctions_admin__ecole=ecole).distinct().order_by("-libelle")
    personnels_qs = (
        PersonnelAdministratif.objects.filter(ecole=ecole)
        .select_related("fonction_admin", "fonction_admin__annee_scolaire", "user")
        .order_by("nom_personnel", "prenoms_personnel", "matricule_personnel")
    )
    if selected_annee_id:
        personnels_qs = personnels_qs.filter(fonction_admin__annee_scolaire_id=selected_annee_id)

    selected_annee = annees_qs.filter(pk=selected_annee_id).first() if selected_annee_id else None
    return render(
        request,
        "enseignements/personnel_admin_list_print.html",
        {
            "title": "Liste du personnel administratif",
            "ecole": ecole,
            "personnels": personnels_qs,
            "selected_annee": selected_annee,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def personnel_admin_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    form = PersonnelAdministratifForm(request.POST or None, request.FILES or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        personnel = form.save(commit=False)
        personnel.ecole = ecole

        username = form.cleaned_data.get("account_username")
        password = form.cleaned_data.get("account_password")
        if username:
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=personnel.nom_personnel,
                last_name=personnel.prenoms_personnel,
                email=personnel.email,
            )
            personnel.user = user

        personnel.save()
        messages.success(request, "Personnel administratif enregistr?.")
        return redirect("enseignements:personnel_admin_list")

    return render(
        request,
        "enseignements/personnel_admin_form.html",
        {"form": form, "title": "Ajouter personnel administratif", "editing": False},
    )


@login_required
def personnel_admin_update(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    instance = get_object_or_404(PersonnelAdministratif, pk=pk, ecole=ecole)
    form = PersonnelAdministratifForm(request.POST or None, request.FILES or None, instance=instance, ecole=ecole)

    if request.method == "POST" and form.is_valid():
        personnel = form.save(commit=False)
        username = form.cleaned_data.get("account_username")
        password = form.cleaned_data.get("account_password")

        if username:
            if personnel.user:
                user = personnel.user
                user.username = username
                user.first_name = personnel.nom_personnel
                user.last_name = personnel.prenoms_personnel
                user.email = personnel.email
                if password:
                    user.set_password(password)
                user.save()
            else:
                user = User.objects.create_user(
                    username=username,
                    password=password,
                    first_name=personnel.nom_personnel,
                    last_name=personnel.prenoms_personnel,
                    email=personnel.email,
                )
                personnel.user = user
        elif personnel.user:
            # Conserve le compte existant si username retire du formulaire
            personnel.user.first_name = personnel.nom_personnel
            personnel.user.last_name = personnel.prenoms_personnel
            personnel.user.email = personnel.email
            if password:
                personnel.user.set_password(password)
            personnel.user.save()

        personnel.save()
        messages.success(request, "Personnel administratif mis a jour.")
        return redirect("enseignements:personnel_admin_list")

    return render(
        request,
        "enseignements/personnel_admin_form.html",
        {"form": form, "title": "Modifier personnel administratif", "editing": True, "personnel": instance},
    )


@login_required
def personnel_admin_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    instance = get_object_or_404(PersonnelAdministratif, pk=pk, ecole=ecole)
    if request.method == "POST":
        instance.delete()
        messages.success(request, "Personnel administratif supprim?.")
    return redirect("enseignements:personnel_admin_list")


@login_required
def matiere_list(request):
    items = Matiere.objects.select_related("regroupement").order_by("libelle_matiere")
    page_obj = _paginate_items(request, items)
    context = _crud_context("Matieres", "matiere", "enseignements:matiere_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def matiere_create(request):
    return _handle_create_update(request, MatiereForm, "Ajouter une matiere", "matiere", "enseignements:matiere_list")


@login_required
def matiere_update(request, pk):
    return _handle_create_update(
        request,
        MatiereForm,
        "Modifier une matiere",
        "matiere",
        "enseignements:matiere_list",
        instance=get_object_or_404(Matiere, pk=pk),
    )


@login_required
def matiere_delete(request, pk):
    return _handle_delete(request, Matiere, pk, "matiere", "enseignements:matiere_list")


@login_required
def soumatiere_list(request):
    items = SouMatiere.objects.select_related("matiere").order_by("libelle_soumatiere")
    page_obj = _paginate_items(request, items)
    context = _crud_context("Soumatieres", "soumatiere", "enseignements:soumatiere_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def soumatiere_create(request):
    return _handle_create_update(
        request,
        SouMatiereForm,
        "Ajouter une soumatiere",
        "soumatiere",
        "enseignements:soumatiere_list",
    )


@login_required
def soumatiere_update(request, pk):
    return _handle_create_update(
        request,
        SouMatiereForm,
        "Modifier une soumatiere",
        "soumatiere",
        "enseignements:soumatiere_list",
        instance=get_object_or_404(SouMatiere, pk=pk),
    )


@login_required
def soumatiere_delete(request, pk):
    return _handle_delete(request, SouMatiere, pk, "soumatiere", "enseignements:soumatiere_list")


@login_required
def cours_list(request):
    ecole = getattr(request, "ecole", None)
    annee_active = annee_active_pour_ecole(ecole) if ecole else None
    if annee_active:
        items = (
            Cours.objects.filter(ecole=ecole, classe_de_cour__annee_scolaire=annee_active)
            .select_related("enseignant", "classe_de_cour", "jour")
            .order_by("libelle_cour")
        )
    else:
        items = Cours.objects.none()
    page_obj = _paginate_items(request, items)
    context = _crud_context("Cours", "cours", "enseignements:cours_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def cours_create(request):
    return _handle_create_update(request, CoursForm, "Ajouter un cours", "cours", "enseignements:cours_list")


@login_required
def cours_update(request, pk):
    return _handle_create_update(
        request,
        CoursForm,
        "Modifier un cours",
        "cours",
        "enseignements:cours_list",
        instance=get_object_or_404(Cours, pk=pk, ecole=getattr(request, "ecole", None)),
    )


@login_required
def cours_delete(request, pk):
    return _handle_delete(request, Cours, pk, "cours", "enseignements:cours_list")


@login_required
def plagehoraire_list(request):
    ecole = getattr(request, "ecole", None)
    annee_active = annee_active_pour_ecole(ecole) if ecole else None
    if annee_active:
        items = (
            PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_active)
            .select_related("ecole", "annee_scolaire")
            .order_by("heure_debut")
        )
    else:
        items = PlageHoraire.objects.none()
    page_obj = _paginate_items(request, items)
    context = _crud_context("Plages horaires", "plage horaire", "enseignements:plagehoraire_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def plagehoraire_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active. S?lectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")
    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune ann?e scolaire active. S?lectionne d'abord une annee.")
        return redirect("classes:annee_list")

    form = PlageHoraireForm(request.POST or None, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.annee_scolaire = annee_active
        obj.save()
        messages.success(request, "Plage horaire enregistree.")
        return redirect("enseignements:plagehoraire_create")

    items = PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_active).order_by("heure_debut")
    return render(
        request,
        "enseignements/plagehoraire_form_list.html",
        {"form": form, "items": items},
    )


@login_required
def plagehoraire_update(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")
    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune ann?e scolaire active.")
        return redirect("classes:annee_list")

    item = get_object_or_404(PlageHoraire, pk=pk, ecole=ecole, annee_scolaire=annee_active)
    form = PlageHoraireForm(request.POST or None, instance=item, ecole=ecole)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ecole = ecole
        obj.annee_scolaire = annee_active
        obj.save()
        messages.success(request, "Plage horaire mise ? jour.")
        return redirect("enseignements:plagehoraire_list")

    return render(
        request,
        "enseignements/generic_form.html",
        _crud_context("Modifier une plage horaire", "plage horaire", "enseignements:plagehoraire_list", form=form),
    )


@login_required
def plagehoraire_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")
    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune ann?e scolaire active.")
        return redirect("classes:annee_list")
    obj = get_object_or_404(PlageHoraire, pk=pk, ecole=ecole, annee_scolaire=annee_active)
    if request.method == "POST":
        obj.delete()
        messages.success(request, "Plage horaire supprim?e.")
        return redirect("enseignements:plagehoraire_list")
    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        _crud_context("Supprimer plage horaire", "plage horaire", "enseignements:plagehoraire_list", object_name=obj),
    )


@login_required
def jour_list(request):
    items = Jour.objects.order_by("jour")
    page_obj = _paginate_items(request, items)
    context = _crud_context("Jours", "jour", "enseignements:jour_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def jour_create(request):
    return _handle_create_update(request, JourForm, "Ajouter un jour", "jour", "enseignements:jour_list")


@login_required
def jour_update(request, pk):
    return _handle_create_update(
        request,
        JourForm,
        "Modifier un jour",
        "jour",
        "enseignements:jour_list",
        instance=get_object_or_404(Jour, pk=pk),
    )


@login_required
def jour_delete(request, pk):
    return _handle_delete(request, Jour, pk, "jour", "enseignements:jour_list")


def _pointage_enseignants_queryset(ecole, annee_active):
    return (
        Enseignant.objects.filter(
            ecole=ecole,
            faire_cours__classe_de_cour__annee_scolaire=annee_active,
        )
        .select_related("matiere")
        .distinct()
        .order_by("nom_ens", "prenom_ens")
    )



def _pointage_base_queryset(ecole, annee_active):
    return Pointage.objects.filter(
        ecole=ecole,
        libelle_annee_scolaire=annee_active.libelle,
    ).select_related("enseignant", "enseignant__matiere", "ecole")



def _pointage_filtered_queryset(ecole, annee_active, date_debut, date_fin, enseignant=None):
    queryset = _pointage_base_queryset(ecole, annee_active).filter(
        date_debut__gte=date_debut,
        date_fin__lte=date_fin,
    )
    if enseignant is not None:
        queryset = queryset.filter(enseignant=enseignant)
    return queryset.order_by("enseignant__nom_ens", "enseignant__prenom_ens", "date_debut", "date_fin")



def _pointage_enseignant_matiere(enseignant):
    if enseignant.matiere_id and enseignant.matiere:
        return enseignant.matiere.libelle_matiere
    return enseignant.libelle_matiere or "-"



def _pointage_sum_heures(pointages):
    return sum((item.nbre_heure or Decimal("0") for item in pointages), Decimal("0"))



def _pointage_all_hours_rows(pointages):
    rows = []
    grouped = {}
    for item in pointages:
        key = item.enseignant_id
        if key not in grouped:
            grouped[key] = {
                "enseignant": item.enseignant,
                "matiere": _pointage_enseignant_matiere(item.enseignant),
                "total_heures": Decimal("0"),
            }
        grouped[key]["total_heures"] += item.nbre_heure or Decimal("0")

    for payload in grouped.values():
        rows.append(payload)

    rows.sort(key=lambda row: ((row["enseignant"].nom_ens or "").lower(), (row["enseignant"].prenom_ens or "").lower()))
    return rows



def _pointage_query_string(params):
    normalized = {}
    for key, value in params.items():
        if value in (None, ""):
            continue
        if hasattr(value, "isoformat"):
            normalized[key] = value.isoformat()
        else:
            normalized[key] = str(value)
    return urlencode(normalized)


@login_required
def pointage_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    pointages = _pointage_base_queryset(ecole, annee_active).order_by(
        "-date_debut", "enseignant__nom_ens", "enseignant__prenom_ens"
    )
    enseignants = list(_pointage_enseignants_queryset(ecole, annee_active))
    mois_filter = (request.GET.get("mois_pointage") or "").strip()
    enseignant_filter = (request.GET.get("enseignant") or "").strip()

    if mois_filter:
        pointages = pointages.filter(mois_pointage=mois_filter)
    if enseignant_filter:
        pointages = pointages.filter(enseignant_id=enseignant_filter)
    result_count = pointages.count()
    page_obj = _paginate_items(request, pointages)

    return render(
        request,
        "enseignements/pointage_list.html",
        {
            "title": "Liste des pointages",
            "annee_active": annee_active,
            "pointages": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "enseignants": enseignants,
            "mois_filter": mois_filter,
            "enseignant_filter": enseignant_filter,
            "result_count": result_count,
        },
    )


@login_required
def pointage_create(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    enseignants = list(_pointage_enseignants_queryset(ecole, annee_active))

    form = ManualPointageForm(request.POST or None)
    selected_ids = set()
    if request.method == "POST":
        selected_ids = set(request.POST.getlist("enseignant_ids"))
        for enseignant in enseignants:
            heures = (request.POST.get(f"nbre_heure_{enseignant.pk}") or "").strip()
            if heures:
                selected_ids.add(str(enseignant.pk))
    enseignants_rows = []
    for enseignant in enseignants:
        heures = (request.POST.get(f"nbre_heure_{enseignant.pk}") or "").strip() if request.method == "POST" else ""
        enseignants_rows.append(
            {
                "enseignant": enseignant,
                "checked": str(enseignant.pk) in selected_ids,
                "heures": heures,
            }
        )

    if request.method == "POST":
        if not form.is_valid():
            messages.error(request, "Renseigne le mois concerne ainsi que les dates de debut et de fin.")
        elif not selected_ids:
            messages.error(request, "Coche au moins un professeur a pointer.")
        else:
            payload = []
            has_error = False

            for enseignant in enseignants:
                enseignant_id = str(enseignant.pk)
                if enseignant_id not in selected_ids:
                    continue

                heures_raw = (request.POST.get(f"nbre_heure_{enseignant_id}") or "").strip()
                if not heures_raw:
                    messages.error(request, f"Saisis le nombre d'heures pour {enseignant}.")
                    has_error = True
                    continue

                try:
                    nbre_heure = Decimal(heures_raw.replace(",", "."))
                except InvalidOperation:
                    messages.error(request, f"Le nombre d'heures saisi pour {enseignant} est invalide.")
                    has_error = True
                    continue

                if nbre_heure <= 0:
                    messages.error(request, f"Le nombre d'heures saisi pour {enseignant} doit etre superieur a zero.")
                    has_error = True
                    continue

                payload.append((enseignant, nbre_heure))

            if not payload and not has_error:
                messages.error(request, "Coche au moins un professeur a pointer.")
            elif not has_error:
                mois_pointage = form.cleaned_data["mois_pointage"]
                date_debut = form.cleaned_data["date_debut"]
                date_fin = form.cleaned_data["date_fin"]
                with transaction.atomic():
                    for enseignant, nbre_heure in payload:
                        Pointage.objects.update_or_create(
                            ecole=ecole,
                            enseignant=enseignant,
                            mois_pointage=mois_pointage,
                            date_debut=date_debut,
                            date_fin=date_fin,
                            defaults={
                                "nbre_heure": nbre_heure,
                                "combo_mois": mois_pointage,
                                "libelle_annee_scolaire": annee_active.libelle,
                                "nom_prenom_ens": str(enseignant),
                            },
                        )
                messages.success(request, f"{len(payload)} pointage(s) enregistre(s) avec succes.")
                return redirect("enseignements:pointage_list")

    return render(
        request,
        "enseignements/pointage_form.html",
        {
            "title": "Nouveau pointage",
            "form": form,
            "annee_active": annee_active,
            "enseignants_rows": enseignants_rows,
            "mode_actif": "manuel",
            "has_enseignants": bool(enseignants_rows),
        },
    )


@login_required
def pointage_hours(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    active_tab = request.GET.get("tab") or "tous"
    if active_tab not in {"tous", "enseignant"}:
        active_tab = "tous"

    show_all = request.GET.get("show_all") == "1"
    show_teacher = request.GET.get("show_teacher") == "1"

    if show_all:
        active_tab = "tous"
    elif show_teacher:
        active_tab = "enseignant"

    all_form = PointageHoursRangeForm(request.GET if show_all else None, prefix="all")
    teacher_form = PointageHoursTeacherForm(
        request.GET if show_teacher else None,
        prefix="teacher",
        ecole=ecole,
        annee_active=annee_active,
    )

    all_rows = []
    all_total = Decimal("0")
    all_print_query = ""
    teacher_rows = []
    teacher_total = Decimal("0")
    selected_enseignant = None
    teacher_print_query = ""

    if show_all:
        if all_form.is_valid():
            date_debut = all_form.cleaned_data["date_debut"]
            date_fin = all_form.cleaned_data["date_fin"]
            pointages = list(_pointage_filtered_queryset(ecole, annee_active, date_debut, date_fin))
            all_rows = _pointage_all_hours_rows(pointages)
            all_total = sum((row["total_heures"] for row in all_rows), Decimal("0"))
            all_print_query = _pointage_query_string({
                "date_debut": date_debut,
                "date_fin": date_fin,
            })
        else:
            messages.error(request, "Renseigne correctement la periode pour calculer les heures de tous les enseignants.")

    if show_teacher:
        if teacher_form.is_valid():
            date_debut = teacher_form.cleaned_data["date_debut"]
            date_fin = teacher_form.cleaned_data["date_fin"]
            selected_enseignant = teacher_form.cleaned_data["enseignant"]
            teacher_rows = list(_pointage_filtered_queryset(ecole, annee_active, date_debut, date_fin, enseignant=selected_enseignant))
            teacher_total = _pointage_sum_heures(teacher_rows)
            teacher_print_query = _pointage_query_string({
                "date_debut": date_debut,
                "date_fin": date_fin,
                "enseignant": selected_enseignant.pk,
            })
        else:
            messages.error(request, "Renseigne la periode et l'enseignant pour afficher l'historique detaille.")

    return render(
        request,
        "enseignements/pointage_hours.html",
        {
            "title": "Calcul des heures",
            "annee_active": annee_active,
            "active_tab": active_tab,
            "all_form": all_form,
            "teacher_form": teacher_form,
            "all_rows": all_rows,
            "all_total": all_total,
            "all_print_query": all_print_query,
            "teacher_rows": teacher_rows,
            "teacher_total": teacher_total,
            "selected_enseignant": selected_enseignant,
            "teacher_print_query": teacher_print_query,
        },
    )


@login_required
def pointage_hours_print_all(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    form = PointageHoursRangeForm(request.GET or None)
    if not form.is_valid():
        messages.error(request, "Renseigne la periode a imprimer.")
        return redirect(f"{reverse('enseignements:pointage_hours')}?tab=tous")

    date_debut = form.cleaned_data["date_debut"]
    date_fin = form.cleaned_data["date_fin"]
    pointages = list(_pointage_filtered_queryset(ecole, annee_active, date_debut, date_fin))
    rows = _pointage_all_hours_rows(pointages)
    total_heures = sum((row["total_heures"] for row in rows), Decimal("0"))

    return render(
        request,
        "enseignements/pointage_hours_print_all.html",
        {
            "ecole": ecole,
            "annee_active": annee_active,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "rows": rows,
            "total_heures": total_heures,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def pointage_hours_print_teacher(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    form = PointageHoursTeacherForm(request.GET or None, ecole=ecole, annee_active=annee_active)
    if not form.is_valid():
        messages.error(request, "Renseigne la periode et l'enseignant a imprimer.")
        return redirect(f"{reverse('enseignements:pointage_hours')}?tab=enseignant")

    date_debut = form.cleaned_data["date_debut"]
    date_fin = form.cleaned_data["date_fin"]
    enseignant = form.cleaned_data["enseignant"]
    rows = list(_pointage_filtered_queryset(ecole, annee_active, date_debut, date_fin, enseignant=enseignant))
    total_heures = _pointage_sum_heures(rows)

    return render(
        request,
        "enseignements/pointage_hours_print_teacher.html",
        {
            "ecole": ecole,
            "annee_active": annee_active,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "enseignant": enseignant,
            "rows": rows,
            "total_heures": total_heures,
            "matiere_label": _pointage_enseignant_matiere(enseignant),
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def pointage_update(request, pk):
    return _handle_create_update(
        request,
        PointageForm,
        "Modifier un pointage",
        "pointage",
        "enseignements:pointage_list",
        instance=get_object_or_404(Pointage, pk=pk, ecole=getattr(request, "ecole", None)),
    )


@login_required
def pointage_delete(request, pk):
    return _handle_delete(request, Pointage, pk, "pointage", "enseignements:pointage_list")


def _salary_reference_rows(items, columns_builder, edit_name, delete_name):
    rows = []
    for item in items:
        rows.append(
            {
                "id": item.pk,
                "columns": columns_builder(item),
                "edit_url": reverse(edit_name, args=[item.pk]),
                "delete_url": reverse(delete_name, args=[item.pk]),
            }
        )
    return rows


def _taux_settings_url(tab="vacataires"):
    return f"{reverse('enseignements:taux_enseignant_settings')}?{urlencode({'tab': tab})}"


def _salary_redirect_url(mois_salaire="", enseignant_id="", route_name="enseignements:salaire_enseignant_list", tab=""):
    base_url = reverse(route_name)
    query = {}
    if mois_salaire:
        query["mois_salaire"] = mois_salaire
    if enseignant_id:
        query["enseignant"] = enseignant_id
    if tab:
        query["tab"] = tab
    return f"{base_url}?{urlencode(query)}" if query else base_url


def _salary_paid_redirect_url(mois_salaire="", enseignant_id="", tab=""):
    return _salary_redirect_url(
        mois_salaire=mois_salaire,
        enseignant_id=enseignant_id,
        route_name="enseignements:salaire_enseignant_paid_list",
        tab=tab,
    )


MONTH_LABELS_FR = {
    "01": "Janvier",
    "02": "Fevrier",
    "03": "Mars",
    "04": "Avril",
    "05": "Mai",
    "06": "Juin",
    "07": "Juillet",
    "08": "Aout",
    "09": "Septembre",
    "10": "Octobre",
    "11": "Novembre",
    "12": "Decembre",
}


def _month_label(value):
    raw = (value or "").strip()
    if len(raw) >= 7 and raw[4] == "-":
        return MONTH_LABELS_FR.get(raw[5:7], value)
    return value


def _salary_queryset(ecole, annee_active):
    return (
        SalaireEnseignant.objects.filter(ecole=ecole, annee_scolaire=annee_active)
        .select_related("enseignant", "taux_horaire", "taux_permanent")
        .order_by("-mois_salaire", "enseignant__nom_ens", "enseignant__prenom_ens")
    )


def _salary_filtered_queryset(ecole, annee_active, mois_filter="", enseignant_filter="", statuts=None):
    queryset = _salary_queryset(ecole, annee_active)
    if mois_filter:
        queryset = queryset.filter(mois_salaire=mois_filter)
    if enseignant_filter:
        queryset = queryset.filter(enseignant_id=enseignant_filter)
    if statuts:
        if isinstance(statuts, str):
            queryset = queryset.filter(statut=statuts)
        else:
            queryset = queryset.filter(statut__in=statuts)
    return queryset


def _salary_filter_enseignants_queryset(ecole, annee_active, statuts=None):
    queryset = Enseignant.objects.filter(
        salaires__ecole=ecole,
        salaires__annee_scolaire=annee_active,
    )
    if statuts:
        if isinstance(statuts, str):
            queryset = queryset.filter(salaires__statut=statuts)
        else:
            queryset = queryset.filter(salaires__statut__in=statuts)
    return queryset.distinct().order_by("nom_ens", "prenom_ens")


def _refresh_salary_rows(queryset, include_paid=False):
    rows = list(queryset)
    for salaire in rows:
        if salaire.statut == "PAYE" and not include_paid:
            continue
        salaire.recalculer(save=True)
    return rows


def _salary_teacher_bucket(salaire):
    type_prof = (salaire.type_prof or salaire.enseignant.type_prof_en_texte or "").strip().lower()
    if "vacataire" in type_prof:
        return "vacataire"
    return "permanent"


def _teacher_bucket_from_type(type_prof):
    return "vacataire" if "vacataire" in (type_prof or "").strip().lower() else "permanent"


def _admin_salary_queryset(ecole, annee_active, mois_filter="", statuts=None):
    queryset = (
        SalairePersonnelAdministratif.objects.filter(ecole=ecole, annee_scolaire=annee_active)
        .select_related("personnel", "personnel__fonction_admin")
        .order_by("-mois_salaire", "personnel__nom_personnel", "personnel__prenoms_personnel")
    )
    if mois_filter:
        queryset = queryset.filter(mois_salaire=mois_filter)
    if statuts:
        if isinstance(statuts, str):
            queryset = queryset.filter(statut=statuts)
        else:
            queryset = queryset.filter(statut__in=statuts)
    return queryset


def _refresh_admin_salary_rows(queryset, include_paid=False):
    rows = list(queryset)
    for salaire in rows:
        if salaire.statut == "PAYE" and not include_paid:
            continue
        salaire.recalculer(save=True)
    return rows


def _selected_ids(request, field_name="selected_ids"):
    values = []
    for raw_value in request.POST.getlist(field_name):
        if str(raw_value).isdigit():
            values.append(int(raw_value))
    return values


def _generate_teacher_salaries(ecole, annee_active, mois_salaire, bucket=""):
    enseignants = [
        enseignant
        for enseignant in _pointage_enseignants_queryset(ecole, annee_active)
        if not bucket or _teacher_bucket_from_type(enseignant.type_prof_en_texte) == bucket
    ]
    if not enseignants:
        return 0, 0, False

    recalcules = 0
    ignores = 0
    with transaction.atomic():
        for enseignant in enseignants:
            salaire, _ = SalaireEnseignant.objects.get_or_create(
                ecole=ecole,
                annee_scolaire=annee_active,
                enseignant=enseignant,
                mois_salaire=mois_salaire,
                defaults={
                    "type_prof": enseignant.type_prof_en_texte or "",
                    "matricule_ens": enseignant.matricule_ens,
                    "nom_prenom_ens": str(enseignant),
                },
            )
            if salaire.statut == "PAYE":
                ignores += 1
                continue
            salaire.statut = "BROUILLON"
            salaire.recalculer(save=True)
            recalcules += 1
    return recalcules, ignores, True


def _generate_admin_salaries(ecole, annee_active, mois_salaire):
    personnels = list(
        PersonnelAdministratif.objects.filter(ecole=ecole, actif=True)
        .select_related("fonction_admin")
        .order_by("nom_personnel", "prenoms_personnel")
    )
    if not personnels:
        return 0, 0, False

    recalcules = 0
    ignores = 0
    with transaction.atomic():
        for personnel in personnels:
            salaire, _ = SalairePersonnelAdministratif.objects.get_or_create(
                ecole=ecole,
                annee_scolaire=annee_active,
                personnel=personnel,
                mois_salaire=mois_salaire,
                defaults={
                    "nom_complet": personnel.nom_et_prenoms_personnel,
                    "fonction": personnel.fonction_admin.libelle_fonction if personnel.fonction_admin_id else "-",
                },
            )
            if salaire.statut == "PAYE":
                ignores += 1
                continue
            salaire.statut = "BROUILLON"
            salaire.recalculer(save=True)
            recalcules += 1
    return recalcules, ignores, True


def _validate_selected_teacher_salaries(ecole, annee_active, selected_ids, bucket):
    rows = [
        row
        for row in SalaireEnseignant.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_active,
            pk__in=selected_ids,
        ).select_related("enseignant")
        if _salary_teacher_bucket(row) == bucket
    ]
    updated = 0
    ignored_paid = 0
    for row in rows:
        if row.statut == "PAYE":
            ignored_paid += 1
            continue
        if row.statut != "VALIDE":
            row.statut = "VALIDE"
            row.save(update_fields=["statut"])
            updated += 1
    return updated, ignored_paid, len(rows)


def _validate_selected_admin_salaries(ecole, annee_active, selected_ids):
    rows = list(
        SalairePersonnelAdministratif.objects.filter(
            ecole=ecole,
            annee_scolaire=annee_active,
            pk__in=selected_ids,
        )
    )
    updated = 0
    ignored_paid = 0
    for row in rows:
        if row.statut == "PAYE":
            ignored_paid += 1
            continue
        if row.statut != "VALIDE":
            row.statut = "VALIDE"
            row.save(update_fields=["statut"])
            updated += 1
    return updated, ignored_paid, len(rows)


@login_required
def salaire_enseignant_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    active_tab = (request.GET.get("tab") or request.POST.get("tab") or "permanent").strip().lower()
    if active_tab not in {"permanent", "vacataire", "admin"}:
        active_tab = "permanent"

    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire_filter") or "").strip()
    initial_month = mois_filter or date.today().strftime("%Y-%m")
    generation_form = SalaryGenerationForm(request.POST or None, initial={"mois_salaire": initial_month})

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        if action == "calculate":
            if generation_form.is_valid():
                mois_salaire = generation_form.cleaned_data["mois_salaire"]
                if active_tab == "admin":
                    recalcules, ignores, found = _generate_admin_salaries(ecole, annee_active, mois_salaire)
                    if not found:
                        messages.error(request, "Aucun personnel administratif actif n'a ete trouve pour calculer les salaires.")
                    else:
                        if recalcules:
                            messages.success(
                                request,
                                f"{recalcules} salaire(s) du personnel administratif genere(s) ou recalcule(s) pour {_month_label(mois_salaire)}.",
                            )
                        if ignores:
                            messages.info(request, f"{ignores} salaire(s) deja marques comme payes ont ete ignores.")
                        return redirect(_salary_redirect_url(mois_salaire, tab=active_tab))
                else:
                    recalcules, ignores, found = _generate_teacher_salaries(
                        ecole,
                        annee_active,
                        mois_salaire,
                        bucket=active_tab,
                    )
                    if not found:
                        if active_tab == "vacataire":
                            messages.error(request, "Aucun professeur vacataire actif n'a ete trouve pour calculer les salaires.")
                        else:
                            messages.error(request, "Aucun professeur permanent actif n'a ete trouve pour calculer les salaires.")
                    else:
                        if recalcules:
                            if active_tab == "vacataire":
                                messages.success(
                                    request,
                                    f"{recalcules} salaire(s) de prof vacataire genere(s) ou recalcule(s) pour {_month_label(mois_salaire)}.",
                                )
                            else:
                                messages.success(
                                    request,
                                    f"{recalcules} salaire(s) de prof permanent genere(s) ou recalcule(s) pour {_month_label(mois_salaire)}.",
                                )
                        if ignores:
                            messages.info(request, f"{ignores} salaire(s) deja marques comme payes ont ete ignores.")
                        return redirect(_salary_redirect_url(mois_salaire, tab=active_tab))
            else:
                messages.error(request, "Selectionne le mois de calcul des salaires.")
        elif action == "validate_selected":
            selected_ids = _selected_ids(request)
            if not selected_ids:
                messages.info(request, "Aucun salaire selectionne pour validation.")
                return redirect(_salary_redirect_url(mois_filter, tab=active_tab))

            if active_tab == "admin":
                updated, ignored_paid, found = _validate_selected_admin_salaries(ecole, annee_active, selected_ids)
            else:
                updated, ignored_paid, found = _validate_selected_teacher_salaries(
                    ecole,
                    annee_active,
                    selected_ids,
                    bucket=active_tab,
                )

            if not found:
                messages.info(request, "Aucun salaire exploitable n'a ete trouve dans la selection.")
            else:
                if updated:
                    messages.success(request, f"{updated} salaire(s) ont ete valides.")
                if ignored_paid:
                    messages.info(request, f"{ignored_paid} salaire(s) deja payes ont ete ignores.")
            return redirect(_salary_redirect_url(mois_filter, tab=active_tab))
        elif action == "save_validated":
            if active_tab == "admin":
                salaires_a_enregistrer = _admin_salary_queryset(ecole, annee_active, mois_filter, statuts="VALIDE")
            else:
                salaires_a_enregistrer = [
                    row.pk
                    for row in _refresh_salary_rows(
                        _salary_filtered_queryset(ecole, annee_active, mois_filter, statuts="VALIDE")
                    )
                    if _salary_teacher_bucket(row) == active_tab
                ]
                salaires_a_enregistrer = SalaireEnseignant.objects.filter(pk__in=salaires_a_enregistrer)
            total = salaires_a_enregistrer.count()
            if total:
                salaires_a_enregistrer.update(statut="PAYE", date_paiement=date.today())
                messages.success(request, f"{total} salaire(s) valide(s) ont ete enregistres comme payes.")
            else:
                messages.info(request, "Aucun salaire valide a enregistrer. Un salaire deja paye ne peut pas etre paye une seconde fois.")
            return redirect(_salary_redirect_url(mois_filter, tab=active_tab))

    teacher_rows = _refresh_salary_rows(
        _salary_filtered_queryset(
            ecole,
            annee_active,
            mois_filter,
            statuts=["BROUILLON", "VALIDE"],
        )
    )
    permanent_rows = [item for item in teacher_rows if _salary_teacher_bucket(item) == "permanent"]
    vacataire_rows = [item for item in teacher_rows if _salary_teacher_bucket(item) == "vacataire"]
    admin_rows = _refresh_admin_salary_rows(
        _admin_salary_queryset(ecole, annee_active, mois_filter, statuts=["BROUILLON", "VALIDE"])
    )

    return render(
        request,
        "enseignements/salary_dashboard_to_pay.html",
        {
            "title": "Salaires a payer",
            "annee_active": annee_active,
            "active_tab": active_tab,
            "generation_form": generation_form,
            "mois_filter": mois_filter,
            "permanent_rows": permanent_rows,
            "vacataire_rows": vacataire_rows,
            "admin_rows": admin_rows,
            "permanent_count": len(permanent_rows),
            "vacataire_count": len(vacataire_rows),
            "admin_count": len(admin_rows),
            "permanent_validated_count": sum(1 for item in permanent_rows if item.statut == "VALIDE"),
            "vacataire_validated_count": sum(1 for item in vacataire_rows if item.statut == "VALIDE"),
            "admin_validated_count": sum(1 for item in admin_rows if item.statut == "VALIDE"),
            "permanent_total_net": sum((item.montant_net or Decimal("0") for item in permanent_rows), Decimal("0")),
            "vacataire_total_net": sum((item.montant_net or Decimal("0") for item in vacataire_rows), Decimal("0")),
            "admin_total_net": sum((item.montant_net or Decimal("0") for item in admin_rows), Decimal("0")),
            "paid_list_url": _salary_paid_redirect_url(mois_filter, tab=active_tab),
        },
    )


@login_required
def salaire_enseignant_paid_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    active_tab = (request.GET.get("tab") or "permanent").strip().lower()
    if active_tab not in {"permanent", "vacataire", "admin"}:
        active_tab = "permanent"

    mois_filter = (request.GET.get("mois_salaire") or "").strip()
    teacher_rows = list(
        _salary_filtered_queryset(
            ecole,
            annee_active,
            mois_filter=mois_filter,
            statuts="PAYE",
        )
    )
    permanent_rows = [item for item in teacher_rows if _salary_teacher_bucket(item) == "permanent"]
    vacataire_rows = [item for item in teacher_rows if _salary_teacher_bucket(item) == "vacataire"]
    admin_rows = list(_admin_salary_queryset(ecole, annee_active, mois_filter=mois_filter, statuts="PAYE"))

    return render(
        request,
        "enseignements/salary_dashboard_paid.html",
        {
            "title": "Salaires payes",
            "annee_active": annee_active,
            "active_tab": active_tab,
            "mois_filter": mois_filter,
            "permanent_rows": permanent_rows,
            "vacataire_rows": vacataire_rows,
            "admin_rows": admin_rows,
            "permanent_count": len(permanent_rows),
            "vacataire_count": len(vacataire_rows),
            "admin_count": len(admin_rows),
            "permanent_total_net": sum((item.montant_net or Decimal("0") for item in permanent_rows), Decimal("0")),
            "vacataire_total_net": sum((item.montant_net or Decimal("0") for item in vacataire_rows), Decimal("0")),
            "admin_total_net": sum((item.montant_net or Decimal("0") for item in admin_rows), Decimal("0")),
            "to_pay_url": _salary_redirect_url(mois_filter, tab=active_tab),
        },
    )


@login_required
def salaire_enseignant_toggle_validation(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(SalaireEnseignant, pk=pk, ecole=ecole)
    mois_filter = (request.POST.get("mois_salaire") or "").strip()
    tab = (request.POST.get("tab") or "").strip()
    redirect_url = _salary_redirect_url(mois_filter, tab=tab)

    if request.method != "POST":
        return redirect(redirect_url)

    if salaire.statut == "PAYE":
        messages.info(request, "Ce salaire est deja enregistre comme paye.")
        return redirect(redirect_url)

    salaire.statut = "VALIDE" if request.POST.get("validated") == "on" else "BROUILLON"
    salaire.save(update_fields=["statut"])
    return redirect(redirect_url)


@login_required
def salaire_enseignant_update(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    salaire = get_object_or_404(SalaireEnseignant, pk=pk, ecole=ecole, annee_scolaire=annee_active)
    source = (request.GET.get("source") or request.POST.get("source") or "").strip()
    tab = (request.GET.get("tab") or request.POST.get("tab") or "").strip()
    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire") or salaire.mois_salaire).strip()
    enseignant_filter = (request.GET.get("enseignant") or request.POST.get("enseignant") or "").strip()
    return_url = (
        _salary_paid_redirect_url(mois_filter, enseignant_filter, tab=tab)
        if source == "paid" or salaire.statut == "PAYE"
        else _salary_redirect_url(mois_filter, tab=tab)
    )
    was_paid = salaire.statut == "PAYE"
    paid_date = salaire.date_paiement
    form = SalaireEnseignantForm(request.POST or None, instance=salaire, ecole=ecole, annee_active=annee_active)
    if request.method == "POST" and form.is_valid():
        salaire = form.save(commit=False)
        if was_paid:
            salaire.statut = "PAYE"
            salaire.date_paiement = paid_date or salaire.date_paiement or date.today()
        elif salaire.statut != "PAYE":
            salaire.statut = "BROUILLON"
        salaire.recalculer()
        salaire.save()
        messages.success(request, "Salaire enseignant mis a jour.")
        if source == "paid" or was_paid or salaire.statut == "PAYE":
            return redirect(_salary_paid_redirect_url(salaire.mois_salaire, enseignant_filter, tab=tab))
        return redirect(_salary_redirect_url(salaire.mois_salaire, tab=tab))

    return render(
        request,
        "enseignements/salaire_enseignant_form.html",
        {
            "title": "Modifier un salaire enseignant",
            "form": form,
            "salaire": salaire,
            "annee_active": annee_active,
            "return_url": return_url,
            "source": source,
            "tab": tab,
            "mois_filter": mois_filter,
            "enseignant_filter": enseignant_filter,
        },
    )


@login_required
def salaire_enseignant_print_all(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    mois_filter = (request.GET.get("mois_salaire") or "").strip()
    enseignant_filter = (request.GET.get("enseignant") or "").strip()
    salaires = list(
        _salary_filtered_queryset(
            ecole,
            annee_active,
            mois_filter=mois_filter,
            enseignant_filter=enseignant_filter,
            statuts="PAYE",
        )
    )
    if not salaires:
        messages.error(request, "Aucun salaire paye a imprimer pour cette selection.")
        return redirect(_salary_paid_redirect_url(mois_filter, enseignant_filter))

    total_brut = sum((item.montant_brut or Decimal("0") for item in salaires), Decimal("0"))
    total_net = sum((item.montant_net or Decimal("0") for item in salaires), Decimal("0"))
    return render(
        request,
        "enseignements/salaire_enseignant_print_all.html",
        {
            "ecole": ecole,
            "annee_active": annee_active,
            "salaires": salaires,
            "mois_filter": mois_filter,
            "enseignant_filter": enseignant_filter,
            "total_brut": total_brut,
            "total_net": total_net,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def salaire_enseignant_print_bulletins(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    mois_filter = (request.GET.get("mois_salaire") or "").strip()
    enseignant_filter = (request.GET.get("enseignant") or "").strip()
    salaires = list(
        _salary_filtered_queryset(
            ecole,
            annee_active,
            mois_filter=mois_filter,
            enseignant_filter=enseignant_filter,
            statuts="PAYE",
        )
    )
    if not salaires:
        messages.error(request, "Aucun salaire paye a imprimer pour cette selection.")
        return redirect(_salary_paid_redirect_url(mois_filter, enseignant_filter))

    return render(
        request,
        "enseignements/salaire_enseignant_print_bulletins.html",
        {
            "ecole": ecole,
            "annee_active": annee_active,
            "salaires": salaires,
            "mois_filter": mois_filter,
            "enseignant_filter": enseignant_filter,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def salaire_enseignant_print(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(
        SalaireEnseignant.objects.select_related("enseignant", "ecole", "annee_scolaire", "taux_horaire", "taux_permanent"),
        pk=pk,
        ecole=ecole,
    )
    if salaire.statut != "PAYE":
        messages.error(request, "Seuls les salaires payes peuvent etre imprimes.")
        return redirect(_salary_redirect_url(salaire.mois_salaire))

    return render(
        request,
        "enseignements/salaire_enseignant_print.html",
        {
            "ecole": ecole,
            "salaire": salaire,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def salaire_enseignant_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(SalaireEnseignant, pk=pk, ecole=ecole)
    source = (request.GET.get("source") or request.POST.get("source") or "").strip()
    tab = (request.GET.get("tab") or request.POST.get("tab") or "").strip()
    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire") or salaire.mois_salaire).strip()
    enseignant_filter = (request.GET.get("enseignant") or request.POST.get("enseignant") or "").strip()
    return_url = (
        _salary_paid_redirect_url(mois_filter, enseignant_filter, tab=tab)
        if source == "paid" or salaire.statut == "PAYE"
        else _salary_redirect_url(mois_filter, tab=tab)
    )

    if request.method == "POST":
        salaire.delete()
        messages.success(request, "salaire enseignant supprime.")
        return redirect(return_url)

    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        {
            "title": "Supprimer salaire enseignant",
            "object_name": salaire,
            "cancel_url": return_url,
            "source": source,
            "tab": tab,
            "mois_filter": mois_filter,
            "enseignant_filter": enseignant_filter,
        },
    )


@login_required
def taux_enseignant_settings(request):
    ecole = getattr(request, "ecole", None)
    annee_active = annee_active_pour_ecole(ecole) if ecole else None
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    active_tab = request.POST.get("tab") or request.GET.get("tab") or "vacataires"
    if active_tab not in {"vacataires", "permanents"}:
        active_tab = "vacataires"

    edit_vacataire_id = request.GET.get("edit_vacataire")
    edit_permanent_id = request.GET.get("edit_permanent")
    vacataire_instance = (
        TauxHoraire.objects.filter(pk=edit_vacataire_id, ecole=ecole).first()
        if edit_vacataire_id and str(edit_vacataire_id).isdigit()
        else None
    )
    permanent_instance = (
        TauxPermanent.objects.filter(pk=edit_permanent_id, ecole=ecole).first()
        if edit_permanent_id and str(edit_permanent_id).isdigit()
        else None
    )

    vacataire_form = TauxHoraireForm(instance=vacataire_instance, ecole=ecole, prefix="vacataire")
    permanent_form = TauxPermanentForm(instance=permanent_instance, ecole=ecole, prefix="permanent")

    if annee_active and vacataire_instance is None:
        vacataire_form.fields["annee_scolaire"].initial = annee_active.pk
    if annee_active and permanent_instance is None:
        permanent_form.fields["annee_scolaire"].initial = annee_active.pk

    if request.method == "POST":
        submitted_type = request.POST.get("taux_type")
        object_id = request.POST.get("object_id")

        if submitted_type == "vacataire":
            instance = (
                TauxHoraire.objects.filter(pk=object_id, ecole=ecole).first()
                if object_id and str(object_id).isdigit()
                else None
            )
            vacataire_form = TauxHoraireForm(request.POST, instance=instance, ecole=ecole, prefix="vacataire")
            active_tab = "vacataires"
            if vacataire_form.is_valid():
                obj = vacataire_form.save(commit=False)
                obj.ecole = ecole
                obj.save()
                messages.success(request, "Taux horaire vacataire enregistre.")
                return redirect(_taux_settings_url("vacataires"))
        elif submitted_type == "permanent":
            instance = (
                TauxPermanent.objects.filter(pk=object_id, ecole=ecole).first()
                if object_id and str(object_id).isdigit()
                else None
            )
            permanent_form = TauxPermanentForm(request.POST, instance=instance, ecole=ecole, prefix="permanent")
            active_tab = "permanents"
            if permanent_form.is_valid():
                obj = permanent_form.save(commit=False)
                obj.ecole = ecole
                obj.save()
                messages.success(request, "Taux professeur permanent enregistre.")
                return redirect(_taux_settings_url("permanents"))

    vacataires = (
        TauxHoraire.objects.filter(ecole=ecole)
        .select_related("annee_scolaire")
        .order_by("-annee_scolaire__libelle", "libelle")
    )
    permanents = (
        TauxPermanent.objects.filter(ecole=ecole)
        .select_related("annee_scolaire")
        .order_by("-annee_scolaire__libelle", "libelle")
    )

    return render(
        request,
        "enseignements/taux_enseignants_settings.html",
        {
            "title": "Taux horaires des professeurs",
            "annee_active": annee_active,
            "active_tab": active_tab,
            "vacataire_form": vacataire_form,
            "permanent_form": permanent_form,
            "vacataire_instance": vacataire_instance,
            "permanent_instance": permanent_instance,
            "vacataires": vacataires,
            "permanents": permanents,
        },
    )


@login_required
def taux_horaire_list(request):
    return redirect(_taux_settings_url("vacataires"))


@login_required
def taux_horaire_create(request):
    return _handle_create_update(
        request,
        TauxHoraireForm,
        "Ajouter un taux horaire",
        "taux horaire",
        "enseignements:taux_horaire_list",
    )


@login_required
def taux_horaire_update(request, pk):
    return _handle_create_update(
        request,
        TauxHoraireForm,
        "Modifier un taux horaire",
        "taux horaire",
        "enseignements:taux_horaire_list",
        instance=get_object_or_404(TauxHoraire, pk=pk, ecole=getattr(request, "ecole", None)),
    )


@login_required
def taux_horaire_delete(request, pk):
    return _handle_delete(request, TauxHoraire, pk, "taux horaire", "enseignements:taux_horaire_list")


@login_required
def taux_permanent_list(request):
    return redirect(_taux_settings_url("permanents"))


@login_required
def taux_permanent_create(request):
    return _handle_create_update(
        request,
        TauxPermanentForm,
        "Ajouter un taux permanent",
        "taux permanent",
        "enseignements:taux_permanent_list",
    )


@login_required
def taux_permanent_update(request, pk):
    return _handle_create_update(
        request,
        TauxPermanentForm,
        "Modifier un taux permanent",
        "taux permanent",
        "enseignements:taux_permanent_list",
        instance=get_object_or_404(TauxPermanent, pk=pk, ecole=getattr(request, "ecole", None)),
    )


@login_required
def taux_permanent_delete(request, pk):
    return _handle_delete(request, TauxPermanent, pk, "taux permanent", "enseignements:taux_permanent_list")


@login_required
def avance_salaire_list(request):
    ecole = getattr(request, "ecole", None)
    annee_active = annee_active_pour_ecole(ecole) if ecole else None
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    items = (
        AvanceSalaire.objects.filter(ecole=ecole)
        .select_related("enseignant", "annee_scolaire")
        .order_by("-date_avance", "enseignant__nom_ens", "enseignant__prenom_ens")
    )

    if request.method == "POST":
        action = (request.POST.get("action") or "save").strip()
        if action == "delete":
            item = get_object_or_404(AvanceSalaire, pk=request.POST.get("avance_id"), ecole=ecole)
            item.delete()
            messages.success(request, "Avance sur salaire supprimee.")
            return redirect("enseignements:avance_salaire_list")

        editing_id = (request.POST.get("editing_id") or "").strip()
        instance = get_object_or_404(AvanceSalaire, pk=editing_id, ecole=ecole) if editing_id else None
        form = AvanceSalaireForm(request.POST, instance=instance, ecole=ecole, annee_active=annee_active)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            messages.success(request, "Avance sur salaire mise a jour." if instance else "Avance sur salaire enregistree.")
            return redirect("enseignements:avance_salaire_list")
        editing = instance
    else:
        editing_id = (request.GET.get("edit") or "").strip()
        editing = get_object_or_404(AvanceSalaire, pk=editing_id, ecole=ecole) if editing_id else None
        form = AvanceSalaireForm(instance=editing, ecole=ecole, annee_active=annee_active)
    page_obj = _paginate_items(request, items)

    return render(
        request,
        "enseignements/avance_salaire_form_list.html",
        {
            "title": "Avances sur salaire",
            "annee_active": annee_active,
            "form": form,
            "editing": editing,
            "items": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
        },
    )


@login_required
def avance_salaire_create(request):
    return redirect("enseignements:avance_salaire_list")


@login_required
def avance_salaire_update(request, pk):
    return redirect(f"{reverse('enseignements:avance_salaire_list')}?edit={pk}")


@login_required
def avance_salaire_delete(request, pk):
    return _handle_delete(request, AvanceSalaire, pk, "avance sur salaire", "enseignements:avance_salaire_list")


@login_required
def cotisation_exceptionnelle_list(request):
    ecole = getattr(request, "ecole", None)
    annee_active = annee_active_pour_ecole(ecole) if ecole else None
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    items = (
        CotisationExceptionnelle.objects.filter(ecole=ecole)
        .select_related("annee_scolaire")
        .order_by("-date_decision", "libelle")
    )
    rows = _salary_reference_rows(
        items,
        lambda item: [
            item.libelle,
            item.mois_execution,
            item.montant_cotisation,
            item.date_decision.strftime("%d/%m/%Y") if item.date_decision else "-",
            "Oui" if item.actif else "Non",
        ],
        "enseignements:cotisation_exceptionnelle_update",
        "enseignements:cotisation_exceptionnelle_delete",
    )
    page_obj = _paginate_items(request, rows)
    return render(
        request,
        "enseignements/salary_reference_list.html",
        {
            "title": "Cotisations exceptionnelles",
            "annee_active": annee_active,
            "headers": ["Libelle", "Mois execution", "Montant", "Date decision", "Actif"],
            "rows": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "add_url": reverse("enseignements:cotisation_exceptionnelle_create"),
            "back_url": reverse("enseignements:salaire_enseignant_list"),
            "back_label": "Retour aux salaires",
        },
    )


@login_required
def cotisation_exceptionnelle_create(request):
    return _handle_create_update(
        request,
        CotisationExceptionnelleForm,
        "Ajouter une cotisation exceptionnelle",
        "cotisation exceptionnelle",
        "enseignements:cotisation_exceptionnelle_list",
    )


@login_required
def cotisation_exceptionnelle_update(request, pk):
    return _handle_create_update(
        request,
        CotisationExceptionnelleForm,
        "Modifier une cotisation exceptionnelle",
        "cotisation exceptionnelle",
        "enseignements:cotisation_exceptionnelle_list",
        instance=get_object_or_404(CotisationExceptionnelle, pk=pk, ecole=getattr(request, "ecole", None)),
    )


@login_required
def cotisation_exceptionnelle_delete(request, pk):
    return _handle_delete(request, CotisationExceptionnelle, pk, "cotisation exceptionnelle", "enseignements:cotisation_exceptionnelle_list")


@login_required
def personnel_admin_salary_list(request):
    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire_filter") or "").strip()
    return redirect(_salary_redirect_url(mois_filter, tab="admin"))


@login_required
def personnel_admin_salary_toggle_validation(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(SalairePersonnelAdministratif, pk=pk, ecole=ecole)
    mois_filter = (request.POST.get("mois_salaire") or "").strip()
    tab = (request.POST.get("tab") or "admin").strip()
    redirect_url = _salary_redirect_url(mois_filter, tab=tab)

    if request.method != "POST":
        return redirect(redirect_url)

    if salaire.statut == "PAYE":
        messages.info(request, "Ce salaire est deja enregistre comme paye.")
        return redirect(redirect_url)

    salaire.statut = "VALIDE" if request.POST.get("validated") == "on" else "BROUILLON"
    salaire.save(update_fields=["statut"])
    return redirect(redirect_url)


@login_required
def personnel_admin_salary_update(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annee scolaire active. Selectionne d'abord une annee.")
        return redirect("classes:annee_list")

    salaire = get_object_or_404(
        SalairePersonnelAdministratif,
        pk=pk,
        ecole=ecole,
        annee_scolaire=annee_active,
    )
    source = (request.GET.get("source") or request.POST.get("source") or "").strip()
    tab = (request.GET.get("tab") or request.POST.get("tab") or "admin").strip() or "admin"
    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire") or salaire.mois_salaire).strip()
    return_url = (
        _salary_paid_redirect_url(mois_filter, tab=tab)
        if source == "paid" or salaire.statut == "PAYE"
        else _salary_redirect_url(mois_filter, tab=tab)
    )
    was_paid = salaire.statut == "PAYE"
    paid_date = salaire.date_paiement
    form = SalairePersonnelAdministratifForm(request.POST or None, instance=salaire)

    if request.method == "POST" and form.is_valid():
        salaire = form.save(commit=False)
        salaire.recalculer()
        if was_paid:
            salaire.statut = "PAYE"
            salaire.date_paiement = paid_date or salaire.date_paiement or date.today()
        salaire.save()
        messages.success(request, "Salaire du personnel administratif mis a jour.")
        if was_paid or salaire.statut == "PAYE":
            return redirect(_salary_paid_redirect_url(salaire.mois_salaire, tab=tab))
        return redirect(_salary_redirect_url(salaire.mois_salaire, tab=tab))

    return render(
        request,
        "enseignements/salaire_personnel_admin_form.html",
        {
            "title": "Modifier un salaire du personnel administratif",
            "form": form,
            "salaire": salaire,
            "annee_active": annee_active,
            "return_url": return_url,
            "source": source,
            "tab": tab,
            "mois_filter": mois_filter,
        },
    )


@login_required
def personnel_admin_salary_delete(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(SalairePersonnelAdministratif, pk=pk, ecole=ecole)
    source = (request.GET.get("source") or request.POST.get("source") or "").strip()
    tab = (request.GET.get("tab") or request.POST.get("tab") or "admin").strip() or "admin"
    mois_filter = (request.GET.get("mois_salaire") or request.POST.get("mois_salaire") or salaire.mois_salaire).strip()
    return_url = (
        _salary_paid_redirect_url(mois_filter, tab=tab)
        if source == "paid" or salaire.statut == "PAYE"
        else _salary_redirect_url(mois_filter, tab=tab)
    )

    if request.method == "POST":
        salaire.delete()
        messages.success(request, "Salaire du personnel administratif supprime.")
        return redirect(return_url)

    return render(
        request,
        "enseignements/generic_confirm_delete.html",
        {
            "title": "Supprimer salaire du personnel administratif",
            "object_name": salaire,
            "cancel_url": return_url,
            "source": source,
            "tab": tab,
            "mois_filter": mois_filter,
        },
    )


@login_required
def personnel_admin_salary_print(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionne une ecole d'abord.")
        return redirect("ecoles:selectionner_ecole")

    salaire = get_object_or_404(
        SalairePersonnelAdministratif.objects.select_related(
            "personnel",
            "ecole",
            "annee_scolaire",
            "personnel__fonction_admin",
        ),
        pk=pk,
        ecole=ecole,
    )
    if salaire.statut != "PAYE":
        messages.error(request, "Seuls les salaires payes peuvent etre imprimes.")
        return redirect(_salary_redirect_url(salaire.mois_salaire, tab="admin"))

    return render(
        request,
        "enseignements/salaire_personnel_admin_print.html",
        {
            "ecole": ecole,
            "salaire": salaire,
            "printed_at": datetime.now(),
            "printed_by": request.user.get_full_name() or request.user.username,
        },
    )


@login_required
def fairecourens_list(request):
    items = FaireCourEns.objects.select_related("enseignant", "groupe", "classe_de_cour").order_by("annee_scolaire")
    page_obj = _paginate_items(request, items)
    context = _crud_context("Faire cours ens", "faire cours ens", "enseignements:fairecourens_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def fairecourens_create(request):
    return _handle_create_update(
        request,
        FaireCourEnsForm,
        "Ajouter une ligne faire cours ens",
        "faire cours ens",
        "enseignements:fairecourens_list",
    )


@login_required
def fairecourens_update(request, pk):
    return _handle_create_update(
        request,
        FaireCourEnsForm,
        "Modifier une ligne faire cours ens",
        "faire cours ens",
        "enseignements:fairecourens_list",
        instance=get_object_or_404(FaireCourEns, pk=pk),
    )


@login_required
def fairecourens_delete(request, pk):
    return _handle_delete(request, FaireCourEns, pk, "faire cours ens", "enseignements:fairecourens_list")


@login_required
def classedecoursoumatiere_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    base_qs = (
        CoefficientSoumatiereNiveau.objects.filter(actif=True)
        .select_related("soumatiere__matiere", "niveau")
        .order_by("soumatiere__libelle_soumatiere", "niveau__libelle")
    )

    edit_soumatiere_id = request.GET.get("soumatiere")
    edit_niveau_id = request.GET.get("niveau")
    editing = edit_soumatiere_id and edit_niveau_id

    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "delete":
            soumatiere_id = request.POST.get("soumatiere_id")
            niveau_id = request.POST.get("niveau_id")
            deleted, _ = CoefficientSoumatiereNiveau.objects.filter(
                soumatiere_id=soumatiere_id,
                niveau_id=niveau_id,
            ).delete()
            messages.success(request, f"{deleted} ligne(s) supprim?e(s).")
            return redirect("enseignements:classedecoursoumatiere_list")

        form = SoumatiereNiveauCoefForm(request.POST, ecole=ecole)
        if form.is_valid():
            soumatiere = form.cleaned_data["soumatiere"]
            niveau = form.cleaned_data["niveau"]
            coef_matiere = form.cleaned_data["coef_matiere"]
            CoefficientSoumatiereNiveau.objects.update_or_create(
                soumatiere=soumatiere,
                niveau=niveau,
                defaults={
                    "coefficient": coef_matiere,
                    "actif": True,
                },
            )
            request.session["last_cdcsm_soumatiere_id"] = soumatiere.id
            request.session["last_cdcsm_niveau_id"] = niveau.id
            request.session["last_cdcsm_coef_matiere"] = str(coef_matiere)
            messages.success(request, "Coefficient global enregistr?.")
            return redirect("enseignements:classedecoursoumatiere_list")
    else:
        initial = {}
        if editing:
            ligne = base_qs.filter(soumatiere_id=edit_soumatiere_id, niveau_id=edit_niveau_id).first()
            if ligne:
                initial = {
                    "soumatiere": ligne.soumatiere_id,
                    "niveau": ligne.niveau_id,
                    "coef_matiere": ligne.coefficient,
                    "libelle_soumatiere": f"{ligne.soumatiere.libelle_soumatiere} - {ligne.niveau.libelle if ligne.niveau else ''}".strip(" -"),
                }
        else:
            if request.session.get("last_cdcsm_soumatiere_id"):
                initial["soumatiere"] = request.session.get("last_cdcsm_soumatiere_id")
            if request.session.get("last_cdcsm_niveau_id"):
                initial["niveau"] = request.session.get("last_cdcsm_niveau_id")
            if request.session.get("last_cdcsm_coef_matiere") is not None:
                initial["coef_matiere"] = request.session.get("last_cdcsm_coef_matiere")
        form = SoumatiereNiveauCoefForm(initial=initial, ecole=ecole)

    rows = []
    seen = set()
    for item in base_qs:
        key = (item.soumatiere_id, item.niveau_id)
        if key in seen:
            continue
        seen.add(key)
        rows.append(item)
    page_obj = _paginate_items(request, rows)

    return render(
        request,
        "enseignements/classedecoursoumatiere_form_list.html",
        {
            "form": form,
            "items": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "editing": bool(editing),
            "edit_soumatiere_id": int(edit_soumatiere_id) if edit_soumatiere_id and edit_soumatiere_id.isdigit() else None,
            "edit_niveau_id": int(edit_niveau_id) if edit_niveau_id and edit_niveau_id.isdigit() else None,
        },
    )


@login_required
def classedecoursoumatiere_create(request):
    return redirect("enseignements:classedecoursoumatiere_list")


@login_required
def classedecoursoumatiere_update(request, pk):
    item = get_object_or_404(CoefficientSoumatiereNiveau, pk=pk)
    return redirect(
        f"{reverse('enseignements:classedecoursoumatiere_list')}?soumatiere={item.soumatiere_id}&niveau={item.niveau_id}"
    )


@login_required
def classedecoursoumatiere_delete(request, pk):
    item = get_object_or_404(CoefficientSoumatiereNiveau, pk=pk)
    item.delete()
    messages.success(request, "Ligne(s) supprim?e(s).")
    return redirect("enseignements:classedecoursoumatiere_list")


@login_required
def regroupement_list(request):
    items = RegroupementMatiere.objects.order_by("libelle_regroupement")
    page_obj = _paginate_items(request, items)
    context = _crud_context("Regroupements", "regroupement", "enseignements:regroupement_list", object_list=page_obj)
    context["page_obj"] = page_obj
    context["pagination_query"] = _pagination_query(request)
    return render(
        request,
        "enseignements/generic_list.html",
        context,
    )


@login_required
def regroupement_create(request):
    return _handle_create_update(
        request,
        RegroupementMatiereForm,
        "Ajouter un regroupement",
        "regroupement",
        "enseignements:regroupement_list",
    )


@login_required
def regroupement_update(request, pk):
    return _handle_create_update(
        request,
        RegroupementMatiereForm,
        "Modifier un regroupement",
        "regroupement",
        "enseignements:regroupement_list",
        instance=get_object_or_404(RegroupementMatiere, pk=pk),
    )


@login_required
def regroupement_delete(request, pk):
    return _handle_delete(request, RegroupementMatiere, pk, "regroupement", "enseignements:regroupement_list")


@login_required
def evaluation_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    edit_id = request.GET.get("edit")
    instance = None
    if edit_id and str(edit_id).isdigit():
        instance = get_object_or_404(Evaluation, pk=edit_id, ecole=ecole)

    if request.method == "POST":
        posted_id = request.POST.get("evaluation_id")
        posted_instance = None
        if posted_id and str(posted_id).isdigit():
            posted_instance = get_object_or_404(Evaluation, pk=posted_id, ecole=ecole)
        form = EvaluationForm(request.POST, instance=posted_instance, ecole=ecole)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            messages.success(request, "Evaluation enregistree.")
            return redirect("enseignements:evaluation_list")
    else:
        form = EvaluationForm(instance=instance, ecole=ecole)
        if not instance:
            annee_active = annee_active_pour_ecole(ecole)
            if annee_active:
                form.fields["annee_scolaire"].initial = annee_active.pk

    date_filter = (request.GET.get("date") or "").strip()
    classe_filter = (request.GET.get("classe") or "").strip()
    soumatiere_filter = (request.GET.get("soumatiere") or "").strip()
    professeur_filter = (request.GET.get("professeur") or "").strip()
    periode_filter = (request.GET.get("periode") or "").strip()
    q = (request.GET.get("q") or "").strip()

    items = Evaluation.objects.filter(ecole=ecole).select_related(
        "classe_de_cour", "soumatiere", "periode", "annee_scolaire", "professeur"
    )
    if date_filter:
        items = items.filter(date_evaluation=date_filter)
    if classe_filter:
        items = items.filter(classe_de_cour_id=classe_filter)
    if soumatiere_filter:
        items = items.filter(soumatiere_id=soumatiere_filter)
    if professeur_filter:
        items = items.filter(professeur_id=professeur_filter)
    if periode_filter:
        items = items.filter(periode_id=periode_filter)
    if q:
        items = items.filter(libelle_evaluation__icontains=q)
    items = items.order_by("-date_evaluation", "classe_de_cour__libelle", "libelle_evaluation")
    page_obj = _paginate_items(request, items)

    return render(
        request,
        "enseignements/evaluation_form_list.html",
        {
            "object_list": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "form": form,
            "editing": bool(instance),
            "evaluation_courante_id": instance.id if instance else None,
            "classes": Classe.objects.filter(ecole=ecole).order_by("libelle"),
            "soumatieres": SouMatiere.objects.filter(evaluations__ecole=ecole).distinct().order_by("libelle_soumatiere"),
            "professeurs": Enseignant.objects.filter(evaluations__ecole=ecole).distinct().order_by("nom_ens", "prenom_ens"),
            "periodes": Periode.objects.filter(ecole=ecole).order_by("ordre"),
            "selected_filters": {
                "date": date_filter,
                "classe": classe_filter,
                "soumatiere": soumatiere_filter,
                "professeur": professeur_filter,
                "periode": periode_filter,
                "q": q,
            },
        },
    )


@login_required
def evaluation_create(request):
    return redirect("enseignements:evaluation_list")


@login_required
def evaluation_update(request, pk):
    return redirect(f"{reverse('enseignements:evaluation_list')}?edit={pk}")


@login_required
def evaluation_delete(request, pk):
    return _handle_delete(request, Evaluation, pk, "evaluation", "enseignements:evaluation_list")


@login_required
def evaluation_notes(request, pk):
    ecole = getattr(request, "ecole", None)
    evaluation = get_object_or_404(
        Evaluation.objects.select_related("classe_de_cour", "soumatiere", "periode", "annee_scolaire"),
        pk=pk,
        ecole=ecole,
    )
    eleves = eleves_actifs_qs(
        ecole=ecole,
        annee_scolaire=evaluation.annee_scolaire,
        classe=evaluation.classe_de_cour,
    ).order_by("nom", "prenoms")
    active_ids = list(eleves.values_list("id", flat=True))
    if active_ids:
        NoteEvaluation.objects.filter(ecole=ecole, evaluation=evaluation).exclude(eleve_id__in=active_ids).delete()
    else:
        NoteEvaluation.objects.filter(ecole=ecole, evaluation=evaluation).delete()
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
                messages.error(
                    request,
                    f"Note hors barÃ¨me pour {eleve.nom} {eleve.prenoms} (0 a {evaluation.bareme}).",
                )
                has_error = True
                continue

            NoteEvaluation.objects.update_or_create(
                evaluation=evaluation,
                eleve=eleve,
                defaults={
                    "ecole": ecole,
                    "note": valeur,
                },
            )

        if not has_error:
            try:
                calculer_moyennes_classe(
                    ecole=ecole,
                    annee_scolaire=evaluation.annee_scolaire,
                    periode=evaluation.periode,
                    classe=evaluation.classe_de_cour,
                )
                messages.success(request, "Notes enregistrees et moyennes mises a jour.")
            except ValueError as exc:
                messages.error(request, str(exc))
            return redirect("enseignements:evaluation_notes", pk=evaluation.pk)

    notes_map = {
        note.eleve_id: note
        for note in NoteEvaluation.objects.filter(ecole=ecole, evaluation=evaluation).select_related("eleve")
    }
    rows = []
    for eleve in eleves:
        note_obj = notes_map.get(eleve.id)
        rows.append({"eleve": eleve, "note": str(note_obj.note) if note_obj else ""})

    return render(
        request,
        "enseignements/evaluation_notes.html",
        {
            "evaluation": evaluation,
            "rows": rows,
            "notes_count": len(notes_map),
        },
    )


@login_required
def note_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(ecole)
    reset_requested = request.GET.get("reset") == "1"
    selected = {
        field: (request.GET.get(field) or "").strip()
        for field in NOTE_LIST_FILTER_FIELDS
    }
    submitted_filter_keys = any(field in request.GET for field in NOTE_LIST_FILTER_FIELDS)
    restored_search = False

    if reset_requested:
        request.session.pop(NOTE_LIST_SEARCH_SESSION_KEY, None)
        selected = {field: "" for field in NOTE_LIST_FILTER_FIELDS}
    else:
        saved_search = request.session.get(NOTE_LIST_SEARCH_SESSION_KEY) or {}
        same_ecole = saved_search.get("ecole_id") == ecole.id
        same_annee = saved_search.get("annee_active_id") == (annee_active.id if annee_active else None)
        if saved_search and same_ecole and same_annee and not submitted_filter_keys:
            selected = {
                field: str(saved_search.get(field) or "")
                for field in NOTE_LIST_FILTER_FIELDS
            }
            restored_search = any(selected.values())

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True)
    if annee_active:
        classes_qs = classes_qs.filter(annee_scolaire=annee_active)
    classes_qs = classes_qs.order_by("libelle")

    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")

    evaluations_base_qs = Evaluation.objects.filter(ecole=ecole)
    if annee_active:
        evaluations_base_qs = evaluations_base_qs.filter(annee_scolaire=annee_active)

    soumatieres_qs = SouMatiere.objects.filter(evaluations__ecole=ecole)
    if annee_active:
        soumatieres_qs = soumatieres_qs.filter(evaluations__annee_scolaire=annee_active)
    if selected["classe"]:
        soumatieres_qs = soumatieres_qs.filter(evaluations__classe_de_cour_id=selected["classe"])
    soumatieres_qs = soumatieres_qs.distinct().order_by("libelle_soumatiere")

    evaluations_qs = evaluations_base_qs
    if selected["classe"]:
        evaluations_qs = evaluations_qs.filter(classe_de_cour_id=selected["classe"])
    if selected["soumatiere"]:
        evaluations_qs = evaluations_qs.filter(soumatiere_id=selected["soumatiere"])
    if selected["periode"]:
        evaluations_qs = evaluations_qs.filter(periode_id=selected["periode"])
    evaluations_qs = evaluations_qs.order_by("-date_evaluation", "libelle_evaluation")

    selected_classe = classes_qs.filter(pk=selected["classe"]).first() if selected["classe"] else None
    selected_soumatiere = soumatieres_qs.filter(pk=selected["soumatiere"]).first() if selected["soumatiere"] else None
    can_show_results = selected_classe is not None and selected_soumatiere is not None

    eleves_qs = Eleve.objects.none()
    active_ids = []
    if can_show_results and annee_active:
        eleves_qs = eleves_actifs_qs(
            ecole=ecole,
            annee_scolaire=annee_active,
            classe=selected_classe,
        ).order_by("nom", "prenoms")
        active_ids = list(eleves_qs.values_list("id", flat=True))

    if can_show_results:
        notes_qs = (
            NoteEvaluation.objects.filter(
                ecole=ecole,
                evaluation__classe_de_cour=selected_classe,
                evaluation__soumatiere=selected_soumatiere,
            )
            .select_related(
                "eleve",
                "evaluation",
                "evaluation__classe_de_cour",
                "evaluation__soumatiere",
                "evaluation__soumatiere__matiere",
                "evaluation__periode",
                "evaluation__annee_scolaire",
            )
            .order_by(
                "-evaluation__date_evaluation",
                "evaluation__classe_de_cour__libelle",
                "evaluation__soumatiere__libelle_soumatiere",
                "eleve__nom",
                "eleve__prenoms",
            )
        )
        if annee_active:
            notes_qs = notes_qs.filter(evaluation__annee_scolaire=annee_active)
        if active_ids:
            notes_qs = notes_qs.filter(eleve_id__in=active_ids)
        else:
            notes_qs = notes_qs.none()
        if selected["periode"]:
            notes_qs = notes_qs.filter(evaluation__periode_id=selected["periode"])
        if selected["soumatiere"]:
            notes_qs = notes_qs.filter(evaluation__soumatiere_id=selected["soumatiere"])
        if selected["evaluation"]:
            notes_qs = notes_qs.filter(evaluation_id=selected["evaluation"])
        if selected["eleve"]:
            notes_qs = notes_qs.filter(eleve_id=selected["eleve"])
        if selected["q"]:
            notes_qs = notes_qs.filter(
                Q(eleve__nom__icontains=selected["q"])
                | Q(eleve__prenoms__icontains=selected["q"])
                | Q(eleve__matricule__icontains=selected["q"])
                | Q(evaluation__libelle_evaluation__icontains=selected["q"])
            )
        request.session[NOTE_LIST_SEARCH_SESSION_KEY] = {
            "ecole_id": ecole.id,
            "annee_active_id": annee_active.id if annee_active else None,
            **selected,
        }
    else:
        notes_qs = NoteEvaluation.objects.none()
    page_obj = _paginate_items(request, notes_qs)

    context = {
        "notes": page_obj,
        "page_obj": page_obj,
        "pagination_query": _pagination_query(request),
        "classes": classes_qs,
        "periodes": periodes_qs,
        "soumatieres": soumatieres_qs,
        "evaluations": evaluations_qs,
        "eleves": eleves_qs,
        "selected": selected,
        "can_show_results": can_show_results,
        "restored_search": restored_search,
    }
    return render(request, "enseignements/note_list.html", context)


@login_required
def absence_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).order_by("libelle")
    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")
    annee_active = annee_active_pour_ecole(ecole)
    annees_qs = AnneeScolaire.objects.order_by("-libelle")

    selected_classe_id = (request.POST.get("classe_id") if request.method == "POST" else request.GET.get("classe_id")) or ""
    selected_periode_id = (request.POST.get("periode_id") if request.method == "POST" else request.GET.get("periode_id")) or ""
    selected_annee_id = (
        (request.POST.get("annee_id") if request.method == "POST" else request.GET.get("annee_id"))
        or (str(annee_active.id) if annee_active else "")
    )
    selected_date = (request.POST.get("date_absence") if request.method == "POST" else request.GET.get("date_absence")) or date.today().isoformat()

    selected_classe = classes_qs.filter(pk=selected_classe_id).first() if selected_classe_id else None
    selected_periode = periodes_qs.filter(pk=selected_periode_id).first() if selected_periode_id else None
    selected_annee = annees_qs.filter(pk=selected_annee_id).first() if selected_annee_id else None

    motif_options = ["Maladie", "Rendez-vous medical", "Deuil familial", "Retard transport", "Sortie autorisee"]

    def parse_motif(choice, custom):
        c = (choice or "").strip()
        t = (custom or "").strip()
        return t if c == "__other__" else (c or t)

    rows = []
    if selected_classe and selected_periode and selected_annee:
        eleves = eleves_actifs_qs(
            ecole=ecole,
            annee_scolaire=selected_annee,
            classe=selected_classe,
        ).order_by("nom", "prenoms")
        action = request.POST.get("action") if request.method == "POST" else ""
        if request.method == "POST" and action == "save":
            has_error = False
            max_absence_saisie = Decimal("0")
            for eleve in eleves:
                raw_h = (request.POST.get(f"h_{eleve.id}") or "").strip()
                if not raw_h:
                    continue
                try:
                    heures_val = Decimal(raw_h.replace(",", "."))
                except InvalidOperation:
                    continue
                if heures_val > max_absence_saisie:
                    max_absence_saisie = heures_val

            if max_absence_saisie > 0:
                try:
                    dt_abs = datetime.strptime(selected_date, "%Y-%m-%d").date()
                except ValueError:
                    dt_abs = None

                jour_map = {
                    0: "lundi",
                    1: "mardi",
                    2: "mercredi",
                    3: "jeudi",
                    4: "vendredi",
                    5: "samedi",
                    6: "dimanche",
                }
                cours_jour = Cours.objects.none()
                if dt_abs is not None:
                    jour_label = jour_map.get(dt_abs.weekday(), "")
                    cours_jour = Cours.objects.filter(
                        ecole=ecole,
                        classe_de_cour=selected_classe,
                        jour__jour__iexact=jour_label,
                    ).select_related("plage_horaire")

                if not cours_jour.exists():
                    has_error = True
                    messages.error(
                        request,
                        "Aucun cours programme pour cette classe a cette date selon l'emploi du temps.",
                    )
                else:
                    seen_plages = set()
                    total_heures_jour = Decimal("0")
                    for cours in cours_jour:
                        # Regle metier: 1 plage horaire avec matiere dispensee = 1 heure
                        if (
                            not cours.plage_horaire_id
                            or cours.plage_horaire_id in seen_plages
                            or not cours.matiere_id
                        ):
                            continue
                        seen_plages.add(cours.plage_horaire_id)
                        total_heures_jour += Decimal("1")
                    if max_absence_saisie > total_heures_jour:
                        has_error = True
                        messages.error(
                            request,
                            f"Absence maximale saisie ({max_absence_saisie}) superieure au volume horaire du jour ({total_heures_jour}).",
                        )

            if not has_error:
                for eleve in eleves:
                    raw_h = (request.POST.get(f"h_{eleve.id}") or "").strip()
                    justif = request.POST.get(f"j_{eleve.id}") == "1"
                    motif = parse_motif(request.POST.get(f"mt_{eleve.id}"), request.POST.get(f"mc_{eleve.id}"))
                    if not raw_h:
                        AbsenceEleve.objects.filter(
                            ecole=ecole,
                            annee_scolaire=selected_annee,
                            periode=selected_periode,
                            classe_de_cour=selected_classe,
                            eleve=eleve,
                            date_absence=selected_date,
                        ).delete()
                        continue
                    try:
                        heures_val = Decimal(raw_h.replace(",", "."))
                    except InvalidOperation:
                        has_error = True
                        messages.error(request, f"Heures invalides pour {eleve.nom} {eleve.prenoms}.")
                        continue
                    if heures_val < 0 or heures_val > 24:
                        has_error = True
                        messages.error(request, f"Heures invalides pour {eleve.nom} {eleve.prenoms} (0 a 24).")
                        continue
                    AbsenceEleve.objects.update_or_create(
                        ecole=ecole,
                        annee_scolaire=selected_annee,
                        periode=selected_periode,
                        classe_de_cour=selected_classe,
                        eleve=eleve,
                        date_absence=selected_date,
                        defaults={"heures": heures_val, "est_justifiee": justif, "motif": motif},
                    )

            if not has_error:
                try:
                    generer_bulletins_classe(
                        ecole=ecole,
                        annee_scolaire=selected_annee,
                        periode=selected_periode,
                        classe=selected_classe,
                    )
                    messages.success(request, "Absences mises a jour.")
                except ValueError as exc:
                    messages.error(request, str(exc))
                return redirect(
                    f"{reverse('enseignements:absence_history')}?classe_id={selected_classe.id}"
                    f"&periode_id={selected_periode.id}&annee_id={selected_annee.id}&date_absence={selected_date}"
                )

        absences_map = {
            a.eleve_id: a
            for a in AbsenceEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=selected_annee,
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
    elif request.method == "POST":
        messages.error(request, "S?lectionne classe, periode et ann?e scolaire.")

    return render(
        request,
        "enseignements/absence_list.html",
        {
            "classes": classes_qs,
            "periodes": periodes_qs,
            "annees": annees_qs,
            "selected_classe": selected_classe,
            "selected_periode": selected_periode,
            "selected_annee": selected_annee,
            "selected_date": selected_date,
            "rows": rows,
            "motif_options": motif_options,
        },
    )


@login_required
def absence_history(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).order_by("libelle")
    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")
    annee_active = annee_active_pour_ecole(ecole)
    annees_qs = AnneeScolaire.objects.order_by("-libelle")

    motif_options = ["Maladie", "Rendez-vous medical", "Deuil familial", "Retard transport", "Sortie autorisee"]

    def parse_motif(choice, custom):
        c = (choice or "").strip()
        t = (custom or "").strip()
        return t if c == "__other__" else (c or t)

    classe_id = (request.POST.get("classe_id") if request.method == "POST" else request.GET.get("classe_id")) or ""
    periode_id = (request.POST.get("periode_id") if request.method == "POST" else request.GET.get("periode_id")) or ""
    annee_id = (request.POST.get("annee_id") if request.method == "POST" else request.GET.get("annee_id")) or ""
    date_absence = (request.POST.get("date_absence") if request.method == "POST" else request.GET.get("date_absence")) or ""
    eleve_id = (request.POST.get("eleve_id") if request.method == "POST" else request.GET.get("eleve_id")) or ""
    justifiee = (request.POST.get("justifiee") if request.method == "POST" else request.GET.get("justifiee")) or ""
    edit_id = (request.GET.get("edit_id") or request.POST.get("edit_id") or "").strip()

    selected_classe = classes_qs.filter(pk=classe_id).first() if classe_id else None
    selected_periode = periodes_qs.filter(pk=periode_id).first() if periode_id else None
    selected_annee = annees_qs.filter(pk=annee_id).first() if annee_id else None

    if selected_annee:
        eleves_for_filter = eleves_actifs_qs(
            ecole=ecole,
            annee_scolaire=selected_annee,
            classe=selected_classe,
        ).order_by("nom", "prenoms")
    else:
        eleves_for_filter = Eleve.objects.filter(ecole=ecole)
        if selected_classe:
            eleves_for_filter = eleves_for_filter.filter(classe=selected_classe)
        eleves_for_filter = eleves_for_filter.order_by("nom", "prenoms")

    qs = AbsenceEleve.objects.filter(ecole=ecole)
    if selected_annee:
        qs = qs.filter(annee_scolaire=selected_annee)
    if selected_classe:
        qs = qs.filter(classe_de_cour=selected_classe)
    if selected_periode:
        qs = qs.filter(periode=selected_periode)
    if date_absence:
        qs = qs.filter(date_absence=date_absence)
    if eleve_id:
        qs = qs.filter(eleve_id=eleve_id)
    if justifiee == "1":
        qs = qs.filter(est_justifiee=True)
    elif justifiee == "0":
        qs = qs.filter(est_justifiee=False)

    action = request.POST.get("action") if request.method == "POST" else ""
    if request.method == "POST" and action in {"update_item", "delete_item"}:
        abs_id = request.POST.get("absence_id")
        abs_obj = AbsenceEleve.objects.filter(pk=abs_id, ecole=ecole).first()
        if abs_obj:
            if action == "delete_item":
                abs_obj.delete()
            else:
                raw_h = (request.POST.get("edit_heures") or "").strip()
                justif = request.POST.get("edit_justifiee") == "1"
                motif = parse_motif(request.POST.get("edit_motif_type"), request.POST.get("edit_motif_custom"))
                try:
                    heures_val = Decimal(raw_h.replace(",", "."))
                except InvalidOperation:
                    heures_val = None
                    messages.error(request, "Heures invalides.")
                if heures_val is not None:
                    if heures_val < 0 or heures_val > 24:
                        messages.error(request, "Heures invalides (0 a 24).")
                    else:
                        abs_obj.heures = heures_val
                        abs_obj.est_justifiee = justif
                        abs_obj.motif = motif
                        abs_obj.save()
            try:
                generer_bulletins_classe(
                    ecole=ecole,
                    annee_scolaire=abs_obj.annee_scolaire,
                    periode=abs_obj.periode,
                    classe=abs_obj.classe_de_cour,
                )
            except ValueError as exc:
                messages.error(request, str(exc))
        return redirect(
            f"{reverse('enseignements:absence_history')}?classe_id={classe_id}&periode_id={periode_id}"
            f"&annee_id={annee_id}&date_absence={date_absence}&eleve_id={eleve_id}&justifiee={justifiee}"
        )

    absences = list(
        qs.select_related("eleve", "classe_de_cour", "periode", "annee_scolaire").order_by("-date_absence", "eleve__nom")
    )
    page_obj = _paginate_items(request, absences)

    return render(
        request,
        "enseignements/absence_history.html",
        {
            "classes": classes_qs,
            "periodes": periodes_qs,
            "annees": annees_qs,
            "eleves": eleves_for_filter,
            "absences": page_obj,
            "page_obj": page_obj,
            "pagination_query": _pagination_query(request),
            "selected": {
                "classe_id": classe_id,
                "periode_id": periode_id,
                "annee_id": annee_id,
                "date_absence": date_absence,
                "eleve_id": eleve_id,
                "justifiee": justifiee,
            },
            "motif_options": motif_options,
            "edit_id": int(edit_id) if edit_id.isdigit() else None,
        },
    )


@login_required
def conduite_list(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).order_by("libelle")
    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")
    annee_active = annee_active_pour_ecole(ecole)
    annees_qs = AnneeScolaire.objects.order_by("-libelle")

    selected_classe_id = (request.POST.get("classe_id") if request.method == "POST" else request.GET.get("classe_id")) or ""
    selected_periode_id = (request.POST.get("periode_id") if request.method == "POST" else request.GET.get("periode_id")) or ""
    selected_annee_id = (
        (request.POST.get("annee_id") if request.method == "POST" else request.GET.get("annee_id"))
        or (str(annee_active.id) if annee_active else "")
    )

    selected_classe = classes_qs.filter(pk=selected_classe_id).first() if selected_classe_id else None
    selected_periode = periodes_qs.filter(pk=selected_periode_id).first() if selected_periode_id else None
    selected_annee = annees_qs.filter(pk=selected_annee_id).first() if selected_annee_id else None

    rows = []
    if selected_classe and selected_periode and selected_annee:
        eleves = eleves_actifs_qs(
            ecole=ecole,
            annee_scolaire=selected_annee,
            classe=selected_classe,
        ).order_by("nom", "prenoms")
        conduites_map = {
            c.eleve_id: c
            for c in ConduiteEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=selected_annee,
                periode=selected_periode,
                classe_de_cour=selected_classe,
            )
        }

        if request.method == "POST" and request.POST.get("action") == "save":
            has_error = False
            for eleve in eleves:
                raw_note = (request.POST.get(f"note_{eleve.id}") or "").strip()
                raw_app = (request.POST.get(f"app_{eleve.id}") or "").strip()
                if not raw_note:
                    ConduiteEleve.objects.filter(
                        ecole=ecole,
                        annee_scolaire=selected_annee,
                        periode=selected_periode,
                        classe_de_cour=selected_classe,
                        eleve=eleve,
                    ).delete()
                    continue
                try:
                    note_val = Decimal(raw_note)
                except InvalidOperation:
                    has_error = True
                    messages.error(request, f"Note invalide pour {eleve.nom} {eleve.prenoms}.")
                    continue
                if note_val < 0 or note_val > 20:
                    has_error = True
                    messages.error(request, f"La conduite de {eleve.nom} {eleve.prenoms} doit etre entre 0 et 20.")
                    continue
                ConduiteEleve.objects.update_or_create(
                    ecole=ecole,
                    annee_scolaire=selected_annee,
                    periode=selected_periode,
                    classe_de_cour=selected_classe,
                    eleve=eleve,
                    defaults={"note": note_val, "appreciation": raw_app},
                )

            if not has_error:
                try:
                    generer_bulletins_classe(
                        ecole=ecole,
                        annee_scolaire=selected_annee,
                        periode=selected_periode,
                        classe=selected_classe,
                    )
                    messages.success(request, "Conduites enregistrees et bulletins recalcules.")
                except ValueError as exc:
                    messages.error(request, str(exc))
                return redirect(
                    f"{reverse('enseignements:conduite_list')}?classe_id={selected_classe.id}"
                    f"&periode_id={selected_periode.id}&annee_id={selected_annee.id}"
                )

            conduites_map = {
                c.eleve_id: c
                for c in ConduiteEleve.objects.filter(
                    ecole=ecole,
                    annee_scolaire=selected_annee,
                    periode=selected_periode,
                    classe_de_cour=selected_classe,
                )
            }

        for eleve in eleves:
            conduite = conduites_map.get(eleve.id)
            rows.append(
                {
                    "eleve": eleve,
                    "note": str(conduite.note) if conduite else "",
                    "appreciation": conduite.appreciation if conduite else "",
                }
            )
    elif request.method == "POST":
        messages.error(request, "S?lectionne classe, periode et ann?e scolaire.")

    return render(
        request,
        "enseignements/conduite_list.html",
        {
            "classes": classes_qs,
            "periodes": periodes_qs,
            "annees": annees_qs,
            "selected_classe": selected_classe,
            "selected_periode": selected_periode,
            "selected_annee": selected_annee,
            "rows": rows,
        },
    )


@login_required
def evaluation_form_options(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        return JsonResponse({"soumatieres": [], "professeurs": []})

    classe_id = request.GET.get("classe_id")
    soumatiere_id = request.GET.get("soumatiere_id")
    soumatieres_data = []
    professeurs_data = []

    classe = None
    if classe_id:
        classe = Classe.objects.filter(ecole=ecole, pk=classe_id).first()

    if classe:
        matiere_ids = (
            Cours.objects.filter(
                ecole=ecole,
                classe_de_cour=classe,
                matiere__isnull=False,
            )
            .values_list("matiere_id", flat=True)
            .distinct()
        )
        soumatieres = (
            SouMatiere.objects.filter(matiere_id__in=matiere_ids)
            .select_related("matiere")
            .distinct()
            .order_by("libelle_soumatiere")
        )
        soumatieres_data = [{"id": s.id, "libelle": s.libelle_soumatiere} for s in soumatieres]

        if soumatiere_id:
            soumatiere = soumatieres.filter(pk=soumatiere_id).first()
            if soumatiere:
                prof_ids = (
                    Cours.objects.filter(
                        ecole=ecole,
                        classe_de_cour=classe,
                        matiere=soumatiere.matiere,
                        enseignant__isnull=False,
                    )
                    .values_list("enseignant_id", flat=True)
                    .distinct()
                )
                professeurs = (
                    Enseignant.objects.filter(ecole=ecole, id__in=prof_ids).order_by("nom_ens", "prenom_ens")
                )
                professeurs_data = [
                    {"id": p.id, "libelle": f"{p.nom_ens} {p.prenom_ens}".strip()}
                    for p in professeurs
                ]

    return JsonResponse({"soumatieres": soumatieres_data, "professeurs": professeurs_data})


@login_required
def bulletin_classe(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).order_by("libelle")
    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")
    annees_qs = AnneeScolaire.objects.order_by("-libelle")

    selected_classe = None
    selected_periode = None
    selected_annee = None
    bulletins = []
    matieres = []
    bulletin_rows = []
    classe_id = (request.POST.get("classe_id") if request.method == "POST" else request.GET.get("classe_id")) or ""
    periode_id = (request.POST.get("periode_id") if request.method == "POST" else request.GET.get("periode_id")) or ""
    annee_id = (request.POST.get("annee_id") if request.method == "POST" else request.GET.get("annee_id")) or ""

    if classe_id:
        selected_classe = get_object_or_404(classes_qs, pk=classe_id)
    if periode_id:
        selected_periode = get_object_or_404(periodes_qs, pk=periode_id)
    if annee_id:
        selected_annee = get_object_or_404(annees_qs, pk=annee_id)
    if not selected_annee and selected_classe:
        selected_annee = selected_classe.annee_scolaire

    if request.method == "POST" and request.POST.get("action") in {"regenerate", "save_bulletins"}:
        if selected_classe and selected_periode and selected_annee:
            try:
                generated_qs = generer_bulletins_classe(
                    ecole=ecole,
                    annee_scolaire=selected_annee,
                    periode=selected_periode,
                    classe=selected_classe,
                )
                generated_qs.update(verifie_enregistrement=True)
                messages.success(request, "Bulletins generes et enregistres. Vous pouvez maintenant consulter et imprimer.")
            except ValueError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, "S?lectionne classe, periode et ann?e scolaire.")
        return redirect(
            f"{reverse('enseignements:bulletin_classe')}?classe_id={classe_id}&periode_id={periode_id}&annee_id={selected_annee.id if selected_annee else annee_id}"
        )

    if selected_classe and selected_periode and selected_annee:
        active_ids = list(
            eleves_actifs_qs(
                ecole=ecole,
                annee_scolaire=selected_annee,
                classe=selected_classe,
            ).values_list("id", flat=True)
        )
        bulletins = list(
            Bulletin.objects.filter(
                ecole=ecole,
                annee_scolaire=selected_annee,
                periode=selected_periode,
                classe_de_cour=selected_classe,
                eleve_id__in=active_ids,
                verifie_enregistrement=True,
            )
            .select_related("eleve")
            .order_by("rang_general", "eleve__nom", "eleve__prenoms")
        )
        matieres = list(
            SouMatiere.objects.filter(
                moyennes__ecole=ecole,
                moyennes__classe_de_cour=selected_classe,
                moyennes__periode=selected_periode,
                moyennes__annee_scolaire=selected_annee,
            )
            .distinct()
            .order_by("libelle_soumatiere")
        )
        moyennes = (
            MoyenneEleve.objects.filter(
                ecole=ecole,
                classe_de_cour=selected_classe,
                periode=selected_periode,
                annee_scolaire=selected_annee,
                eleve_id__in=active_ids,
            )
            .select_related("eleve", "soumatiere")
            .order_by("eleve__nom", "soumatiere__libelle_soumatiere")
        )
        moyennes_map = {}
        for m in moyennes:
            moyennes_map[(m.eleve_id, m.soumatiere_id)] = m.moyenne_matiere

        for bulletin in bulletins:
            notes_par_matiere = []
            for matiere in matieres:
                notes_par_matiere.append(moyennes_map.get((bulletin.eleve_id, matiere.id)))
            bulletin_rows.append({"bulletin": bulletin, "notes_par_matiere": notes_par_matiere})
    elif request.method == "GET" and (classe_id or periode_id or annee_id):
        messages.error(request, "S?lectionne classe, periode et ann?e scolaire.")

    return render(
        request,
        "enseignements/bulletin_classe.html",
        {
            "classes": classes_qs,
            "periodes": periodes_qs,
            "annees": annees_qs,
            "selected_classe": selected_classe,
            "selected_periode": selected_periode,
            "selected_annee": selected_annee,
            "bulletins": bulletins,
            "matieres": matieres,
            "bulletin_rows": bulletin_rows,
            "has_saved_bulletins": bool(bulletins),
        },
    )


@login_required
def bulletin_print_all(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classe_id = request.GET.get("classe_id")
    periode_id = request.GET.get("periode_id")
    annee_id = request.GET.get("annee_id")
    if not (classe_id and periode_id and annee_id):
        messages.error(request, "References bulletin manquantes.")
        return redirect("enseignements:bulletin_classe")

    classe = get_object_or_404(Classe.objects.filter(ecole=ecole), pk=classe_id)
    periode = get_object_or_404(Periode.objects.filter(ecole=ecole), pk=periode_id)
    annee = get_object_or_404(AnneeScolaire.objects.all(), pk=annee_id)

    bulletins = list(
        Bulletin.objects.filter(
            ecole=ecole,
            classe_de_cour=classe,
            periode=periode,
            annee_scolaire=annee,
            eleve_id__in=eleves_actifs_qs(ecole=ecole, annee_scolaire=annee, classe=classe).values_list("id", flat=True),
            verifie_enregistrement=True,
        ).order_by("rang_general", "eleve__nom", "eleve__prenoms")
    )
    if not bulletins:
        messages.error(request, "Aucun bulletin enregistre pour cette selection. Enregistrez d'abord les bulletins.")
        return redirect(
            f"{reverse('enseignements:bulletin_classe')}?classe_id={classe.id}&periode_id={periode.id}&annee_id={annee.id}"
        )

    pages_html = []
    body_re = re.compile(r"<body[^>]*>(.*)</body>", re.IGNORECASE | re.DOTALL)
    print_tools_re = re.compile(r"<div class=\"print-tools\">.*?</div>", re.IGNORECASE | re.DOTALL)
    for b in bulletins:
        response = bulletin_print(request, b.id)
        html = response.content.decode("utf-8", errors="ignore")
        match = body_re.search(html)
        body_html = match.group(1) if match else html
        body_html = print_tools_re.sub("", body_html)
        pages_html.append(body_html)

    return render(
        request,
        "enseignements/bulletin_print_all.html",
        {
            "classe": classe,
            "periode": periode,
            "annee": annee,
            "bulletins": bulletins,
            "pages_html": pages_html,
        },
    )


@login_required
def bulletin_print(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    bulletin = get_object_or_404(
        Bulletin.objects.select_related("eleve", "classe_de_cour", "periode", "annee_scolaire", "classe_de_cour__niveau"),
        pk=pk,
        ecole=ecole,
    )
    if not bulletin.verifie_enregistrement:
        messages.error(request, "Ce bulletin n'est pas encore enregistre. Enregistrez les bulletins avant impression.")
        return redirect(
            f"{reverse('enseignements:bulletin_classe')}?classe_id={bulletin.classe_de_cour_id}&periode_id={bulletin.periode_id}&annee_id={bulletin.annee_scolaire_id}"
        )
    classe = bulletin.classe_de_cour
    eleve = bulletin.eleve
    is_active_eleve = eleves_actifs_qs(
        ecole=ecole,
        annee_scolaire=bulletin.annee_scolaire,
        classe=classe,
    ).filter(pk=eleve.pk).exists()
    if not is_active_eleve:
        messages.error(request, "Ce bulletin concerne un eleve non actif.")
        return redirect("enseignements:bulletin_classe")
    active_ids = list(
        eleves_actifs_qs(ecole=ecole, annee_scolaire=bulletin.annee_scolaire, classe=classe).values_list("id", flat=True)
    )

    moyennes_qs = (
        MoyenneEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=bulletin.annee_scolaire,
            periode=bulletin.periode,
            classe_de_cour=classe,
            eleve=eleve,
        )
        .select_related("soumatiere__matiere", "professeur")
        .order_by("soumatiere__matiere__libelle_matiere", "soumatiere__libelle_soumatiere")
    )

    # Rangs par sous-matiere calcules a la volÃ©e sur la classe
    ranks_map = {}
    for soum_id in moyennes_qs.values_list("soumatiere_id", flat=True):
        ranked = list(
            MoyenneEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=bulletin.annee_scolaire,
                periode=bulletin.periode,
                classe_de_cour=classe,
                soumatiere_id=soum_id,
                eleve_id__in=active_ids,
            ).order_by("-moyenne_matiere", "eleve__nom", "eleve__prenoms")
        )
        last_val = None
        current_rank = 0
        for idx, row in enumerate(ranked, start=1):
            if last_val is None or row.moyenne_matiere != last_val:
                current_rank = idx
                last_val = row.moyenne_matiere
            if row.eleve_id == eleve.id:
                ranks_map[soum_id] = current_rank
                break

    # Moyennes/rangs annuels par sous-matiere (moyenne des periodes disponibles)
    soumatiere_ids = list(moyennes_qs.values_list("soumatiere_id", flat=True))
    annual_values = defaultdict(list)
    annual_rank_map = {}
    annual_moy_map = {}
    if soumatiere_ids:
        annual_all = (
            MoyenneEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=bulletin.annee_scolaire,
                classe_de_cour=classe,
                soumatiere_id__in=soumatiere_ids,
                eleve_id__in=active_ids,
            )
            .values("eleve_id", "soumatiere_id", "moyenne_matiere")
            .order_by("soumatiere_id", "eleve_id")
        )
        for row in annual_all:
            annual_values[(row["eleve_id"], row["soumatiere_id"])].append(row["moyenne_matiere"])

        by_soumatiere = defaultdict(list)
        for (eleve_id, soum_id), values in annual_values.items():
            if not values:
                continue
            avg_val = sum(values, Decimal("0")) / Decimal(len(values))
            by_soumatiere[soum_id].append((eleve_id, avg_val))
            if eleve_id == eleve.id:
                annual_moy_map[soum_id] = avg_val

        for soum_id, tuples in by_soumatiere.items():
            tuples.sort(key=lambda x: (-x[1], x[0]))
            last_val = None
            current_rank = 0
            for idx, (eleve_id, avg_val) in enumerate(tuples, start=1):
                if last_val is None or avg_val != last_val:
                    current_rank = idx
                    last_val = avg_val
                if eleve_id == eleve.id:
                    annual_rank_map[soum_id] = current_rank
                    break

    def _norm(text):
        return (
            (text or "")
            .strip()
            .lower()
            .replace("Ã©", "e")
            .replace("Ã¨", "e")
            .replace("Ãª", "e")
            .replace("Ã ", "a")
            .replace("Ã¢", "a")
            .replace("Ã®", "i")
            .replace("Ã¯", "i")
            .replace("Ã´", "o")
            .replace("Ã¹", "u")
            .replace("Ã§", "c")
        )

    def _group_code(label):
        n = _norm(label)
        if "lett" in n:
            return "LETTRES"
        if "scien" in n:
            return "SCIENCES"
        return "AUTRES"

    def _appreciation_from_moy(moy, *, is_conduite=False):
        if moy is None:
            return ""
        if is_conduite:
            if moy < Decimal("10"):
                return "Mauvaise"
            if moy <= Decimal("12"):
                return "Passable"
            if moy <= Decimal("15"):
                return "Bonne"
            return "Tres bonne"
        if moy < Decimal("5"):
            return "Tres faible"
        if moy < Decimal("8"):
            return "faible"
        if moy < Decimal("10"):
            return "insuffisant"
        if moy < Decimal("12"):
            return "Passable"
        if moy < Decimal("14"):
            return "Assez bien"
        if moy < Decimal("16"):
            return "Bien"
        if moy < Decimal("18"):
            return "Tres bien"
        return "Excellent"

    niveau_label = _norm(classe.niveau.libelle if getattr(classe, "niveau", None) else "")
    is_first_cycle = (
        niveau_label.startswith(("6", "5", "4", "3"))
        or "6e" in niveau_label
        or "5e" in niveau_label
        or "4e" in niveau_label
        or "3e" in niveau_label
    )
    is_third_trimester = (getattr(bulletin.periode, "ordre", 0) == 3) or ("3" in _norm(bulletin.periode.libelle))

    # Agregation par matiere
    mat_map = {}
    for m in moyennes_qs:
        matiere = m.soumatiere.matiere if m.soumatiere else None
        mat_id = matiere.id if matiere else f"SM-{m.soumatiere_id}"
        mat_label = matiere.libelle_matiere if matiere else (m.soumatiere.libelle_soumatiere if m.soumatiere else "Autres")
        regroup_label = (
            matiere.regroupement.libelle_regroupement
            if matiere and matiere.regroupement
            else (matiere.libelle_regroupement if matiere else "Autres")
        ) or "Autres"
        item = mat_map.setdefault(
            mat_id,
            {
                "matiere_id": matiere.id if matiere else None,
                "matiere": mat_label,
                "regroup_label": regroup_label,
                "coef": Decimal("0"),
                "moy_coef": Decimal("0"),
                "appreciation": "",
                "prof": "",
                "subs": [],
            },
        )
        item["coef"] += m.coefficient
        item["moy_coef"] += m.moy_coef
        if not item["appreciation"] and m.appreciation:
            item["appreciation"] = m.appreciation
        if not item["prof"] and m.professeur:
            item["prof"] = str(m.professeur)
        item["subs"].append(
            {
                "soumatiere_id": m.soumatiere_id,
                "soumatiere": m.soumatiere.libelle_soumatiere if m.soumatiere else "",
                "moy": m.moyenne_matiere,
                "coef": m.coefficient,
                "moy_coef": (m.moyenne_matiere * m.coefficient),
                "rang": ranks_map.get(m.soumatiere_id),
                "annual_moy": annual_moy_map.get(m.soumatiere_id),
                "annual_rang": annual_rank_map.get(m.soumatiere_id),
                "appreciation": _appreciation_from_moy(m.moyenne_matiere),
                "prof": str(m.professeur) if m.professeur else "",
            }
        )

    # Rangs trimestriels par matiere
    matiere_rank_map = {}
    matiere_annual_rank_map = {}
    for mat_id, item in mat_map.items():
        if not item["matiere_id"]:
            continue
        aggregated = (
            MoyenneEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=bulletin.annee_scolaire,
                periode=bulletin.periode,
                classe_de_cour=classe,
                soumatiere__matiere_id=item["matiere_id"],
                eleve_id__in=active_ids,
            )
            .values("eleve_id")
            .order_by("eleve_id")
        )
        tmp = {}
        for row in aggregated:
            tmp.setdefault(row["eleve_id"], {"coef": Decimal("0"), "moy_coef": Decimal("0")})
        for m in MoyenneEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=bulletin.annee_scolaire,
            periode=bulletin.periode,
            classe_de_cour=classe,
            soumatiere__matiere_id=item["matiere_id"],
            eleve_id__in=active_ids,
        ).values("eleve_id", "coefficient", "moy_coef"):
            tmp[m["eleve_id"]]["coef"] += m["coefficient"]
            tmp[m["eleve_id"]]["moy_coef"] += m["moy_coef"]
        ranked = []
        for eleve_id, vals in tmp.items():
            if vals["coef"] > 0:
                ranked.append((eleve_id, vals["moy_coef"] / vals["coef"]))
        ranked.sort(key=lambda x: (-x[1], x[0]))
        last_val = None
        current_rank = 0
        for idx, (eleve_id, avg_val) in enumerate(ranked, start=1):
            if last_val is None or avg_val != last_val:
                current_rank = idx
                last_val = avg_val
            if eleve_id == eleve.id:
                matiere_rank_map[item["matiere_id"]] = current_rank
                break

        # Rang annuel par matiere
        by_eleve = defaultdict(lambda: {"coef": Decimal("0"), "moy_coef": Decimal("0")})
        for sub in item["subs"]:
            sid = sub["soumatiere_id"]
            coef = sub["coef"]
            for (e_id, s_id), vals in annual_values.items():
                if s_id != sid or not vals:
                    continue
                avg_val = sum(vals, Decimal("0")) / Decimal(len(vals))
                by_eleve[e_id]["coef"] += coef
                by_eleve[e_id]["moy_coef"] += (avg_val * coef)
        annual_ranked = []
        for e_id, vals in by_eleve.items():
            if vals["coef"] > 0:
                annual_ranked.append((e_id, vals["moy_coef"] / vals["coef"]))
        annual_ranked.sort(key=lambda x: (-x[1], x[0]))
        last_val = None
        current_rank = 0
        for idx, (e_id, avg_val) in enumerate(annual_ranked, start=1):
            if last_val is None or avg_val != last_val:
                current_rank = idx
                last_val = avg_val
            if e_id == eleve.id:
                matiere_annual_rank_map[item["matiere_id"]] = current_rank
                break

    # Construction des lignes: une ligne par matiere, sous-lignes uniquement pour Francais (6e-3e)
    preferred_order = [
        "FranÃ§ais",
        "Anglais",
        "Espagnol",
        "Allemand",
        "Histoire-GÃ©ographie",
        "Philosophie",
        "MathÃ©matique",
        "MathÃ©matiques",
        "Physique-Chimie",
        "Sc. de la Vie et de la Terre",
        "Education Phys. et Sportive",
        "EDHC",
        "Arts Plastique",
        "Musique",
        "Arts Plastiques / Musique",
        "Autre Discipline 1",
        "Autre Discipline 2",
        "Conduite",
    ]
    pref_idx = {k.lower(): i for i, k in enumerate(preferred_order)}

    regrouped_rows = {"LETTRES": [], "SCIENCES": [], "AUTRES": []}
    total_coef = Decimal("0")
    total_moy_coef = Decimal("0")

    for item in mat_map.values():
        mat_moy = (item["moy_coef"] / item["coef"]) if item["coef"] > 0 else Decimal("0")
        annual_known = [s for s in item["subs"] if s.get("annual_moy") is not None]
        annual_coef = sum([s["coef"] for s in annual_known], Decimal("0"))
        annual_moy_coef = sum([(s["annual_moy"] * s["coef"]) for s in annual_known], Decimal("0"))
        annual_moy = (annual_moy_coef / annual_coef) if annual_coef > 0 else None

        show_subs = []
        is_fr = _norm(item["matiere"]) == "francais"
        wanted = {"composition francaise", "orthographe-grammaire", "expression orale"}
        trio_subs = []
        if is_fr and is_first_cycle:
            for sub in item["subs"]:
                if _norm(sub["soumatiere"]) in wanted:
                    show_subs.append(sub)
                    trio_subs.append(sub)
            trio_order = {"composition francaise": 0, "orthographe-grammaire": 1, "expression orale": 2}
            show_subs.sort(key=lambda s: trio_order.get(_norm(s.get("soumatiere")), 99))
            trio_subs = show_subs

        # Coefficient de la ligne matiere: sous-matiere principale (libelle identique a la matiere)
        main_sub = None
        for sub in item["subs"]:
            if _norm(sub.get("soumatiere")) == _norm(item.get("matiere")):
                main_sub = sub
                break
        if main_sub is None and item["subs"]:
            main_sub = item["subs"][0]

        is_conduite = _norm(item["matiere"]) == "conduite"

        if is_fr and is_first_cycle and trio_subs:
            row_coef = sum([s["coef"] for s in trio_subs], Decimal("0"))
            row_moy_coef = sum([s["moy_coef"] for s in trio_subs], Decimal("0"))
            row_moy = (row_moy_coef / row_coef) if row_coef > 0 else Decimal("0")
            row_annual_coef = sum(
                [s["coef"] for s in trio_subs if s.get("annual_moy") is not None],
                Decimal("0"),
            )
            row_annual_moy_coef = sum(
                [(s["annual_moy"] * s["coef"]) for s in trio_subs if s.get("annual_moy") is not None],
                Decimal("0"),
            )
            row_annual_moy = (row_annual_moy_coef / row_annual_coef) if row_annual_coef > 0 else None

            trio_ids = [s["soumatiere_id"] for s in trio_subs]
            trio_stats = defaultdict(lambda: {"coef": Decimal("0"), "moy_coef": Decimal("0")})
            trio_rows = MoyenneEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=bulletin.annee_scolaire,
                periode=bulletin.periode,
                classe_de_cour=classe,
                soumatiere_id__in=trio_ids,
                eleve_id__in=active_ids,
            ).values("eleve_id", "coefficient", "moy_coef")
            for tr in trio_rows:
                trio_stats[tr["eleve_id"]]["coef"] += tr["coefficient"]
                trio_stats[tr["eleve_id"]]["moy_coef"] += tr["moy_coef"]
            trio_ranked = []
            for e_id, vals in trio_stats.items():
                if vals["coef"] > 0:
                    trio_ranked.append((e_id, vals["moy_coef"] / vals["coef"]))
            trio_ranked.sort(key=lambda x: (-x[1], x[0]))
            row_rang = None
            last_val = None
            current_rank = 0
            for idx, (e_id, avg_val) in enumerate(trio_ranked, start=1):
                if last_val is None or avg_val != last_val:
                    current_rank = idx
                    last_val = avg_val
                if e_id == eleve.id:
                    row_rang = current_rank
                    break

            annual_stats = defaultdict(lambda: {"coef": Decimal("0"), "moy_coef": Decimal("0")})
            for s in trio_subs:
                sid = s["soumatiere_id"]
                coef = s["coef"]
                for (e_id, s_id), vals in annual_values.items():
                    if s_id != sid or not vals:
                        continue
                    avg_val = sum(vals, Decimal("0")) / Decimal(len(vals))
                    annual_stats[e_id]["coef"] += coef
                    annual_stats[e_id]["moy_coef"] += (avg_val * coef)
            annual_ranked = []
            for e_id, vals in annual_stats.items():
                if vals["coef"] > 0:
                    annual_ranked.append((e_id, vals["moy_coef"] / vals["coef"]))
            annual_ranked.sort(key=lambda x: (-x[1], x[0]))
            row_annual_rang = None
            last_val = None
            current_rank = 0
            for idx, (e_id, avg_val) in enumerate(annual_ranked, start=1):
                if last_val is None or avg_val != last_val:
                    current_rank = idx
                    last_val = avg_val
                if e_id == eleve.id:
                    row_annual_rang = current_rank
                    break

            row_appreciation = _appreciation_from_moy(row_moy, is_conduite=is_conduite)
            row_prof = trio_subs[0].get("prof") or item["prof"]
        elif main_sub is not None:
            row_moy = main_sub["moy"]
            row_coef = main_sub["coef"]
            row_moy_coef = main_sub["moy_coef"]
            row_rang = main_sub["rang"]
            row_annual_moy = main_sub.get("annual_moy")
            row_annual_rang = main_sub.get("annual_rang")
            row_appreciation = _appreciation_from_moy(main_sub["moy"], is_conduite=is_conduite)
            row_prof = main_sub.get("prof") or item["prof"]
        else:
            row_moy = mat_moy
            row_coef = item["coef"]
            row_moy_coef = item["moy_coef"]
            row_rang = matiere_rank_map.get(item["matiere_id"])
            row_annual_moy = annual_moy
            row_annual_rang = matiere_annual_rank_map.get(item["matiere_id"])
            row_appreciation = _appreciation_from_moy(mat_moy, is_conduite=is_conduite)
            row_prof = item["prof"]

        no_rank = is_conduite
        if no_rank:
            row_rang = None
            row_annual_rang = None
            row_prof = "Le Conseil"

        row = {
            "matiere_id": item["matiere_id"],
            "matiere": item["matiere"],
            "moy": row_moy,
            "coef": row_coef,
            "moy_coef": row_moy_coef,
            "rang": row_rang,
            "annual_moy": row_annual_moy,
            "annual_rang": row_annual_rang,
            "appreciation": row_appreciation,
            "prof": row_prof,
            "subs": show_subs,
            "no_rank": no_rank,
            "merge_prof": is_fr and len(show_subs) > 0,
            "prof_rowspan": 1 + len(show_subs),
        }
        code = _group_code(item["regroup_label"])
        regrouped_rows[code].append(row)
        total_coef += row["coef"]
        total_moy_coef += row["moy_coef"]

    for code in regrouped_rows:
        regrouped_rows[code].sort(
            key=lambda r: (pref_idx.get((r["matiere"] or "").lower(), 999), (r["matiere"] or "").lower())
        )

    regroupement_sections = []
    for code, label in [("LETTRES", "BILAN LETTRES"), ("SCIENCES", "BILAN SCIENCES"), ("AUTRES", "BILAN AUTRES")]:
        rows = regrouped_rows.get(code, [])
        bilan_coef = sum([r["coef"] for r in rows], Decimal("0"))
        bilan_moy_coef = sum([r["moy_coef"] for r in rows], Decimal("0"))
        bilan_moy = (bilan_moy_coef / bilan_coef) if bilan_coef > 0 else None

        annual_rows = [r for r in rows if r.get("annual_moy") is not None]
        bilan_annual_coef = sum([r["coef"] for r in annual_rows], Decimal("0"))
        bilan_annual_moy_coef = sum([(r["annual_moy"] * r["coef"]) for r in annual_rows], Decimal("0"))
        bilan_annual_moy = (bilan_annual_moy_coef / bilan_annual_coef) if bilan_annual_coef > 0 else None

        regroupement_sections.append(
            {
                "code": code,
                "bilan_label": label,
                "rows": rows,
                "bilan": {
                    "moy": bilan_moy,
                    "coef": bilan_coef,
                    "moy_coef": bilan_moy_coef,
                    "annual_moy": bilan_annual_moy,
                },
            }
        )

    class_bulletins = list(
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=bulletin.annee_scolaire,
            periode=bulletin.periode,
            classe_de_cour=classe,
            eleve_id__in=active_ids,
        ).order_by("-moy_generale", "eleve__nom")
    )
    effectif = len(class_bulletins)
    moyenne_classe = (
        sum([b.moy_generale for b in class_bulletins], Decimal("0")) / Decimal(effectif)
        if effectif
        else Decimal("0")
    )
    moyenne_min = min([b.moy_generale for b in class_bulletins], default=Decimal("0"))
    moyenne_max = max([b.moy_generale for b in class_bulletins], default=Decimal("0"))

    # Recap annuel: bulletins de l'eleve sur les periodes de l'annee
    recap = list(
        Bulletin.objects.filter(
            ecole=ecole,
            annee_scolaire=bulletin.annee_scolaire,
            classe_de_cour=classe,
            eleve=eleve,
        )
        .select_related("periode")
        .order_by("periode__ordre")
    )
    recap_total_coef = sum([total_coef for _ in recap], Decimal("0"))
    recap_total_moycoef = sum([(b.moy_generale * total_coef) for b in recap], Decimal("0"))
    moyenne_annuelle = (recap_total_moycoef / recap_total_coef) if recap_total_coef > 0 else Decimal("0")

    # Mentions / sanctions / appreciation du conseil
    moyenne_generale = bulletin.moy_generale or Decimal("0")
    conduite_moy = None
    for section in regroupement_sections:
        for row in section["rows"]:
            if _norm(row.get("matiere")) == "conduite":
                conduite_moy = row.get("moy")
                break
        if conduite_moy is not None:
            break

    distinction_felicitations = moyenne_generale >= Decimal("16")
    distinction_encouragement = (moyenne_generale >= Decimal("14")) and not distinction_felicitations
    distinction_honneur = (moyenne_generale >= Decimal("12")) and not (distinction_felicitations or distinction_encouragement)

    sanction_blame_travail = moyenne_generale < Decimal("5")
    sanction_avert_travail = (moyenne_generale < Decimal("8")) and not sanction_blame_travail
    sanction_blame_conduite = (conduite_moy is not None) and (conduite_moy < Decimal("7"))
    sanction_avert_conduite = (conduite_moy is not None) and (conduite_moy < Decimal("9")) and not sanction_blame_conduite

    if moyenne_generale >= Decimal("16"):
        appreciation_auto = "Travail excellent"
    elif moyenne_generale >= Decimal("14"):
        appreciation_auto = "Bon travail"
    elif moyenne_generale >= Decimal("12"):
        appreciation_auto = "Assez bon travail"
    elif moyenne_generale >= Decimal("10"):
        appreciation_auto = "Travail passable"
    elif moyenne_generale >= Decimal("8"):
        appreciation_auto = "Travail insuffisant"
    elif moyenne_generale >= Decimal("5"):
        appreciation_auto = "Travail faible"
    else:
        appreciation_auto = "Travail tres faible"

    conseil_appreciation = bulletin.appreciation_conseil or appreciation_auto
    professeur_principal = str(classe.prof_principal) if getattr(classe, "prof_principal", None) else ""

    hide_print_button = request.GET.get("hide_print") == "1"
    context = {
        "bulletin": bulletin,
        "ecole": ecole,
        "eleve": eleve,
        "classe": classe,
        "regroupement_sections": regroupement_sections,
        "is_third_trimester": is_third_trimester,
        "total_coef": total_coef,
        "total_moy_coef": total_moy_coef,
        "effectif": effectif,
        "moyenne_classe": moyenne_classe,
        "moyenne_min": moyenne_min,
        "moyenne_max": moyenne_max,
        "recap": recap,
        "moyenne_annuelle": moyenne_annuelle,
        "distinction_felicitations": distinction_felicitations,
        "distinction_encouragement": distinction_encouragement,
        "distinction_honneur": distinction_honneur,
        "sanction_avert_travail": sanction_avert_travail,
        "sanction_blame_travail": sanction_blame_travail,
        "sanction_avert_conduite": sanction_avert_conduite,
        "sanction_blame_conduite": sanction_blame_conduite,
        "conseil_appreciation": conseil_appreciation,
        "professeur_principal": professeur_principal,
        "hide_print_button": hide_print_button,
    }
    return render(request, "enseignements/bulletin_print.html", context)


@login_required
def canevas_rapport(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole active.")
        return redirect("ecoles:selectionner_ecole")

    classes_qs = (
        Classe.objects.filter(ecole=ecole, is_active=True)
        .select_related("annee_scolaire", "niveau")
        .order_by("libelle")
    )
    periodes_qs = Periode.objects.filter(ecole=ecole).order_by("ordre")

    annees_qs = AnneeScolaire.objects.order_by("-libelle")
    annee_active = annee_active_pour_ecole(ecole)

    annee_id = request.GET.get("annee_id") or (str(annee_active.id) if annee_active else "")
    periode_id = request.GET.get("periode_id") or ""
    generer = request.GET.get("generer") == "1"

    selected_annee = annees_qs.filter(pk=annee_id).first() if annee_id else None
    selected_periode = periodes_qs.filter(pk=periode_id).first() if periode_id else None

    stats = {
        "nb_classes": 0,
        "effectif_total": 0,
        "effectif_garcons": 0,
        "effectif_filles": 0,
        "effectif_classes": 0,
        "effectif_non_classes": 0,
        "nb_admis": 0,
        "nb_intermediaire": 0,
        "nb_insuffisant": 0,
        "pct_admis": 0,
        "pct_intermediaire": 0,
        "pct_insuffisant": 0,
        "moyenne_etablissement": Decimal("0"),
        "nb_absences": 0,
        "nb_conduites_faibles": 0,
        "nb_boursiers": 0,
        "nb_demi_boursiers": 0,
        "nb_non_boursiers": 0,
    }
    level_rows = []
    major_rows = []
    eleve_rows = []
    birth_year_rows = []
    personnel_discipline_rows = []
    admin_stats = {"femmes": 0, "hommes": 0, "total": 0}

    if generer:
        if not selected_annee or not selected_periode:
            messages.error(request, "S?lectionne une ann?e scolaire et une periode.")
            return redirect("enseignements:canevas_rapport")

        classes_annee = list(classes_qs.filter(annee_scolaire=selected_annee))
        classe_ids = [c.id for c in classes_annee]
        stats["nb_classes"] = len(classes_annee)

        eleves_qs = (
            eleves_actifs_qs(ecole=ecole, annee_scolaire=selected_annee)
            .filter(classe_id__in=classe_ids)
            .select_related("classe", "classe__niveau")
            .order_by("nom", "prenoms")
        )
        eleves = list(eleves_qs)
        eleve_ids = [e.id for e in eleves]

        bulletins_qs = (
            Bulletin.objects.filter(
                ecole=ecole,
                annee_scolaire=selected_annee,
                periode=selected_periode,
                classe_de_cour_id__in=classe_ids,
                eleve_id__in=eleve_ids,
            )
            .select_related("eleve", "classe_de_cour", "classe_de_cour__niveau")
            .order_by("classe_de_cour__libelle", "rang_general", "eleve__nom", "eleve__prenoms")
        )
        bulletins = list(bulletins_qs)

        stats["effectif_total"] = len(eleves)
        stats["effectif_garcons"] = sum(1 for e in eleves if e.sexe == "M")
        stats["effectif_filles"] = sum(1 for e in eleves if e.sexe == "F")
        stats["effectif_classes"] = len(bulletins)
        stats["effectif_non_classes"] = max(stats["effectif_total"] - stats["effectif_classes"], 0)

        stats["nb_admis"] = sum(1 for b in bulletins if (b.moy_generale or Decimal("0")) >= Decimal("10"))
        stats["nb_intermediaire"] = sum(
            1 for b in bulletins if Decimal("8.5") <= (b.moy_generale or Decimal("0")) < Decimal("10")
        )
        stats["nb_insuffisant"] = sum(1 for b in bulletins if (b.moy_generale or Decimal("0")) < Decimal("8.5"))

        denom = stats["effectif_classes"] or 1
        stats["pct_admis"] = round((stats["nb_admis"] * 100) / denom, 2)
        stats["pct_intermediaire"] = round((stats["nb_intermediaire"] * 100) / denom, 2)
        stats["pct_insuffisant"] = round((stats["nb_insuffisant"] * 100) / denom, 2)
        stats["moyenne_etablissement"] = (
            bulletins_qs.aggregate(v=Avg("moy_generale"))["v"] or Decimal("0")
        )

        stats["nb_absences"] = AbsenceEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=selected_annee,
            periode=selected_periode,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=eleve_ids,
        ).count()
        stats["nb_conduites_faibles"] = ConduiteEleve.objects.filter(
            ecole=ecole,
            annee_scolaire=selected_annee,
            periode=selected_periode,
            classe_de_cour_id__in=classe_ids,
            eleve_id__in=eleve_ids,
            note__lt=10,
        ).count()
        stats["nb_boursiers"] = sum(1 for e in eleves if e.regime == "BOURSIER")
        stats["nb_demi_boursiers"] = sum(1 for e in eleves if e.regime == "DEMI_BOURSIER")
        stats["nb_non_boursiers"] = sum(1 for e in eleves if e.regime == "NON_BOURSIER")

        level_map = {}
        for eleve in eleves:
            niveau = "-"
            if eleve.classe and eleve.classe.niveau:
                niveau = eleve.classe.niveau.libelle
            item = level_map.setdefault(
                niveau,
                {
                    "niveau": niveau,
                    "nb_classes": len([c for c in classes_annee if c.niveau and c.niveau.libelle == niveau]),
                    "g": 0,
                    "f": 0,
                    "t": 0,
                    "admis": 0,
                    "intermediaire": 0,
                    "insuffisant": 0,
                },
            )
            item["g"] += 1 if eleve.sexe == "M" else 0
            item["f"] += 1 if eleve.sexe == "F" else 0
            item["t"] += 1

        for bulletin in bulletins:
            niveau = "-"
            if bulletin.classe_de_cour and bulletin.classe_de_cour.niveau:
                niveau = bulletin.classe_de_cour.niveau.libelle
            item = level_map.setdefault(
                niveau,
                {
                    "niveau": niveau,
                    "nb_classes": len([c for c in classes_annee if c.niveau and c.niveau.libelle == niveau]),
                    "g": 0,
                    "f": 0,
                    "t": 0,
                    "admis": 0,
                    "intermediaire": 0,
                    "insuffisant": 0,
                },
            )
            moy = bulletin.moy_generale or Decimal("0")
            if moy >= Decimal("10"):
                item["admis"] += 1
            elif moy >= Decimal("8.5"):
                item["intermediaire"] += 1
            else:
                item["insuffisant"] += 1

        level_rows = sorted(level_map.values(), key=lambda r: r["niveau"])

        majors_map = {}
        for bulletin in bulletins:
            cid = bulletin.classe_de_cour_id
            if cid not in majors_map:
                majors_map[cid] = bulletin
        for classe in classes_annee:
            major = majors_map.get(classe.id)
            if not major:
                continue
            eleve = major.eleve
            major_rows.append(
                {
                    "classe": classe.libelle,
                    "matricule": eleve.matricule,
                    "nom_complet": f"{eleve.nom} {eleve.prenoms}",
                    "genre": eleve.get_sexe_display() if eleve.sexe else "-",
                    "moyenne": major.moy_generale,
                    "rang": major.rang_general or "-",
                }
            )

        for bulletin in bulletins:
            eleve = bulletin.eleve
            eleve_rows.append(
                {
                    "matricule": eleve.matricule,
                    "nom_complet": f"{eleve.nom} {eleve.prenoms}",
                    "age": eleve.date_naissance.strftime("%d/%m/%Y") if eleve.date_naissance else "-",
                    "genre": eleve.get_sexe_display() if eleve.sexe else "-",
                    "nationalite": eleve.nationalite or "-",
                    "statut": eleve.get_statut_display() if eleve.statut else "-",
                    "lv2": eleve.lv2 or "-",
                    "moyenne": bulletin.moy_generale,
                    "rang": bulletin.rang_general or "-",
                    "classe": bulletin.classe_de_cour.libelle if bulletin.classe_de_cour else "-",
                }
            )

        year_map = {}
        for eleve in eleves:
            if not eleve.date_naissance:
                continue
            y = eleve.date_naissance.year
            item = year_map.setdefault(y, {"annee": y, "g": 0, "f": 0, "t": 0})
            item["g"] += 1 if eleve.sexe == "M" else 0
            item["f"] += 1 if eleve.sexe == "F" else 0
            item["t"] += 1
        birth_year_rows = [year_map[k] for k in sorted(year_map.keys())]

        personnels_admin = list(
            PersonnelAdministratif.objects.filter(ecole=ecole, actif=True)
        )
        admin_stats = {
            "femmes": sum(1 for p in personnels_admin if (p.sexe_en_texte or "").lower().startswith("f")),
            "hommes": sum(1 for p in personnels_admin if (p.sexe_en_texte or "").lower().startswith("m")),
            "total": len(personnels_admin),
        }

        enseignants = list(Enseignant.objects.filter(ecole=ecole).select_related("matiere"))
        discipline_map = {}
        for ens in enseignants:
            discipline = "-"
            if ens.matiere and ens.matiere.libelle_matiere:
                discipline = ens.matiere.libelle_matiere
            elif ens.libelle_matiere:
                discipline = ens.libelle_matiere
            item = discipline_map.setdefault(discipline, {"discipline": discipline, "hommes": 0, "femmes": 0, "total": 0})
            sexe = (ens.sexe_ens or "").strip().lower()
            if sexe.startswith("f"):
                item["femmes"] += 1
            else:
                item["hommes"] += 1
            item["total"] += 1
        personnel_discipline_rows = sorted(discipline_map.values(), key=lambda r: r["discipline"])

    return render(
        request,
        "enseignements/canevas_rapport.html",
        {
            "ecole_courante": ecole,
            "annees": annees_qs,
            "periodes": periodes_qs,
            "selected_annee": selected_annee,
            "selected_periode": selected_periode,
            "generated": generer and selected_annee and selected_periode,
            "stats": stats,
            "level_rows": level_rows,
            "major_rows": major_rows,
            "eleve_rows": eleve_rows,
            "birth_year_rows": birth_year_rows,
            "admin_stats": admin_stats,
            "personnel_discipline_rows": personnel_discipline_rows,
        },
    )

