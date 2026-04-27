from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import ProtectedError
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.contrib import messages
from django.db.models import Count, Q, Value
from django.db.models.functions import Concat
from django.http import HttpResponse
from django.utils import timezone

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm

from smart_educka.utils import get_annee_active
from classes.models import AnneeScolaire, Classe, Niveau
from paiements.models import Paiement  # Ã©lÃ¨ve actif = au moins 1 paiement sur l'annÃ©e active

from .models import Eleve, LienParental, Localite, Nationalite, Origine
from .forms import (
    EleveForm,
    LienParentalForm,
    LocaliteForm,
    NationaliteForm,
    OrigineForm,
)


# -------------------------------------------------
# PERMISSIONS
# -------------------------------------------------
def _require_eleves_permission(request):
    profile = getattr(request, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True

    membership = getattr(request, "membership", None)
    if not membership or not membership.peut_gerer_eleves:
        raise PermissionDenied
    return True


def _require_parametrage_permission(request):
    profile = getattr(request, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True

    membership = getattr(request, "membership", None)
    if not membership or not membership.peut_gerer_ecole:
        raise PermissionDenied
    return True


# -------------------------------------------------
# LISTE ELEVES
# -------------------------------------------------
@login_required
def eleve_list(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    q = (request.GET.get("q") or "").strip()
    niveau_id = (request.GET.get("niveau") or "").strip()
    classe_id = (request.GET.get("classe") or "").strip()
    niveaux = (
        Niveau.objects.filter(classes__ecole=ecole)
        .distinct()
        .order_by("libelle")
    )
    classes_qs = (
        Classe.objects.filter(ecole=ecole)
        .select_related("niveau")
        .order_by("niveau__libelle", "libelle")
    )
    classes_options = [
        {
            "id": classe.id,
            "libelle": classe.libelle,
            "niveau_id": classe.niveau_id,
        }
        for classe in classes_qs
    ]
    filtered_classes = classes_qs
    if niveau_id:
        filtered_classes = filtered_classes.filter(niveau_id=niveau_id)

    eleves_qs = (
        Eleve.objects.filter(ecole=ecole)
        .annotate(
            nom_prenoms=Concat("nom", Value(" "), "prenoms"),
        )
        .order_by("nom", "prenoms")
    )

    if q:
        eleves_qs = eleves_qs.filter(
            Q(matricule__icontains=q) |
            Q(nom__icontains=q) |
            Q(prenoms__icontains=q) |
            Q(nom_prenoms__icontains=q)
        )
    if niveau_id:
        eleves_qs = eleves_qs.filter(classe__niveau_id=niveau_id)
    if classe_id:
        eleves_qs = eleves_qs.filter(classe_id=classe_id)

    total_filtre = eleves_qs.count()
    paginator = Paginator(eleves_qs, 50)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "page_obj": page_obj,
        "eleves": page_obj,
        "ecole_active": ecole,
        "total_filtre": total_filtre,
        "q": q,
        "niveau_id": niveau_id,
        "classe_id": classe_id,
        "niveaux": niveaux,
        "classes": filtered_classes,
        "classes_options": classes_options,
    }

    if request.GET.get("partial") == "1":
        return render(request, "students/_eleve_list_content.html", context)

    return render(request, "students/eleve_list.html", context)


# -------------------------------------------------
# CREATE / UPDATE / DELETE
# -------------------------------------------------
@login_required
def eleve_create(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    if request.method == "POST":
        form = EleveForm(request.POST, request.FILES, ecole=request.ecole)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = request.ecole
            obj.save()
            messages.success(request, "Ã‰lÃ¨ve ajoutÃ© avec succÃ¨s.")
            return redirect("students:eleve_list")
    else:
        form = EleveForm(ecole=request.ecole)

    return render(request, "students/eleve_form.html", {"form": form})


@login_required
def eleve_detail(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    eleve = get_object_or_404(
        Eleve.objects.select_related("classe", "classe__niveau", "classe__annee_scolaire"),
        pk=pk,
        ecole=ecole,
    )

    age = None
    if eleve.date_naissance:
        today = timezone.localdate()
        age = today.year - eleve.date_naissance.year - (
            (today.month, today.day) < (eleve.date_naissance.month, eleve.date_naissance.day)
        )

    return render(
        request,
        "students/eleve_detail.html",
        {
            "eleve": eleve,
            "ecole_active": ecole,
            "annee_active": get_annee_active(ecole),
            "age": age,
        },
    )


@login_required
def eleve_update(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    eleve = get_object_or_404(Eleve, pk=pk, ecole=ecole)

    if request.method == "POST":
        form = EleveForm(request.POST, request.FILES, instance=eleve, ecole=request.ecole)
        if form.is_valid():
            form.save()
            messages.success(request, "Ã‰lÃ¨ve modifiÃ© avec succÃ¨s.")
            return redirect("students:eleve_list")
    else:
        form = EleveForm(instance=eleve, ecole=request.ecole)

    return render(request, "students/eleve_form.html", {"form": form})


@login_required
def eleve_delete(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    eleve = get_object_or_404(Eleve, pk=pk, ecole=ecole)

    if request.method == "POST":
        eleve.delete()
        messages.success(request, "Ã‰lÃ¨ve supprimÃ© avec succÃ¨s.")
        return redirect("students:eleve_list")

    return render(request, "students/eleve_confirm_delete.html", {"eleve": Eleve})


# -------------------------------------------------
# PARAMETRAGE REFERENTIELS
# -------------------------------------------------
@login_required
def origine_list(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    items = Origine.objects.filter(ecole=request.ecole).order_by("libelle")
    return render(
        request,
        "students/referentiel_list.html",
        {
            "title": "Origines",
            "subtitle": "Liste par ecole active",
            "items": items,
            "add_url_name": "students:origine_create",
            "edit_url_name": "students:origine_update",
            "delete_url_name": "students:origine_delete",
            "empty_message": "Aucune origine enregistree",
        },
    )


@login_required
def origine_create(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    if request.method == "POST":
        form = OrigineForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = request.ecole
            obj.save()
            messages.success(request, "Origine ajout?e.")
            return redirect("students:origine_list")
    else:
        form = OrigineForm()

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Ajouter une origine", "form": form, "retour_url": "students:origine_list"},
    )


@login_required
def origine_update(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    item = get_object_or_404(Origine, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        form = OrigineForm(request.POST, instance=item)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.ecole = request.ecole
            updated.save()
            messages.success(request, "Origine mise ? jour.")
            return redirect("students:origine_list")
    else:
        form = OrigineForm(instance=item)

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Modifier une origine", "form": form, "retour_url": "students:origine_list"},
    )


@login_required
def origine_delete(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    item = get_object_or_404(Origine, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            item.delete()
            messages.success(request, "Origine supprim?e.")
        except ProtectedError:
            messages.error(request, "Suppression impossible: origine utilisee.")
        return redirect("students:origine_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": item, "retour_url": "students:origine_list"},
    )


@login_required
def localite_list(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    items = Localite.objects.filter(ecole=request.ecole).order_by("libelle")
    return render(
        request,
        "students/referentiel_list.html",
        {
            "title": "Localites",
            "subtitle": "Liste par ecole active",
            "items": items,
            "add_url_name": "students:localite_create",
            "edit_url_name": "students:localite_update",
            "delete_url_name": "students:localite_delete",
            "empty_message": "Aucune localite enregistree",
        },
    )


@login_required
def localite_create(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    if request.method == "POST":
        form = LocaliteForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = request.ecole
            obj.save()
            messages.success(request, "Localite ajout?e.")
            return redirect("students:localite_list")
    else:
        form = LocaliteForm()

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Ajouter une localite", "form": form, "retour_url": "students:localite_list"},
    )


@login_required
def localite_update(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    item = get_object_or_404(Localite, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        form = LocaliteForm(request.POST, instance=item)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.ecole = request.ecole
            updated.save()
            messages.success(request, "Localite mise ? jour.")
            return redirect("students:localite_list")
    else:
        form = LocaliteForm(instance=item)

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Modifier une localite", "form": form, "retour_url": "students:localite_list"},
    )


@login_required
def localite_delete(request, pk):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    item = get_object_or_404(Localite, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            item.delete()
            messages.success(request, "Localite supprim?e.")
        except ProtectedError:
            messages.error(request, "Suppression impossible: localite utilisee.")
        return redirect("students:localite_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": item, "retour_url": "students:localite_list"},
    )


@login_required
def nationalite_list(request):
    _require_parametrage_permission(request)
    items = Nationalite.objects.order_by("libelle")
    return render(
        request,
        "students/referentiel_list.html",
        {
            "title": "Nationalites",
            "subtitle": "Liste globale partagee par tous les utilisateurs",
            "items": items,
            "add_url_name": "students:nationalite_create",
            "edit_url_name": "students:nationalite_update",
            "delete_url_name": "students:nationalite_delete",
            "empty_message": "Aucune nationalite enregistree",
        },
    )


@login_required
def nationalite_create(request):
    _require_parametrage_permission(request)

    if request.method == "POST":
        form = NationaliteForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Nationalite ajout?e.")
            return redirect("students:nationalite_list")
    else:
        form = NationaliteForm()

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Ajouter une nationalite", "form": form, "retour_url": "students:nationalite_list"},
    )


@login_required
def nationalite_update(request, pk):
    _require_parametrage_permission(request)
    item = get_object_or_404(Nationalite, pk=pk)

    if request.method == "POST":
        form = NationaliteForm(request.POST, instance=item)
        if form.is_valid():
            form.save()
            messages.success(request, "Nationalite mise ? jour.")
            return redirect("students:nationalite_list")
    else:
        form = NationaliteForm(instance=item)

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Modifier une nationalite", "form": form, "retour_url": "students:nationalite_list"},
    )


@login_required
def nationalite_delete(request, pk):
    _require_parametrage_permission(request)
    item = get_object_or_404(Nationalite, pk=pk)

    if request.method == "POST":
        try:
            item.delete()
            messages.success(request, "Nationalite supprim?e.")
        except ProtectedError:
            messages.error(request, "Suppression impossible: nationalite utilisee.")
        return redirect("students:nationalite_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": item, "retour_url": "students:nationalite_list"},
    )


@login_required
def lien_parental_list(request):
    _require_parametrage_permission(request)
    items = LienParental.objects.order_by("libelle")
    return render(
        request,
        "students/referentiel_list.html",
        {
            "title": "Liens parentaux",
            "subtitle": "Liste globale partagee par tous les utilisateurs",
            "items": items,
            "add_url_name": "students:lien_parental_create",
            "edit_url_name": "students:lien_parental_update",
            "delete_url_name": "students:lien_parental_delete",
            "empty_message": "Aucun lien parental enregistre",
        },
    )


@login_required
def lien_parental_create(request):
    _require_parametrage_permission(request)

    if request.method == "POST":
        form = LienParentalForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Lien parental ajout?.")
            return redirect("students:lien_parental_list")
    else:
        form = LienParentalForm()

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Ajouter un lien parental", "form": form, "retour_url": "students:lien_parental_list"},
    )


@login_required
def lien_parental_update(request, pk):
    _require_parametrage_permission(request)
    item = get_object_or_404(LienParental, pk=pk)

    if request.method == "POST":
        form = LienParentalForm(request.POST, instance=item)
        if form.is_valid():
            form.save()
            messages.success(request, "Lien parental mis a jour.")
            return redirect("students:lien_parental_list")
    else:
        form = LienParentalForm(instance=item)

    return render(
        request,
        "students/referentiel_form.html",
        {"title": "Modifier un lien parental", "form": form, "retour_url": "students:lien_parental_list"},
    )


@login_required
def lien_parental_delete(request, pk):
    _require_parametrage_permission(request)
    item = get_object_or_404(LienParental, pk=pk)

    if request.method == "POST":
        try:
            item.delete()
            messages.success(request, "Lien parental supprim?.")
        except ProtectedError:
            messages.error(request, "Suppression impossible: lien parental utilise.")
        return redirect("students:lien_parental_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": item, "retour_url": "students:lien_parental_list"},
    )


# -------------------------------------------------
# STATS / EFFECTIFS / FILTRES
# -------------------------------------------------
@login_required
def eleves_stats(request):
    """
    Pages de listes eleves par criteres.
    Filtres principaux demandes: classe, niveau, annee.
    """
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    annee_active = get_annee_active(ecole)

    vue = (request.GET.get("vue") or "liste").strip().lower()
    classe_id = (request.GET.get("classe") or "").strip()
    niveau_id = (request.GET.get("niveau") or "").strip()
    annee_id = (request.GET.get("annee") or "").strip()
    statut = (request.GET.get("statut") or "").strip()
    localite = (request.GET.get("localite") or "").strip()
    lv2 = (request.GET.get("lv2") or "").strip()
    date_debut = (request.GET.get("date_debut") or "").strip()
    date_fin = (request.GET.get("date_fin") or "").strip()
    print_mode = request.GET.get("print") == "1"

    classes_all = Classe.objects.filter(ecole=ecole).select_related("niveau", "annee_scolaire")
    annees = AnneeScolaire.objects.order_by("-libelle")
    niveaux = (
        Niveau.objects.filter(classes__ecole=ecole)
        .distinct()
        .order_by("libelle")
    )

    if annee_id:
        niveaux = niveaux.filter(classes__annee_scolaire_id=annee_id)

    classes_options = [
        {
            "id": str(classe.id),
            "annee_id": str(classe.annee_scolaire_id or ""),
            "niveau_id": str(classe.niveau_id or ""),
            "label": f"{classe.annee_scolaire.libelle} - {classe.niveau.libelle} - {classe.libelle}",
        }
        for classe in classes_all.order_by("annee_scolaire__libelle", "niveau__libelle", "libelle")
    ]

    classes = classes_all
    if annee_id:
        classes = classes.filter(annee_scolaire_id=annee_id)
    if niveau_id:
        classes = classes.filter(niveau_id=niveau_id)
    classes = classes.order_by("niveau__libelle", "libelle")

    localites = (
        Eleve.objects.filter(ecole=ecole)
        .exclude(localite__isnull=True)
        .exclude(localite="")
        .values_list("localite", flat=True)
        .distinct()
        .order_by("localite")
    )

    qs = Eleve.objects.filter(ecole=ecole).select_related(
        "classe",
        "classe__niveau",
        "classe__annee_scolaire",
    )

    # Actifs uniquement: au moins 1 paiement sur l'annee filtree
    # (ou annee active si aucun filtre annee).
    annee_ref_id = annee_id or (str(annee_active.id) if annee_active else "")
    paiements_qs = Paiement.objects.filter(ecole=ecole)
    if annee_ref_id:
        paiements_qs = paiements_qs.filter(annee_scolaire_id=annee_ref_id)
    if vue == "inscription_periode":
        if date_debut:
            paiements_qs = paiements_qs.filter(date_paiement__gte=date_debut)
        if date_fin:
            paiements_qs = paiements_qs.filter(date_paiement__lte=date_fin)
    eleves_actifs_ids = paiements_qs.values_list("eleve_id", flat=True).distinct()
    qs = qs.filter(id__in=eleves_actifs_ids)

    if annee_id:
        qs = qs.filter(classe__annee_scolaire_id=annee_id)
    if niveau_id:
        qs = qs.filter(classe__niveau_id=niveau_id)
    if classe_id:
        qs = qs.filter(classe_id=classe_id)

    if vue == "filles":
        qs = qs.filter(sexe="F")
    elif vue == "garcons":
        qs = qs.filter(sexe="M")
    elif vue == "statut":
        if statut:
            qs = qs.filter(statut=statut)
        else:
            qs = qs.exclude(statut__isnull=True).exclude(statut="")
    elif vue == "lv2":
        if lv2:
            qs = qs.filter(lv2=lv2)
        else:
            qs = qs.exclude(lv2__isnull=True).exclude(lv2="")
    elif vue == "localite":
        if localite:
            qs = qs.filter(localite=localite)
        else:
            qs = qs.exclude(localite__isnull=True).exclude(localite="")

    order_map = {
        "lv2": ("lv2", "nom", "prenoms"),
        "statut": ("statut", "nom", "prenoms"),
        "localite": ("localite", "nom", "prenoms"),
    }
    ordered_qs = qs.order_by(*order_map.get(vue, ("nom", "prenoms")))

    total_filtre = ordered_qs.count()
    effectif_filles = ordered_qs.filter(sexe="F").count()
    effectif_garcons = ordered_qs.filter(sexe="M").count()

    page_obj = None
    eleves = ordered_qs
    if not print_mode:
        paginator = Paginator(ordered_qs, 20)
        page_number = request.GET.get("page")
        page_obj = paginator.get_page(page_number)
        eleves = page_obj

    recap_niveau = (
        ordered_qs.filter(classe__isnull=False)
        .values("classe__niveau__libelle")
        .annotate(
            total=Count("id"),
            filles=Count("id", filter=Q(sexe="F")),
            garcons=Count("id", filter=Q(sexe="M")),
        )
        .order_by("classe__niveau__libelle")
    )
    recap_classe = (
        ordered_qs.filter(classe__isnull=False)
        .values("classe__niveau__libelle", "classe__libelle")
        .annotate(
            total=Count("id"),
            filles=Count("id", filter=Q(sexe="F")),
            garcons=Count("id", filter=Q(sexe="M")),
        )
        .order_by("classe__niveau__libelle", "classe__libelle")
    )

    vue_labels = {
        "liste": "Liste des eleves",
        "recap": "Recap des effectifs",
        "lv2": "eleves par LV2",
        "statut": "eleves par statut",
        "filles": "Liste des filles",
        "garcons": "Liste des garcons",
        "localite": "Effectif par localite",
        "inscription_periode": "Inscription par periode",
    }
    vue_label = vue_labels.get(vue, "Liste des eleves")

    selected_classe = classes_all.filter(id=classe_id).first() if classe_id else None
    selected_niveau = niveaux.filter(id=niveau_id).first() if niveau_id else None
    selected_annee = annees.filter(id=annee_id).first() if annee_id else annee_active

    return render(
        request,
        "students/eleves_stats.html",
        {
            "annee_active": annee_active,
            "vue": vue,
            "vue_label": vue_label,
            "print_mode": print_mode,
            "annees": annees,
            "niveaux": niveaux,
            "classes": classes,
            "classes_options": classes_options,
            "localites": localites,
            "annee_id": annee_id,
            "niveau_id": niveau_id,
            "classe_id": classe_id,
            "statut": statut,
            "localite": localite,
            "lv2": lv2,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "selected_classe": selected_classe,
            "selected_niveau": selected_niveau,
            "selected_annee": selected_annee,
            "page_obj": page_obj,
            "eleves": eleves,
            "total_filtre": total_filtre,
            "effectif_total": total_filtre,
            "effectif_filles": effectif_filles,
            "effectif_garcons": effectif_garcons,
            "statut_choices": Eleve.STATUT_CHOICES,
            "lv2_choices": ["Allemand", "Espagnol"],
            "recap_niveau": recap_niveau,
            "recap_classe": recap_classe,
        },
    )


# -------------------------------------------------
# EXPORT PDF (memes filtres)
# -------------------------------------------------
@login_required
def eleves_stats_pdf(request):
    if not getattr(request, "ecole", None):
        return redirect("ecoles:selectionner_ecole")

    _require_eleves_permission(request)

    ecole = request.ecole
    annee_active = get_annee_active(ecole)
    vue = (request.GET.get("vue") or "liste").strip().lower()
    classe_id = (request.GET.get("classe") or "").strip()
    niveau_id = (request.GET.get("niveau") or "").strip()
    annee_id = (request.GET.get("annee") or "").strip()
    statut = (request.GET.get("statut") or "").strip()
    localite = (request.GET.get("localite") or "").strip()
    lv2 = (request.GET.get("lv2") or "").strip()
    date_debut = (request.GET.get("date_debut") or "").strip()
    date_fin = (request.GET.get("date_fin") or "").strip()

    qs = Eleve.objects.filter(ecole=ecole).select_related(
        "classe",
        "classe__niveau",
        "classe__annee_scolaire",
    )

    # Actifs uniquement: au moins 1 paiement sur l'annee filtree
    # (ou annee active si aucun filtre annee).
    annee_ref_id = annee_id or (str(annee_active.id) if annee_active else "")
    paiements_qs = Paiement.objects.filter(ecole=ecole)
    if annee_ref_id:
        paiements_qs = paiements_qs.filter(annee_scolaire_id=annee_ref_id)
    if vue == "inscription_periode":
        if date_debut:
            paiements_qs = paiements_qs.filter(date_paiement__gte=date_debut)
        if date_fin:
            paiements_qs = paiements_qs.filter(date_paiement__lte=date_fin)
    eleves_actifs_ids = paiements_qs.values_list("eleve_id", flat=True).distinct()
    qs = qs.filter(id__in=eleves_actifs_ids)

    if annee_id:
        qs = qs.filter(classe__annee_scolaire_id=annee_id)
    if niveau_id:
        qs = qs.filter(classe__niveau_id=niveau_id)
    if classe_id:
        qs = qs.filter(classe_id=classe_id)

    if vue == "filles":
        qs = qs.filter(sexe="F")
    elif vue == "garcons":
        qs = qs.filter(sexe="M")
    elif vue == "statut":
        if statut:
            qs = qs.filter(statut=statut)
        else:
            qs = qs.exclude(statut__isnull=True).exclude(statut="")
    elif vue == "lv2":
        if lv2:
            qs = qs.filter(lv2=lv2)
        else:
            qs = qs.exclude(lv2__isnull=True).exclude(lv2="")
    elif vue == "localite":
        if localite:
            qs = qs.filter(localite=localite)
        else:
            qs = qs.exclude(localite__isnull=True).exclude(localite="")

    qs = qs.order_by("nom", "prenoms")

    vue_labels = {
        "liste": "Liste des eleves",
        "recap": "Recap des effectifs",
        "lv2": "eleves par LV2",
        "statut": "eleves par statut",
        "filles": "Liste des filles",
        "garcons": "Liste des garcons",
        "localite": "Effectif par localite",
        "inscription_periode": "Inscription par periode",
    }
    vue_label = vue_labels.get(vue, "Liste des eleves")

    selected_annee = AnneeScolaire.objects.filter(id=annee_id).first() if annee_id else annee_active

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="liste_eleves.pdf"'

    p = canvas.Canvas(response, pagesize=A4)
    width, height = A4
    y = height - 2 * cm

    p.setFont("Helvetica-Bold", 13)
    p.drawString(2 * cm, y, f"{vue_label} - {ecole.nom_ecole}")
    y -= 0.6 * cm

    p.setFont("Helvetica", 10)
    annee_txt = selected_annee.libelle if selected_annee else "Toutes"
    p.drawString(2 * cm, y, f"Ann?e : {annee_txt}")
    y -= 0.5 * cm
    p.drawString(2 * cm, y, f"Total : {qs.count()}    Date : {timezone.now().strftime('%d/%m/%Y %H:%M')}")
    y -= 0.9 * cm

    p.setFont("Helvetica-Bold", 10)
    p.drawString(1.2 * cm, y, "Matricule")
    p.drawString(4.5 * cm, y, "Nom & Prenoms")
    p.drawString(11.5 * cm, y, "Classe")
    p.drawString(16.0 * cm, y, "Niveau")
    y -= 0.6 * cm

    p.setFont("Helvetica", 9)

    for e in qs:
        if y < 2.7 * cm:
            p.showPage()
            y = height - 2 * cm
            p.setFont("Helvetica-Bold", 10)
            p.drawString(1.2 * cm, y, "Matricule")
            p.drawString(4.5 * cm, y, "Nom & Prenoms")
            p.drawString(11.5 * cm, y, "Classe")
            p.drawString(16.0 * cm, y, "Niveau")
            y -= 0.6 * cm
            p.setFont("Helvetica", 9)

        classe = e.classe.libelle if e.classe else "-"
        niveau = e.classe.niveau.libelle if e.classe and e.classe.niveau else "-"
        p.drawString(1.2 * cm, y, (e.matricule or "")[:16])
        p.drawString(4.5 * cm, y, f"{e.nom} {e.prenoms}"[:40])
        p.drawString(11.5 * cm, y, classe[:20])
        p.drawString(16.0 * cm, y, niveau[:14])
        y -= 0.45 * cm

    y -= 1.0 * cm
    if y < 3.5 * cm:
        p.showPage()
        y = height - 3 * cm

    p.setFont("Helvetica-Bold", 10)
    p.drawRightString(width - 2 * cm, y, "La Direction")
    y -= 2.0 * cm
    p.setFont("Helvetica", 9)
    p.drawRightString(width - 2 * cm, y, "Signature & cachet")

    p.showPage()
    p.save()
    return response
