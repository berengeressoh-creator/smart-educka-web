from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Classe, AnneeScolaire, EcoleAnneeScolaire, Niveau, Groupe, SalleDeCours, Periode
from .forms import ClasseForm, AnneeScolaireForm, NiveauForm, GroupeForm, SalleDeCoursForm, PeriodeForm
from .utils import annee_active_pour_ecole
from students.models import Eleve
from paiements.models import Paiement
from enseignements.models import Cours, Enseignant, FaireCourEns

# -------------------------------------------------
# PERMISSIONS
# -------------------------------------------------
def _require_classes_permission(request):
    profile = getattr(request, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True

    membership = getattr(request, "membership", None)
    if not membership:
        raise PermissionDenied

    # Si tu as peut_gerer_classes, on l'utilise
    if hasattr(membership, "peut_gerer_classes"):
        if not membership.peut_gerer_classes:
            raise PermissionDenied
    else:
        # fallback
        if not (membership.peut_gerer_ecole or membership.peut_gerer_eleves):
            raise PermissionDenied

    return True


def _require_parametrage_permission(request):
    """
    Droit nÃ©cessaire pour gÃ©rer les rÃ©fÃ©rentiels (annÃ©e, niveau, groupe).
    """
    profile = getattr(request, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True

    membership = getattr(request, "membership", None)
    if not membership or not membership.peut_gerer_ecole:
        raise PermissionDenied

    return True


def _require_ecole(request):
    if not getattr(request, "ecole", None):
        return False
    return True


# -------------------------------------------------
# CLASSES
# -------------------------------------------------
@login_required
def classe_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    annee_active = annee_active_pour_ecole(request.ecole)
    classes = (
        Classe.objects.filter(ecole=request.ecole, annee_scolaire=annee_active)
        .select_related("niveau", "annee_scolaire")
        .annotate(effectif=Count("eleve", distinct=True))
        .order_by("libelle")
        if annee_active
        else Classe.objects.none()
    )
    return render(
        request,
        "classes/classe_list.html",
        {"classes": classes, "annee_active": annee_active},
    )

@login_required
def classe_create(request):
    ecole = request.ecole  # ton middleware met request.ecole

    # âœ… optionnel mais recommandÃ© : forcer une AnnÃ©e Scolaire
    annee_active = annee_active_pour_ecole(ecole)
    if not annee_active:
        messages.error(request, "Aucune annÃ©e scolaire active pour cette Ã©cole. Active une annÃ©e avant de crÃ©er une classe.")
        return redirect("classes:annee_list")

    if request.method == "POST":
        form = ClasseForm(request.POST, ecole=ecole)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            request.session["last_classe_cycle"] = obj.cycle
            request.session["last_classe_capacite_max"] = obj.capacite_max
            messages.success(request, "Classe crÃ©Ã©e.")
            return redirect("classes:classe_create")
        messages.error(request, "Veuillez corriger les erreurs du formulaire.")
    else:
        initial = {}
        if request.session.get("last_classe_cycle"):
            initial["cycle"] = request.session.get("last_classe_cycle")
        if request.session.get("last_classe_capacite_max") is not None:
            initial["capacite_max"] = request.session.get("last_classe_capacite_max")
        form = ClasseForm(ecole=ecole, initial=initial)

        # âœ… prÃ©-sÃ©lectionner l'AnnÃ©e Scolaire dans le formulaire (si le champ existe)
        if "annee_scolaire" in form.fields and annee_active:
            form.fields["annee_scolaire"].initial = annee_active.id

    classes = (
        Classe.objects.filter(ecole=ecole)
        .select_related("niveau", "annee_scolaire")
        .order_by("libelle")
    )
    return render(
        request,
        "classes/classe_form.html",
        {"form": form, "mode": "create", "classes": classes},
    )


@login_required
def classe_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_classes_permission(request)
    ecole = request.ecole
    classe = get_object_or_404(Classe, pk=pk, ecole=ecole)

    if request.method == "POST":
        form = ClasseForm(request.POST, instance=classe, ecole=ecole)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            messages.success(request, "Classe mise ? jour.")
            return redirect("classes:classe_update", pk=classe.pk)
    else:
        form = ClasseForm(instance=classe, ecole=ecole)

    classes = (
        Classe.objects.filter(ecole=ecole)
        .select_related("niveau", "annee_scolaire")
        .order_by("libelle")
    )
    return render(
        request,
        "classes/classe_form.html",
        {"form": form, "mode": "edit", "classes": classes, "classe_courante_id": classe.id},
    )


@login_required
def classe_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_classes_permission(request)
    classe = get_object_or_404(Classe, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            classe.delete()
            messages.success(request, "Classe supprimÃ©e.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : cette classe est liÃ©e Ã  des donnÃ©es.")
        return redirect("classes:classe_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": classe, "type_objet": "Classe", "retour_url": "classes:classe_list"},
    )


@login_required
def classe_ajouter_eleve_prof(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_classes_permission(request)
    ecole = request.ecole
    classe = get_object_or_404(
        Classe.objects.select_related("niveau", "annee_scolaire", "groupe", "salle"),
        pk=pk,
        ecole=ecole,
    )

    affectations_qs = FaireCourEns.objects.filter(classe_de_cour=classe).select_related("enseignant", "matiere", "enseignant__matiere")
    cours_qs = Cours.objects.filter(classe_de_cour=classe, enseignant__isnull=False).select_related("enseignant", "matiere", "enseignant__matiere")
    eleves_classe_qs = (
        Eleve.objects.filter(
            ecole=ecole,
            classe=classe,
            paiements__ecole=ecole,
            paiements__annee_scolaire=classe.annee_scolaire,
        )
        .distinct()
        .order_by("nom", "prenoms")
    )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "remove_eleve":
            ids = request.POST.getlist("eleve_ids_remove")
            updated = Eleve.objects.filter(ecole=ecole, classe=classe, id__in=ids).update(classe=None)
            messages.success(request, f"{updated} eleve(s) retire(s) de la classe.")
            return redirect("classes:classe_ajouter_eleve_prof", pk=classe.pk)

    enseignants_map = {}
    for affectation in affectations_qs:
        enseignant = affectation.enseignant
        if not enseignant:
            continue
        enseignants_map.setdefault(
            enseignant.id,
            {"enseignant": enseignant, "matieres": set()},
        )
        if affectation.matiere_id and affectation.matiere:
            enseignants_map[enseignant.id]["matieres"].add(affectation.matiere.libelle_matiere)
        elif enseignant.matiere_id and enseignant.matiere:
            enseignants_map[enseignant.id]["matieres"].add(enseignant.matiere.libelle_matiere)

    for cours in cours_qs:
        enseignant = cours.enseignant
        if not enseignant:
            continue
        enseignants_map.setdefault(
            enseignant.id,
            {"enseignant": enseignant, "matieres": set()},
        )
        if cours.matiere_id and cours.matiere:
            enseignants_map[enseignant.id]["matieres"].add(cours.matiere.libelle_matiere)
        elif enseignant.matiere_id and enseignant.matiere:
            enseignants_map[enseignant.id]["matieres"].add(enseignant.matiere.libelle_matiere)

    enseignants_classe = sorted(
        [
            {
                "enseignant": item["enseignant"],
                "matieres": ", ".join(sorted(item["matieres"])) or "-",
            }
            for item in enseignants_map.values()
        ],
        key=lambda item: ((item["enseignant"].nom_ens or "").lower(), (item["enseignant"].prenom_ens or "").lower()),
    )

    return render(
        request,
        "classes/ajouter_eleve_prof.html",
        {
            "classe": classe,
            "enseignants_classe": enseignants_classe,
            "eleves_classe": eleves_classe_qs,
        },
    )



# -------------------------------------------------
# ANNÃ‰E SCOLAIRE (CRUD)
# -------------------------------------------------
@login_required
def annee_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    # Synchronise les liaisons pour exposer toutes les annees globales a l'ecole.
    linked_ids = set(
        EcoleAnneeScolaire.objects.filter(ecole=request.ecole).values_list("annee_scolaire_id", flat=True)
    )
    all_year_ids = set(AnneeScolaire.objects.values_list("id", flat=True))
    missing_ids = all_year_ids - linked_ids
    if missing_ids:
        EcoleAnneeScolaire.objects.bulk_create(
            [
                EcoleAnneeScolaire(ecole=request.ecole, annee_scolaire_id=annee_id, is_active=False)
                for annee_id in missing_ids
            ],
            ignore_conflicts=True,
        )

    annees = (
        EcoleAnneeScolaire.objects.filter(ecole=request.ecole)
        .select_related("annee_scolaire")
        .order_by("-annee_scolaire__libelle")
    )
    return render(request, "classes/annee_list.html", {"annees": annees})


def _activate_liaison_for_ecole(*, request, ecole, liaison):
    next_url = request.GET.get("next") or request.POST.get("next")
    with transaction.atomic():
        EcoleAnneeScolaire.objects.filter(ecole=ecole, is_active=True).update(is_active=False)
        liaison.is_active = True
        liaison.save(update_fields=["is_active"])

    messages.success(request, f"Ann?e scolaire active : {liaison.annee_scolaire.libelle}")
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("classes:annee_list")


@login_required
def annee_activer(request, pk):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole s?lectionn?e.")
        return redirect("ecoles:selectionner_ecole")

    liaison = get_object_or_404(EcoleAnneeScolaire, pk=pk, ecole=ecole)
    return _activate_liaison_for_ecole(request=request, ecole=ecole, liaison=liaison)


@login_required
def annee_activer_par_annee(request, annee_id):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ?cole s?lectionn?e.")
        return redirect("ecoles:selectionner_ecole")

    annee = get_object_or_404(AnneeScolaire, pk=annee_id)
    liaison, _ = EcoleAnneeScolaire.objects.get_or_create(
        ecole=ecole,
        annee_scolaire=annee,
        defaults={"is_active": False},
    )
    return _activate_liaison_for_ecole(request=request, ecole=ecole, liaison=liaison)


@login_required
def annee_create(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    if request.method == "POST":
        form = AnneeScolaireForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                annee, _ = AnneeScolaire.objects.get_or_create(libelle=form.cleaned_data["libelle"])
                liaison, created = EcoleAnneeScolaire.objects.get_or_create(
                    ecole=request.ecole,
                    annee_scolaire=annee,
                    defaults={"is_active": False},
                )
                if created:
                    messages.success(request, "Ann?e scolaire ajout?e.")
                else:
                    messages.info(request, "Cette ann?e scolaire est deja liee a l'ecole.")
            return redirect("classes:annee_list")
    else:
        form = AnneeScolaireForm()

    return render(request, "classes/annee_form.html", {"form": form, "mode": "create"})


@login_required
def annee_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    liaison = get_object_or_404(
        EcoleAnneeScolaire.objects.select_related("annee_scolaire"),
        pk=pk,
        ecole=request.ecole,
    )
    annee = liaison.annee_scolaire

    if request.method == "POST":
        form = AnneeScolaireForm(request.POST, instance=annee)
        if form.is_valid():
            form.save()
            messages.success(request, "Ann?e scolaire mise ? jour.")
            return redirect("classes:annee_list")
    else:
        form = AnneeScolaireForm(instance=annee)

    return render(request, "classes/annee_form.html", {"form": form, "mode": "edit"})


def get_annee_active(ecole):
    liaison = (
        EcoleAnneeScolaire.objects.filter(ecole=ecole, is_active=True)
        .select_related("annee_scolaire")
        .first()
    )
    return liaison.annee_scolaire if liaison else None


@login_required
def annee_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    liaison = get_object_or_404(
        EcoleAnneeScolaire.objects.select_related("annee_scolaire"),
        pk=pk,
        ecole=request.ecole,
    )
    annee = liaison.annee_scolaire

    if request.method == "POST":
        try:
            liaison.delete()
            if not EcoleAnneeScolaire.objects.filter(annee_scolaire=annee).exists():
                annee.delete()
            messages.success(request, "Ann?e scolaire supprim?e.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : cette annee est utilisee par des classes/paiements.")
        return redirect("classes:annee_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": annee, "type_objet": "Ann?e scolaire", "retour_url": "classes:annee_list"},
    )


# -------------------------------------------------
# NIVEAU (CRUD)
# -------------------------------------------------
@login_required
def niveau_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    niveaux = Niveau.objects.order_by("id")
    return render(request, "classes/niveau_list.html", {"niveaux": niveaux})


@login_required
def niveau_create(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    niveaux = Niveau.objects.order_by("id")

    if request.method == "POST":
        form = NiveauForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Niveau ajoutÃ©.")
            return redirect("classes:niveau_create")
    else:
        form = NiveauForm()

    return render(
        request,
        "classes/niveau_form_list.html",
        {"form": form, "mode": "create", "niveaux": niveaux},
    )


@login_required
def niveau_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    niveau = get_object_or_404(Niveau, pk=pk)

    if request.method == "POST":
        form = NiveauForm(request.POST, instance=niveau)
        if form.is_valid():
            form.save()
            messages.success(request, "Niveau mis Ã  jour.")
            return redirect("classes:niveau_list")
    else:
        form = NiveauForm(instance=niveau)

    return render(request, "classes/niveau_form.html", {"form": form, "mode": "edit"})


@login_required
def niveau_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    niveau = get_object_or_404(Niveau, pk=pk)

    if request.method == "POST":
        try:
            niveau.delete()
            messages.success(request, "Niveau supprimÃ©.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : ce niveau est utilisÃ© par des classes.")
        return redirect("classes:niveau_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": niveau, "type_objet": "Niveau", "retour_url": "classes:niveau_list"},
    )


# -------------------------------------------------
# GROUPE (CRUD)
# -------------------------------------------------
@login_required
def groupe_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    groupes = Groupe.objects.filter(ecole=request.ecole).order_by("libelle")
    return render(request, "classes/groupe_list.html", {"groupes": groupes})


@login_required
def groupe_create(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    if request.method == "POST":
        form = GroupeForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = request.ecole
            obj.save()
            messages.success(request, "Groupe ajoutÃ©.")
            return redirect("classes:groupe_list")
    else:
        form = GroupeForm()

    return render(request, "classes/groupe_form.html", {"form": form, "mode": "create"})


@login_required
def groupe_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    groupe = get_object_or_404(Groupe, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        form = GroupeForm(request.POST, instance=groupe)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.ecole = request.ecole
            updated.save()
            messages.success(request, "Groupe mis Ã  jour.")
            return redirect("classes:groupe_list")
    else:
        form = GroupeForm(instance=groupe)

    return render(request, "classes/groupe_form.html", {"form": form, "mode": "edit"})


@login_required
def groupe_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)

    groupe = get_object_or_404(Groupe, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            groupe.delete()
            messages.success(request, "Groupe supprimÃ©.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : ce groupe est utilisÃ© par des classes.")
        return redirect("classes:groupe_list")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": groupe, "type_objet": "Groupe", "retour_url": "classes:groupe_list"},
    )


# -------------------------------------------------
# SALLES (CRUD)
# -------------------------------------------------
@login_required
def salle_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    salles = SalleDeCours.objects.filter(ecole=request.ecole).order_by("id")
    return render(request, "classes/salle_form_list.html", {"salles": salles, "form": SalleDeCoursForm(), "mode": "create"})


@login_required
def salle_create(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    ecole = request.ecole

    if request.method == "POST":
        form = SalleDeCoursForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            request.session["last_salle_capacite"] = obj.capacite
            request.session["last_salle_type"] = obj.type_salle
            messages.success(request, "Salle ajout?e.")
            return redirect("classes:salle_create")
    else:
        initial = {}
        if request.session.get("last_salle_capacite") is not None:
            initial["capacite"] = request.session.get("last_salle_capacite")
        if request.session.get("last_salle_type"):
            initial["type_salle"] = request.session.get("last_salle_type")
        form = SalleDeCoursForm(initial=initial)

    salles = SalleDeCours.objects.filter(ecole=ecole).order_by("id")
    return render(request, "classes/salle_form_list.html", {"form": form, "salles": salles, "mode": "create"})


@login_required
def salle_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    salle = get_object_or_404(SalleDeCours, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        form = SalleDeCoursForm(request.POST, instance=salle)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.ecole = request.ecole
            updated.save()
            messages.success(request, "Salle mise ? jour.")
            return redirect("classes:salle_create")
    else:
        form = SalleDeCoursForm(instance=salle)

    salles = SalleDeCours.objects.filter(ecole=request.ecole).order_by("id")
    return render(
        request,
        "classes/salle_form_list.html",
        {"form": form, "salles": salles, "mode": "edit", "salle_courante_id": salle.id},
    )


@login_required
def salle_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    salle = get_object_or_404(SalleDeCours, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            salle.delete()
            messages.success(request, "Salle supprim?e.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : cette salle est utilisee.")
        return redirect("classes:salle_create")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": salle, "type_objet": "Salle", "retour_url": "classes:salle_create"},
    )


# -------------------------------------------------
# PERIODES (CRUD)
# -------------------------------------------------
@login_required
def periode_list(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    periodes = Periode.objects.filter(ecole=request.ecole).order_by("ordre", "libelle")
    return render(
        request,
        "classes/periode_form_list.html",
        {"periodes": periodes, "form": PeriodeForm(), "mode": "create"},
    )


@login_required
def periode_create(request):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    ecole = request.ecole

    if request.method == "POST":
        form = PeriodeForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.save()
            messages.success(request, "Periode ajout?e.")
            return redirect("classes:periode_create")
    else:
        form = PeriodeForm()

    periodes = Periode.objects.filter(ecole=ecole).order_by("ordre", "libelle")
    return render(
        request,
        "classes/periode_form_list.html",
        {"form": form, "periodes": periodes, "mode": "create"},
    )


@login_required
def periode_update(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    periode = get_object_or_404(Periode, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        form = PeriodeForm(request.POST, instance=periode)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.ecole = request.ecole
            updated.save()
            messages.success(request, "P?riode mise ? jour.")
            return redirect("classes:periode_create")
    else:
        form = PeriodeForm(instance=periode)

    periodes = Periode.objects.filter(ecole=request.ecole).order_by("ordre", "libelle")
    return render(
        request,
        "classes/periode_form_list.html",
        {"form": form, "periodes": periodes, "mode": "edit", "periode_courante_id": periode.id},
    )


@login_required
def periode_delete(request, pk):
    if not _require_ecole(request):
        return redirect("ecoles:selectionner_ecole")

    _require_parametrage_permission(request)
    periode = get_object_or_404(Periode, pk=pk, ecole=request.ecole)

    if request.method == "POST":
        try:
            periode.delete()
            messages.success(request, "Periode supprim?e.")
        except ProtectedError:
            messages.error(request, "Impossible de supprimer : cette periode est utilisee.")
        return redirect("classes:periode_create")

    return render(
        request,
        "classes/confirm_delete.html",
        {"objet": periode, "type_objet": "Periode", "retour_url": "classes:periode_create"},
    )


