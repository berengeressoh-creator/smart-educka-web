from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction, IntegrityError
from django.db.models import Sum, DecimalField, Value, Min
from django.db.models.functions import Coalesce
from django.db.models.functions import Concat
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.core.paginator import Paginator
from django.db.models import Q
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django import forms

from smart_educka.utils import get_annee_active
from ecoles.models import UserEcole
from classes.models import AnneeScolaire, Niveau, Classe
from students.models import Eleve

from .models import Scolarite, ModalitePaiement, FraisScolarite, Paiement, PaiementLigne, MessageAEnvoyer
from .forms import ScolariteForm, ModalitePaiementForm, FraisScolariteForm, PaiementForm


# ==========================================================
# PERMISSIONS FINANCES
# ==========================================================
def _check_finances(request):
    est_super = getattr(getattr(request.user, "profile", None), "est_super_admin", False) or request.user.is_superuser
    if est_super:
        return
    ecole = getattr(request, "ecole", None)
    ue = UserEcole.objects.filter(user=request.user, ecole=ecole, actif=True).first()
    if not ue or not ue.peut_gerer_finances:
        raise PermissionDenied


def _can_manage_finances(request) -> bool:
    profile = getattr(request.user, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True
    membership = getattr(request, "membership", None)
    return bool(membership and getattr(membership, "peut_gerer_finances", False))


def _can_update_paiements(request) -> bool:
    profile = getattr(request.user, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True
    membership = getattr(request, "membership", None)
    if not membership:
        return False
    return bool(getattr(membership, "peut_modifier_paiements", False))


def _can_delete_paiements(request) -> bool:
    profile = getattr(request.user, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True
    membership = getattr(request, "membership", None)
    if not membership:
        return False
    return bool(getattr(membership, "peut_supprimer_paiements", False))


# ==========================================================
# REPARTITION PAIEMENT (ENREGISTREMENT)
# ==========================================================
def _repartir_paiement(paiement: Paiement):
    """
    Répartit le montant sur les modalités dans l'ordre (inscription, versement 1, ...).
    Crée les PaiementLigne correspondantes.
    """
    frais = paiement.frais
    modalites = list(frais.scolarite.modalites.order_by("ordre"))

    total_du = sum([m.montant for m in modalites])
    deja_total = (
        Paiement.objects.filter(frais=frais)
        .exclude(id=paiement.id)
        .aggregate(s=Coalesce(Sum("montant"), Value(0), output_field=DecimalField()))
        ["s"]
    )

    reste_global = total_du - deja_total
    if paiement.montant > reste_global:
        raise ValueError("Le montant dépasse le reste à payer pour cette scolarité.")

    restant = paiement.montant

    for m in modalites:
        deja_m = (
            PaiementLigne.objects.filter(paiement__frais=frais, modalite=m)
            .exclude(paiement=paiement)
            .aggregate(s=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField()))
            ["s"]
        )

        reste_m = m.montant - deja_m
        if reste_m <= 0:
            continue

        affecte = min(restant, reste_m)
        if affecte > 0:
            PaiementLigne.objects.create(paiement=paiement, modalite=m, montant_affecte=affecte)
            restant -= affecte

        if restant <= 0:
            break


def _telephone_parent(eleve: Eleve) -> str:
    return (
        eleve.telephone_representant
        or eleve.telephone_responsable1
        or eleve.telephone_pere
        or eleve.telephone_mere
        or eleve.telephone1
        or ""
    )


def _sms_school_name(ecole) -> str:
    return (ecole.nom_reduit or ecole.nom_ecole or "").strip()


def _short_student_name(eleve: Eleve, max_len=25) -> str:
    full_name = f"{eleve.nom} {eleve.prenoms}".strip()
    if len(full_name) <= max_len:
        return full_name
    return full_name[:max_len].rstrip()


def _fmt_sms_amount(value) -> str:
    return f"{int(value):,}".replace(",", ".")


def _number_to_french_words(value: int) -> str:
    units = {
        0: "zero",
        1: "un",
        2: "deux",
        3: "trois",
        4: "quatre",
        5: "cinq",
        6: "six",
        7: "sept",
        8: "huit",
        9: "neuf",
        10: "dix",
        11: "onze",
        12: "douze",
        13: "treize",
        14: "quatorze",
        15: "quinze",
        16: "seize",
    }

    tens = {
        20: "vingt",
        30: "trente",
        40: "quarante",
        50: "cinquante",
        60: "soixante",
        80: "quatre-vingt",
    }

    def under_hundred(n: int) -> str:
        if n <= 16:
            return units[n]
        if n < 20:
            return "dix-" + units[n - 10]
        if n < 70:
            ten = (n // 10) * 10
            unit = n % 10
            if unit == 0:
                return tens[ten]
            if unit == 1:
                return f"{tens[ten]} et un"
            return f"{tens[ten]}-{units[unit]}"
        if n < 80:
            if n == 71:
                return "soixante et onze"
            return f"soixante-{under_hundred(n - 60)}"
        if n == 80:
            return "quatre-vingts"
        return f"quatre-vingt-{under_hundred(n - 80)}"

    def under_thousand(n: int) -> str:
        if n < 100:
            return under_hundred(n)
        hundred = n // 100
        rest = n % 100
        if hundred == 1:
            prefix = "cent"
        else:
            prefix = f"{units[hundred]} cent"
        if rest == 0 and hundred > 1:
            prefix += "s"
        if rest:
            return f"{prefix} {under_hundred(rest)}"
        return prefix

    if value < 0:
        return "moins " + _number_to_french_words(abs(value))
    if value < 1000:
        return under_thousand(value)
    if value < 1_000_000:
        thousands = value // 1000
        rest = value % 1000
        if thousands == 1:
            prefix = "mille"
        else:
            prefix = f"{_number_to_french_words(thousands)} mille"
        if rest:
            return f"{prefix} {_number_to_french_words(rest)}"
        return prefix
    if value < 1_000_000_000:
        millions = value // 1_000_000
        rest = value % 1_000_000
        prefix = "un million" if millions == 1 else f"{_number_to_french_words(millions)} millions"
        if rest:
            return f"{prefix} {_number_to_french_words(rest)}"
        return prefix
    billions = value // 1_000_000_000
    rest = value % 1_000_000_000
    prefix = "un milliard" if billions == 1 else f"{_number_to_french_words(billions)} milliards"
    if rest:
        return f"{prefix} {_number_to_french_words(rest)}"
    return prefix


def _amount_in_words(value) -> str:
    amount = int(value or 0)
    return f"{_number_to_french_words(amount)} francs".upper()


def _create_message_record(ecole, eleve, message, date_message=None):
    MessageAEnvoyer.objects.create(
        ecole=ecole,
        eleve=eleve,
        date_message=date_message or timezone.localdate(),
        message_parent=message,
        nom_et_prenom=f"{eleve.nom} {eleve.prenoms}".strip(),
        telephone=_telephone_parent(eleve),
        statut_envoi_serveur="EN_ATTENTE",
    )


def _create_message_after_payment(paiement: Paiement):
    ecole = paiement.ecole
    eleve = paiement.eleve
    total_paye = (
        Paiement.objects.filter(ecole=ecole, frais=paiement.frais)
        .aggregate(total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField()))["total"]
        or Decimal("0")
    )
    total_du = (
        paiement.frais.scolarite.modalites.aggregate(
            total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
        )["total"]
        or Decimal("0")
    )
    reste = total_du - total_paye
    if reste < 0:
        reste = Decimal("0")

    nom_ecole = _sms_school_name(ecole)
    eleve_nom = _short_student_name(eleve)
    msg = (
        f"{nom_ecole} : paiement de l'eleve {eleve_nom}\n"
        f"Recu Montant total : {_fmt_sms_amount(total_paye)}, Reste a payer : {_fmt_sms_amount(reste)}\n"
        f"Info: {ecole.contacts_telephoniques or ''}\n"
        "Merci."
    )
    _create_message_record(ecole, eleve, msg, date_message=paiement.date_paiement)


# ==========================================================
# MODALITES (ETAT PAIEMENT)
# ==========================================================
def _build_modalites_paiement(frais: FraisScolarite):
    """
    Retourne une liste de modalites avec:
    - montant
    - montant_deja_paye
    - montant_restant
    - est_paye
    """
    modalites = frais.scolarite.modalites.order_by("ordre")
    res = []

    for m in modalites:
        deja = PaiementLigne.objects.filter(
            paiement__frais=frais,
            modalite=m
        ).aggregate(
            s=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField())
        )["s"]

        restant = m.montant - deja
        if restant < 0:
            restant = Decimal("0")

        res.append({
            "id": m.id,
            "ordre": m.ordre,
            "libelle": m.libelle,
            "echeance": m.date_echeance,
            "montant": m.montant,
            "montant_deja_paye": deja,
            "montant_restant": restant,
            "est_paye": restant == 0,
        })

    return res


def _get_frais_eleve(ecole, eleve: Eleve, annee):
    return (
        FraisScolarite.objects.filter(
            ecole=ecole,
            eleve=eleve,
            annee_scolaire=annee,
            actif=True
        )
        .select_related("scolarite")
        .first()
    )


def _compute_totaux(eleve: Eleve, ecole, annee, frais: FraisScolarite):
    paiements_qs = Paiement.objects.filter(
        ecole=ecole, eleve=eleve, annee_scolaire=annee
    ).prefetch_related("lignes__modalite").order_by("-date_paiement", "-id")

    total_paye = paiements_qs.aggregate(
        total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["total"]

    total_du = frais.scolarite.modalites.aggregate(
        s=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["s"]

    reste_a_payer = total_du - total_paye
    if reste_a_payer < 0:
        reste_a_payer = Decimal("0")

    return paiements_qs, total_du, total_paye, reste_a_payer


def _preview_repartition(frais: FraisScolarite, montant: Decimal):
    """
    Calcule une repartition preview (sans enregistrer) dans l'ordre des modalites.
    """
    modalites = list(frais.scolarite.modalites.order_by("ordre"))
    restant = montant
    repartition = []

    for m in modalites:
        deja_m = PaiementLigne.objects.filter(
            paiement__frais=frais,
            modalite=m
        ).aggregate(
            s=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField())
        )["s"]

        reste_m = m.montant - deja_m
        if reste_m <= 0:
            continue

        affecte = min(restant, reste_m)
        if affecte > 0:
            repartition.append({
                "modalite": m,
                "affecte": affecte,
                "reste_modalite_apres": reste_m - affecte,
            })
            restant -= affecte

        if restant <= 0:
            break

    return repartition, restant


# ==========================================================
# SCOLARITES
# ==========================================================
@login_required
def scolarite_list(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    qs = Scolarite.objects.filter(ecole=ecole)
    if annee:
        qs = qs.filter(annee_scolaire=annee)

    qs = qs.order_by("libelle")
    return render(request, "paiements/scolarite_list.html", {"scolarites": qs, "annee": annee})


@login_required
def scolarite_create(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    if not annee:
        messages.error(request, "Aucune ann?e scolaire active pour cette ecole.")
        return redirect("classes:annee_list")

    if request.method == "POST":
        form = ScolariteForm(request.POST, ecole=ecole)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.annee_scolaire = annee
            obj.save()
            messages.success(request, "Scolarite creee.")
            return redirect("paiements:scolarite_list")
    else:
        form = ScolariteForm(ecole=ecole)

    return render(request, "paiements/scolarite_form.html", {"form": form, "annee": annee})


@login_required
def scolarite_update(request, pk):
    _check_finances(request)
    ecole = request.ecole
    obj = get_object_or_404(Scolarite, pk=pk, ecole=ecole)

    if request.method == "POST":
        form = ScolariteForm(request.POST, instance=obj, ecole=ecole)
        if form.is_valid():
            form.save()
            messages.success(request, "Scolarite modifiee.")
            return redirect("paiements:scolarite_list")
    else:
        form = ScolariteForm(instance=obj, ecole=ecole)

    return render(request, "paiements/scolarite_form.html", {"form": form, "annee": obj.annee_scolaire})


@login_required
def scolarite_delete(request, pk):
    _check_finances(request)
    ecole = request.ecole
    obj = get_object_or_404(Scolarite, pk=pk, ecole=ecole)
    obj.delete()
    messages.success(request, "Scolarite supprim?e.")
    return redirect("paiements:scolarite_list")


# ==========================================================
# MODALITES
# ==========================================================
RUBRIQUE_CHOICES = [
    "Inscription",
    "Frais Annexes",
    "1er Versement",
    "2eme Versement",
    "3eme Versement",
    "4eme Versement",
    "5eme Versement",
    "6eme Versement",
    "7eme Versement",
    "Versement Unique",
]


@login_required
def modalite_list(request, scolarite_id):
    return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite_id}")


@login_required
def modalite_manage(request, scolarite_id=None):
    _check_finances(request)
    ecole = request.ecole

    scolarites = (
        Scolarite.objects.filter(ecole=ecole, is_active=True)
        .select_related("niveau", "annee_scolaire")
        .order_by("libelle")
    )
    if not scolarites.exists():
        messages.error(request, "Aucune scolarite disponible.")
        return redirect("paiements:scolarite_create")

    selected_id = scolarite_id or request.GET.get("scolarite")
    if selected_id:
        scolarite = get_object_or_404(Scolarite, id=selected_id, ecole=ecole)
    else:
        scolarite = scolarites.first()

    edit_id = request.GET.get("edit")
    edit_modalite = None
    if edit_id:
        edit_modalite = get_object_or_404(ModalitePaiement, id=edit_id, ecole=ecole, scolarite=scolarite)

    if request.method == "POST":
        action = request.POST.get("action", "create")
        selected_id = request.POST.get("scolarite_id")
        scolarite = get_object_or_404(Scolarite, id=selected_id, ecole=ecole)
        edit_pk = request.POST.get("modalite_id")
        rubrique = request.POST.get("rubrique")
        montant_raw = request.POST.get("montant")
        date_echeance = request.POST.get("date_echeance") or None

        if action == "delete" and edit_pk:
            modalite = get_object_or_404(ModalitePaiement, id=edit_pk, ecole=ecole, scolarite=scolarite)
            modalite.delete()
            messages.success(request, "Modalite supprim?e.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

        if rubrique not in RUBRIQUE_CHOICES:
            messages.error(request, "S?lectionne une rubrique valide.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

        try:
            montant = Decimal(montant_raw or "0")
        except InvalidOperation:
            messages.error(request, "Montant invalide.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

        if montant <= 0:
            messages.error(request, "Le montant doit etre superieur a 0.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

        exclude_id = int(edit_pk) if (action == "update" and edit_pk) else None
        somme_existante = (
            scolarite.modalites.exclude(id=exclude_id).aggregate(
                total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
            )["total"]
            or Decimal("0")
        )
        reste = Decimal(scolarite.montant_total) - Decimal(somme_existante)
        if reste <= 0 and action == "create":
            messages.error(request, "Montant total deja atteint. Impossible d'ajouter une modalite.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")
        if montant > reste:
            messages.error(request, f"Montant trop eleve. Reste autorise: {reste}.")
            target = f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}"
            if action == "update" and edit_pk:
                target += f"&edit={edit_pk}"
            return redirect(target)

        ordre = RUBRIQUE_CHOICES.index(rubrique) + 1

        if action == "update" and edit_pk:
            modalite = get_object_or_404(ModalitePaiement, id=edit_pk, ecole=ecole, scolarite=scolarite)
            modalite.libelle = rubrique
            modalite.ordre = ordre
            modalite.montant = montant
            modalite.date_echeance = date_echeance
            try:
                modalite.save()
                messages.success(request, "Modalite modifiee.")
            except IntegrityError:
                messages.error(request, "Cette rubrique existe deja pour cette scolarite.")
            return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

        modalite = ModalitePaiement(
            ecole=ecole,
            scolarite=scolarite,
            libelle=rubrique,
            ordre=ordre,
            montant=montant,
            date_echeance=date_echeance,
        )
        try:
            modalite.save()
            messages.success(request, "Modalite ajout?e.")
        except IntegrityError:
            messages.error(request, "Cette rubrique existe deja pour cette scolarite.")
        return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={scolarite.id}")

    modalites = scolarite.modalites.order_by("ordre")
    total_modalites = modalites.aggregate(
        total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["total"] or Decimal("0")
    reste = Decimal(scolarite.montant_total) - Decimal(total_modalites)
    can_add = reste > 0

    selected_rubrique = RUBRIQUE_CHOICES[0]
    if edit_modalite:
        selected_rubrique = edit_modalite.libelle

    context = {
        "scolarites": scolarites,
        "scolarite": scolarite,
        "modalites": modalites,
        "rubriques": RUBRIQUE_CHOICES,
        "selected_rubrique": selected_rubrique,
        "edit_modalite": edit_modalite,
        "total_modalites": total_modalites,
        "reste": reste,
        "can_add": can_add,
    }
    return render(request, "paiements/modalite_list.html", context)


@login_required
def modalite_create(request, scolarite_id):
    return redirect("paiements:modalite_manage", scolarite_id=scolarite_id)


@login_required
def modalite_update(request, pk):
    _check_finances(request)
    ecole = request.ecole
    obj = get_object_or_404(ModalitePaiement, pk=pk, ecole=ecole)
    return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={obj.scolarite.id}&edit={obj.id}")


@login_required
def modalite_delete(request, pk):
    _check_finances(request)
    ecole = request.ecole
    obj = get_object_or_404(ModalitePaiement, pk=pk, ecole=ecole)
    sc_id = obj.scolarite.id
    obj.delete()
    messages.success(request, "Modalite supprim?e.")
    return redirect(f"{reverse('paiements:modalite_manage')}?scolarite={sc_id}")
# ==========================================================
# FRAIS (attribution)
# ==========================================================
@login_required
def frais_list(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)
    q = (request.GET.get("q") or "").strip()

    qs = FraisScolarite.objects.filter(ecole=ecole)
    if annee:
        qs = qs.filter(annee_scolaire=annee)
    if q:
        qs = qs.annotate(
            eleve_nom_prenoms=Concat("eleve__nom", Value(" "), "eleve__prenoms")
        ).filter(
            Q(eleve__matricule__icontains=q)
            | Q(eleve__nom__icontains=q)
            | Q(eleve__prenoms__icontains=q)
            | Q(eleve_nom_prenoms__icontains=q)
            | Q(eleve__classe__libelle__icontains=q)
            | Q(scolarite__libelle__icontains=q)
        )

    qs = qs.select_related("eleve", "eleve__classe", "scolarite", "scolarite__niveau").order_by("-date_attribution")
    return render(request, "paiements/frais_list.html", {"frais_list": qs, "annee": annee, "q": q})


@login_required
def frais_create(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    if not annee:
        messages.error(request, "Aucune année scolaire active.")
        return redirect("classes:annee_list")

    eleve_initial = request.GET.get("eleve")
    selected_eleve = None
    if eleve_initial:
        selected_eleve = get_object_or_404(Eleve, id=eleve_initial, ecole=ecole)

    if request.method == "POST":
        form = FraisScolariteForm(request.POST, ecole=ecole, annee=annee)
        if selected_eleve:
            post_data = request.POST.copy()
            post_data["eleve"] = str(selected_eleve.id)
            form = FraisScolariteForm(post_data, ecole=ecole, annee=annee)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ecole = ecole
            obj.annee_scolaire = annee
            obj.save()
            messages.success(request, "Frais attribués à l'élève.")
            return redirect("paiements:paiement_create_eleve", eleve_id=obj.eleve_id)
    else:
        form = FraisScolariteForm(ecole=ecole, annee=annee)
        if eleve_initial:
            form.fields["eleve"].initial = eleve_initial
            form.fields["eleve"].widget = forms.HiddenInput()

    if selected_eleve and "eleve" in form.fields:
        form.fields["eleve"].widget = forms.HiddenInput()

    return render(
        request,
        "paiements/frais_form.html",
        {"form": form, "annee": annee, "selected_eleve": selected_eleve},
    )


@login_required
def frais_delete(request, pk):
    _check_finances(request)
    ecole = request.ecole
    obj = get_object_or_404(FraisScolarite, pk=pk, ecole=ecole)
    obj.delete()
    messages.success(request, "Attribution supprimée.")
    return redirect("paiements:frais_list")


# ==========================================================
# PAIEMENTS LISTE / DETAIL
# ==========================================================
def _paiement_list_impl(request, readonly=False):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    q = (request.GET.get("q") or "").strip()
    readonly = readonly or (request.GET.get("readonly") == "1")
    qs = Paiement.objects.filter(ecole=ecole).annotate(
        eleve_nom_prenoms=Concat("eleve__nom", Value(" "), "eleve__prenoms")
    )
    if annee:
        qs = qs.filter(annee_scolaire=annee)
    if q:
        qs = qs.filter(
            Q(eleve__matricule__icontains=q)
            | Q(eleve__nom__icontains=q)
            | Q(eleve__prenoms__icontains=q)
            | Q(eleve_nom_prenoms__icontains=q)
        )

    qs = qs.select_related("eleve").order_by("-date_paiement", "-id")
    paginator = Paginator(qs, 50)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "paiements": page_obj,
        "page_obj": page_obj,
        "annee": annee,
        "can_manage_paiements": _can_manage_finances(request),
        "can_update_paiements": False if readonly else _can_update_paiements(request),
        "can_delete_paiements": False if readonly else _can_delete_paiements(request),
        "q": q,
        "readonly": readonly,
    }
    if request.GET.get("partial") == "1":
        return render(request, "paiements/_paiement_list_content.html", context)
    return render(request, "paiements/paiement_list.html", context)


@login_required
def paiement_list(request):
    return _paiement_list_impl(request, readonly=False)


@login_required
def paiement_list_readonly(request):
    return _paiement_list_impl(request, readonly=True)


@login_required
def paiement_update(request, pk):
    _check_finances(request)
    if not _can_update_paiements(request):
        raise PermissionDenied

    ecole = request.ecole
    paiement = get_object_or_404(Paiement.objects.select_related("frais", "eleve"), pk=pk, ecole=ecole)

    if request.method == "POST":
        montant_raw = (request.POST.get("montant") or "").strip()
        mode = (request.POST.get("mode") or paiement.mode).strip()
        libelle = (request.POST.get("libelle") or "").strip() or paiement.libelle
        try:
            montant = Decimal(montant_raw)
        except InvalidOperation:
            messages.error(request, "Montant invalide.")
            return redirect("paiements:paiement_update", pk=paiement.pk)

        if montant <= 0:
            messages.error(request, "Le montant doit etre superieur a 0.")
            return redirect("paiements:paiement_update", pk=paiement.pk)

        paiement.montant = montant
        paiement.mode = mode
        paiement.libelle = libelle

        try:
            with transaction.atomic():
                paiement.lignes.all().delete()
                paiement.save(update_fields=["montant", "mode", "libelle"])
                _repartir_paiement(paiement)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("paiements:paiement_update", pk=paiement.pk)

        messages.success(request, "Paiement modifie.")
        return redirect("paiements:paiement_list")

    return render(request, "paiements/paiement_edit_form.html", {"paiement": paiement})


@login_required
def paiement_delete(request, pk):
    _check_finances(request)
    if not _can_delete_paiements(request):
        raise PermissionDenied

    ecole = request.ecole
    paiement = get_object_or_404(Paiement.objects.select_related("eleve"), pk=pk, ecole=ecole)
    if request.method == "POST":
        paiement.delete()
        messages.success(request, "Paiement supprim?.")
        return redirect("paiements:paiement_list")
    return render(request, "paiements/paiement_confirm_delete.html", {"paiement": paiement})


@login_required
def paiement_create(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    if not annee:
        messages.error(request, "Aucune année scolaire active.")
        return redirect("classes:annee_list")

    if request.method == "POST":
        form = PaiementForm(request.POST, ecole=ecole)
        if form.is_valid():
            with transaction.atomic():
                p = form.save(commit=False)
                p.ecole = ecole
                p.annee_scolaire = annee
                p.utilisateur = request.user

                frais = (
                    FraisScolarite.objects.filter(
                        ecole=ecole,
                        annee_scolaire=annee,
                        eleve=p.eleve,
                        actif=True
                    ).select_related("scolarite").first()
                )

                if not frais:
                    messages.error(request, "Cet élève n’a pas de scolarité attribuée (Frais scolaires).")
                    return redirect(f"{reverse('paiements:frais_create')}eleve={p.eleve_id}")

                p.frais = frais
                p.save()
                _repartir_paiement(p)
                _create_message_after_payment(p)

            messages.success(request, "Paiement enregistré.")
            return redirect("paiements:paiement_detail", pk=p.id)
    else:
        form = PaiementForm(ecole=ecole)

    return render(request, "paiements/paiement_form.html", {"form": form, "annee": annee})


@login_required
def paiement_detail(request, pk):
    _check_finances(request)
    ecole = request.ecole
    p = get_object_or_404(
        Paiement.objects.select_related("eleve", "ecole", "frais__scolarite"),
        pk=pk,
        ecole=ecole,
    )

    lignes = p.lignes.select_related("modalite").order_by("modalite__ordre")
    historique = Paiement.objects.filter(frais=p.frais).prefetch_related("lignes__modalite").order_by("date_paiement", "id")

    total_paye = historique.aggregate(
        s=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["s"]
    total_du = p.frais.scolarite.modalites.aggregate(
        s=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["s"]
    reste = total_du - total_paye

    modalites = list(p.frais.scolarite.modalites.order_by("ordre"))
    modalites_paid_rows = (
        PaiementLigne.objects.filter(paiement__frais=p.frais)
        .values("modalite_id")
        .annotate(total=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField()))
    )
    paid_by_modalite = {row["modalite_id"]: row["total"] for row in modalites_paid_rows}

    detail_rows = []
    inscription_du = Decimal("0")
    inscription_paye = Decimal("0")
    versement_du = Decimal("0")
    versement_paye = Decimal("0")
    next_due_amount = Decimal("0")
    next_due_date = None

    for modalite in modalites:
        montant_paye_modalite = paid_by_modalite.get(modalite.id, Decimal("0"))
        reste_modalite = modalite.montant - montant_paye_modalite
        if reste_modalite < 0:
            reste_modalite = Decimal("0")

        detail_rows.append(
            {
                "libelle": modalite.libelle,
                "montant_verse": montant_paye_modalite,
                "reste_a_payer": reste_modalite,
                "etat": "Solde" if reste_modalite == 0 else "Non solde",
            }
        )

        if next_due_date is None and reste_modalite > 0:
            next_due_amount = reste_modalite
            next_due_date = modalite.date_echeance

        if "versement" in (modalite.libelle or "").lower():
            versement_du += modalite.montant
            versement_paye += montant_paye_modalite
        else:
            inscription_du += modalite.montant
            inscription_paye += montant_paye_modalite

    inscription_reste = inscription_du - inscription_paye
    versement_reste = versement_du - versement_paye
    if inscription_reste < 0:
        inscription_reste = Decimal("0")
    if versement_reste < 0:
        versement_reste = Decimal("0")

    return render(request, "paiements/paiement_detail.html", {
        "paiement": p,
        "lignes": lignes,
        "historique": historique,
        "total_du": total_du,
        "total_paye": total_paye,
        "reste": reste,
        "detail_rows": detail_rows,
        "inscription_du": inscription_du,
        "inscription_paye": inscription_paye,
        "inscription_reste": inscription_reste,
        "versement_du": versement_du,
        "versement_paye": versement_paye,
        "versement_reste": versement_reste,
        "next_due_amount": next_due_amount,
        "next_due_date": next_due_date,
        "montant_en_lettres": _amount_in_words(p.montant),
        "receipt_status": "SCOLARITE SOLDEE" if reste <= 0 else "SCOLARITE NON SOLDEE",
        "signataire": p.ecole.directeur_des_etudes or "Le service comptable",
    })


# ==========================================================
# PAIEMENT PAR ELEVE (PAGE PRINCIPALE)
#   POST -> redirection vers page CONFIRMATION
# ==========================================================
@login_required
def paiement_create_eleve(request, eleve_id):
    _check_finances(request)
    ecole = request.ecole
    eleve = get_object_or_404(Eleve, id=eleve_id, ecole=ecole)

    annee = get_annee_active(ecole)
    if not annee:
        messages.error(request, "Aucune année scolaire active.")
        return redirect("classes:annee_list")

    frais = _get_frais_eleve(ecole, eleve, annee)
    if not frais:
        messages.error(request, "Cet élève n’a pas de scolarité attribuée (Frais scolaires).")
        return redirect(f"{reverse('paiements:frais_create')}eleve={eleve.id}")

    paiements_qs, total_du, total_paye, reste_a_payer = _compute_totaux(eleve, ecole, annee, frais)

    modalites_paiement = _build_modalites_paiement(frais)
    modalites_json = json.dumps(modalites_paiement, cls=DjangoJSONEncoder)

    if request.method == "POST":
        montant = (request.POST.get("montant") or "").strip()
        mode = request.POST.get("mode", "ESPECES")

        # Redirection vers confirmation (GET)
        return redirect(
            reverse("paiements:paiement_confirm_eleve", args=[eleve.id]) +
            f"?montant={montant}&mode={mode}"
        )

    return render(request, "paiements/paiement_form.html", {
        "eleve": eleve,
        "annee": annee,
        "frais_scolarite": frais,
        "paiements": paiements_qs,
        "total_du": total_du,
        "total_paye": total_paye,
        "reste_a_payer": reste_a_payer,
        "modalites_paiement": modalites_paiement,
        "modalites_json": modalites_json,  # si tu veux json_script plus tard
    })


# ==========================================================
# CONFIRMATION PAIEMENT (PAR ELEVE)
#   GET  -> affiche la preview + répartition
#   POST -> crée le paiement + lignes (répartition réelle)
# ==========================================================
@require_http_methods(["GET", "POST"])
@login_required
def paiement_confirm_eleve(request, eleve_id):
    _check_finances(request)
    ecole = request.ecole
    eleve = get_object_or_404(Eleve, id=eleve_id, ecole=ecole)

    annee = get_annee_active(ecole)
    if not annee:
        messages.error(request, "Aucune année scolaire active.")
        return redirect("classes:annee_list")

    frais = _get_frais_eleve(ecole, eleve, annee)
    if not frais:
        messages.error(request, "Cet élève n’a pas de scolarité attribuée (Frais scolaires).")
        return redirect(f"{reverse('paiements:frais_create')}eleve={eleve.id}")

    # Totaux
    _, total_du, total_paye, reste_a_payer = _compute_totaux(eleve, ecole, annee, frais)

    # Récupérer montant & mode
    if request.method == "POST":
        montant_raw = request.POST.get("montant")
        mode = request.POST.get("mode", "ESPECES")
    else:
        montant_raw = request.GET.get("montant")
        mode = request.GET.get("mode", "ESPECES")

    try:
        montant = Decimal((montant_raw or "0").strip())
    except (InvalidOperation, AttributeError):
        messages.error(request, "Montant invalide.")
        return redirect("paiements:paiement_create_eleve", eleve.id)

    if montant <= 0:
        messages.error(request, "Veuillez saisir un montant valide.")
        return redirect("paiements:paiement_create_eleve", eleve.id)

    if montant > reste_a_payer:
        messages.error(request, "Le montant dépasse le reste à payer.")
        return redirect("paiements:paiement_create_eleve", eleve.id)

    # Preview de répartition
    repartition, reste_non_affecte = _preview_repartition(frais, montant)

    # Si validation définitive
    if request.method == "POST" and request.POST.get("action") == "valider":
        try:
            with transaction.atomic():
                paiement = Paiement.objects.create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    eleve=eleve,
                    frais=frais,
                    montant=montant,
                    mode=mode,
                    date_paiement=timezone.localdate(),
                    utilisateur=request.user,
                )
                _repartir_paiement(paiement)
                _create_message_after_payment(paiement)

            messages.success(request, "Paiement enregistré.")
            return redirect("paiements:paiement_detail", pk=paiement.id)

        except ValueError as e:
            messages.error(request, str(e))
            return redirect("paiements:paiement_create_eleve", eleve.id)

    return render(request, "paiements/paiement_confirm.html", {
        "eleve": eleve,
        "annee": annee,
        "frais_scolarite": frais,
        "total_du": total_du,
        "total_paye": total_paye,
        "reste_a_payer": reste_a_payer,
        "montant": montant,
        "mode": mode,
        "repartition": repartition,
        "reste_non_affecte": reste_non_affecte,
    })


# ==========================================================
# LISTE ELEVE (RECHERCHE)
# ==========================================================
@login_required
def eleve_list(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    search_query = (request.GET.get("search") or "").strip()
    eleves_qs = (
        Eleve.objects.filter(ecole=ecole)
        .select_related("classe")
        .annotate(nom_prenoms=Concat("nom", Value(" "), "prenoms"))
    )

    if search_query:
        eleves_qs = eleves_qs.filter(
            Q(matricule__icontains=search_query) |
            Q(nom__icontains=search_query) |
            Q(prenoms__icontains=search_query) |
            Q(nom_prenoms__icontains=search_query)
        )

    eleves = list(eleves_qs.order_by("nom", "prenoms"))
    frais_map = {}
    if annee and eleves:
        eleve_ids = [e.id for e in eleves]
        frais_qs = (
            FraisScolarite.objects.filter(
                ecole=ecole,
                annee_scolaire=annee,
                actif=True,
                eleve_id__in=eleve_ids,
            )
            .select_related("scolarite")
            .order_by("-date_attribution")
        )
        for fr in frais_qs:
            if fr.eleve_id not in frais_map:
                frais_map[fr.eleve_id] = fr

    for e in eleves:
        fr = frais_map.get(e.id)
        e.has_frais = fr is not None
        e.frais_scolarite_libelle = fr.scolarite.libelle if fr else ""

    paginator = Paginator(eleves, 50)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "page_obj": page_obj,
        "search_query": search_query,
        "annee": annee,
    }
    if request.GET.get("partial") == "1":
        return render(request, "paiements/_eleve_paiement_list_content.html", context)
    return render(request, "paiements/eleve_list.html", context)


def _build_relance_rows(ecole, annee, classe_id=None, niveau_id=None, modalite_ordre_max=None):
    frais_qs = (
        FraisScolarite.objects.filter(ecole=ecole, annee_scolaire=annee, actif=True)
        .select_related("eleve", "eleve__classe", "eleve__classe__niveau", "scolarite")
        .prefetch_related("scolarite__modalites")
    )
    if classe_id:
        frais_qs = frais_qs.filter(eleve__classe_id=classe_id)
    if niveau_id:
        frais_qs = frais_qs.filter(eleve__classe__niveau_id=niveau_id)

    frais_list = list(frais_qs)
    if not frais_list:
        return []

    frais_ids = [f.id for f in frais_list]
    paid_rows = (
        PaiementLigne.objects.filter(paiement__frais_id__in=frais_ids)
        .values("paiement__frais_id", "modalite_id")
        .annotate(total=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField()))
    )
    paid_map = {(r["paiement__frais_id"], r["modalite_id"]): r["total"] for r in paid_rows}

    rows = []
    for fr in frais_list:
        impayes = []
        for modalite in fr.scolarite.modalites.all().order_by("ordre"):
            paid = paid_map.get((fr.id, modalite.id), Decimal("0"))
            reste = Decimal(modalite.montant) - Decimal(paid)
            if reste > 0:
                impayes.append((modalite, reste))

        if not impayes:
            continue

        if modalite_ordre_max is not None:
            impayes = [x for x in impayes if x[0].ordre <= modalite_ordre_max]
            if not impayes:
                continue

        montant_total_du = sum((reste for _, reste in impayes), Decimal("0"))
        libelles = [m.libelle for m, _ in impayes]

        eleve = fr.eleve
        rows.append(
            {
                "frais_id": fr.id,
                "eleve_id": Eleve.id,
                "matricule": Eleve.matricule,
                "nom": f"{eleve.nom} {eleve.prenoms}".strip(),
                "classe": Eleve.classe.libelle if eleve.classe else "-",
                "niveau": Eleve.classe.niveau.libelle if eleve.classe and eleve.classe.niveau else "-",
                "telephone": _telephone_parent(eleve),
                "modalite_libelle": ", ".join(libelles),
                "modalite_id": impayes[-1][0].id,
                "reste_modalite": montant_total_du,
                "modalites_impayees": libelles,
            }
        )
    return rows


@login_required
def relances_parents(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)
    if not annee:
        messages.error(request, "Aucune ann?e scolaire active.")
        return redirect("classes:annee_list")

    classe_id = request.GET.get("classe") or request.POST.get("classe") or ""
    niveau_id = request.GET.get("niveau") or request.POST.get("niveau") or ""
    modalite_id = request.GET.get("modalite") or request.POST.get("modalite") or ""

    classes_qs = Classe.objects.filter(ecole=ecole, annee_scolaire=annee, is_active=True).order_by("libelle")
    niveaux_qs = Niveau.objects.filter(classes__ecole=ecole).distinct().order_by("libelle")
    modalites_qs = (
        ModalitePaiement.objects.filter(ecole=ecole, scolarite__annee_scolaire=annee)
        .values("libelle")
        .annotate(ordre=Min("ordre"), id_ref=Min("id"))
        .order_by("ordre", "libelle")
    )

    selected_modalite = None
    modalite_ordre_max = None
    if str(modalite_id).isdigit():
        selected_modalite = ModalitePaiement.objects.filter(pk=int(modalite_id), ecole=ecole).first()
        if selected_modalite:
            modalite_ordre_max = selected_modalite.ordre

    rows = _build_relance_rows(
        ecole,
        annee,
        classe_id=int(classe_id) if str(classe_id).isdigit() else None,
        niveau_id=int(niveau_id) if str(niveau_id).isdigit() else None,
        modalite_ordre_max=modalite_ordre_max,
    )
    rows_map = {str(r["frais_id"]): r for r in rows}

    if request.method == "POST":
        action = request.POST.get("action")
        date_echeance = (request.POST.get("date_echeance") or "").strip()
        selected_ids = request.POST.getlist("selected_ids")

        if not date_echeance:
            messages.error(request, "La date d'echeance est obligatoire.")
            return redirect(
                f"{reverse('paiements:relances_parents')}?classe={classe_id}&niveau={niveau_id}&modalite={modalite_id}"
            )

        if not selected_ids:
            messages.error(request, "S?lectionne au moins un ?l?ve.")
            return redirect(
                f"{reverse('paiements:relances_parents')}?classe={classe_id}&niveau={niveau_id}&modalite={modalite_id}"
            )

        selected_rows = [rows_map[i] for i in selected_ids if i in rows_map]
        if not selected_rows:
            messages.error(request, "Aucun ?l?ve s?lectionn? valide.")
            return redirect(
                f"{reverse('paiements:relances_parents')}?classe={classe_id}&niveau={niveau_id}&modalite={modalite_id}"
            )

        if action == "print":
            return render(
                request,
                "paiements/relances_print.html",
                {
                    "ecole": ecole,
                    "annee": annee,
                    "rows": selected_rows,
                    "date_echeance": date_echeance,
                    "selected_modalite": selected_modalite,
                },
            )

        if action == "generate_messages":
            created = 0
            for row in selected_rows:
                eleve = Eleve.objects.filter(pk=row["eleve_id"], ecole=ecole).first()
                if not eleve:
                    continue
                nom_eleve = _short_student_name(eleve)
                nom_ecole_sms = _sms_school_name(ecole)
                message = (
                    f"{nom_ecole_sms}\n"
                    f"Cher parent, sauf erreur, vous devez {_fmt_sms_amount(row['reste_modalite'])} "
                    f"pour le prochain paiement de {nom_eleve}.\n"
                    f"Delai de paiement: {date_echeance}\n"
                    f"Info: {ecole.contacts_telephoniques or ''}\n"
                    "Merci."
                )
                _create_message_record(ecole, eleve, message)
                created += 1

            messages.success(request, f"{created} message(s) enregistre(s) dans la base.")
            return redirect(
                f"{reverse('paiements:relances_parents')}?classe={classe_id}&niveau={niveau_id}&modalite={modalite_id}"
            )

    return render(
        request,
        "paiements/relances_form.html",
        {
            "annee": annee,
            "classes": classes_qs,
            "niveaux": niveaux_qs,
            "classe_id": str(classe_id),
            "niveau_id": str(niveau_id),
            "modalite_id": str(modalite_id),
            "modalites": modalites_qs,
            "rows": rows,
        },
    )


@login_required
def messages_a_envoyer_list(request):
    _check_finances(request)
    ecole = request.ecole

    statut = (request.GET.get("statut") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = MessageAEnvoyer.objects.filter(ecole=ecole).select_related("eleve").order_by("-date_message", "-id")
    if statut in {"EN_ATTENTE", "ENVOYE", "ECHEC"}:
        qs = qs.filter(statut_envoi_serveur=statut)
    if q:
        qs = qs.filter(
            Q(eleve__matricule__icontains=q)
            | Q(eleve__nom__icontains=q)
            | Q(eleve__prenoms__icontains=q)
            | Q(nom_et_prenom__icontains=q)
            | Q(telephone__icontains=q)
        )

    if request.method == "POST":
        action = request.POST.get("action")
        message_id = request.POST.get("message_id")
        msg = get_object_or_404(MessageAEnvoyer, pk=message_id, ecole=ecole)
        if action == "mark_sent":
            msg.statut_envoi_serveur = "ENVOYE"
            msg.save(update_fields=["statut_envoi_serveur"])
            messages.success(request, "Message marque comme envoye.")
        elif action == "mark_failed":
            msg.statut_envoi_serveur = "ECHEC"
            msg.save(update_fields=["statut_envoi_serveur"])
            messages.success(request, "Message marque en echec.")
        return redirect(f"{reverse('paiements:messages_a_envoyer_list')}?statut={statut}&q={q}")

    return render(
        request,
        "paiements/messages_a_envoyer_list.html",
        {
            "messages_list": qs,
            "statut": statut,
            "q": q,
        },
    )


@login_required
def messages_compose_parents(request):
    _check_finances(request)
    ecole = request.ecole
    annee = get_annee_active(ecole)

    classe_id = request.GET.get("classe") or request.POST.get("classe") or ""
    niveau_id = request.GET.get("niveau") or request.POST.get("niveau") or ""

    classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).order_by("libelle")
    if annee:
        classes_qs = classes_qs.filter(annee_scolaire=annee)
    niveaux_qs = Niveau.objects.filter(classes__ecole=ecole).distinct().order_by("libelle")

    eleves_qs = Eleve.objects.filter(ecole=ecole).select_related("classe", "classe__niveau")
    if annee:
        eleves_qs = eleves_qs.filter(paiements__ecole=ecole, paiements__annee_scolaire=annee).distinct()
    else:
        eleves_qs = eleves_qs.filter(paiements__ecole=ecole).distinct()
    if classe_id and str(classe_id).isdigit():
        eleves_qs = eleves_qs.filter(classe_id=int(classe_id))
    if niveau_id and str(niveau_id).isdigit():
        eleves_qs = eleves_qs.filter(classe__niveau_id=int(niveau_id))

    eleves = list(eleves_qs.order_by("nom", "prenoms"))

    if request.method == "POST":
        selected_ids = request.POST.getlist("selected_ids")
        message = (request.POST.get("message") or "").strip()
        date_message_str = (request.POST.get("date_message") or "").strip()

        if not date_message_str:
            messages.error(request, "La date est obligatoire.")
            return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

        try:
            date_message = date.fromisoformat(date_message_str)
        except ValueError:
            messages.error(request, "Date invalide.")
            return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

        if not message:
            messages.error(request, "Le message est obligatoire.")
            return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

        if len(message) > 160:
            messages.error(request, "Le message ne doit pas depasser 160 caracteres.")
            return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

        if not selected_ids:
            messages.error(request, "S?lectionne au moins un ?l?ve.")
            return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

        selected_eleves = Eleve.objects.filter(ecole=ecole, id__in=selected_ids)
        created = 0
        for eleve in selected_eleves:
            _create_message_record(ecole, eleve, message, date_message=date_message)
            created += 1

        messages.success(request, f"{created} message(s) enregistre(s).")
        return redirect(f"{reverse('paiements:messages_compose_parents')}?classe={classe_id}&niveau={niveau_id}")

    return render(
        request,
        "paiements/messages_compose_parents.html",
        {
            "annee": annee,
            "classes": classes_qs,
            "niveaux": niveaux_qs,
            "classe_id": str(classe_id),
            "niveau_id": str(niveau_id),
            "eleves": eleves,
            "today": timezone.localdate().isoformat(),
        },
    )


# ==========================================================
# ETATS IMPRIMABLES FINANCIERS
# ==========================================================
def _compute_recap_data(rows, metric):
    """
    Calcule les totaux et le taux de recouvrement pour un groupe de lignes.
    Retourne (total_du, total_paye, total_reste, taux_recouvrement)
    """
    if metric == "inscription":
        total_du = sum((r["inscription_du"] for r in rows), Decimal("0"))
        total_paye = sum((r["inscription_paye"] for r in rows), Decimal("0"))
        total_reste = sum((r["inscription_reste"] for r in rows), Decimal("0"))
    elif metric == "versement":
        total_du = sum((r["versement_du"] for r in rows), Decimal("0"))
        total_paye = sum((r["versement_paye"] for r in rows), Decimal("0"))
        total_reste = sum((r["versement_reste"] for r in rows), Decimal("0"))
    else:
        total_du = sum((r["scolarite_du"] for r in rows), Decimal("0"))
        total_paye = sum((r["total_paye"] for r in rows), Decimal("0"))
        total_reste = sum((r["reste_a_payer"] for r in rows), Decimal("0"))

    taux_recouvrement = _calc_taux_recouvrement(total_du, total_paye)
    return total_du, total_paye, total_reste, taux_recouvrement


def _compute_financial_totals(rows):
    inscription_du = sum((r["inscription_du"] for r in rows), Decimal("0"))
    inscription_paye = sum((r["inscription_paye"] for r in rows), Decimal("0"))
    inscription_reste = sum((r["inscription_reste"] for r in rows), Decimal("0"))
    versement_du = sum((r["versement_du"] for r in rows), Decimal("0"))
    versement_paye = sum((r["versement_paye"] for r in rows), Decimal("0"))
    versement_reste = sum((r["versement_reste"] for r in rows), Decimal("0"))
    total_du = inscription_du + versement_du
    total_paye = inscription_paye + versement_paye
    total_reste = inscription_reste + versement_reste
    return {
        "inscription_du": inscription_du,
        "inscription_paye": inscription_paye,
        "inscription_reste": inscription_reste,
        "versement_du": versement_du,
        "versement_paye": versement_paye,
        "versement_reste": versement_reste,
        "total_du": total_du,
        "total_paye": total_paye,
        "total_reste": total_reste,
        "taux_recouvrement": _calc_taux_recouvrement(total_du, total_paye),
    }


def _calc_taux_recouvrement(total_du, total_paye):
    """Calcule le pourcentage de recouvrement."""
    if total_du and total_du > 0:
        return round((total_paye / total_du) * Decimal("100"), 2)
    return Decimal("100")


@login_required
def etats_imprimables(request):
    _check_finances(request)
    ecole = request.ecole
    annee_active = get_annee_active(ecole)
    annee_id = request.GET.get("annee")
    report_type = request.GET.get("type", "inscriptions")
    regroupement = request.GET.get("regroupement", "niveau")
    classe_id = request.GET.get("classe")
    niveau_id = request.GET.get("niveau")
    view_type = request.GET.get("view", "points")  # "points" ou "recap"

    annees_qs = AnneeScolaire.objects.order_by("-libelle")

    if annee_id == "all":
        annee = None
    elif annee_id:
        annee = annees_qs.filter(id=annee_id).first()
    else:
        annee = annee_active or annees_qs.first()

    if not annee and annee_id != "all":
        messages.error(request, "Aucune ann?e scolaire disponible.")
        return redirect("classes:annee_list")

    classes_qs = ecole.classes.filter(is_active=True)
    if annee:
        classes_qs = classes_qs.filter(annee_scolaire=annee)
    classes_qs = classes_qs.select_related("niveau").order_by("libelle")
    niveaux_qs = Niveau.objects.order_by("libelle")
    selected_classe = classes_qs.filter(id=classe_id).first() if classe_id else None
    selected_niveau = niveaux_qs.filter(id=niveau_id).first() if niveau_id else None

    frais_qs = FraisScolarite.objects.filter(ecole=ecole, actif=True)
    if annee:
        frais_qs = frais_qs.filter(annee_scolaire=annee)
    frais_qs = frais_qs.select_related("eleve__classe__niveau", "scolarite", "annee_scolaire").prefetch_related("scolarite__modalites")
    if classe_id:
        frais_qs = frais_qs.filter(eleve__classe_id=classe_id)
    if niveau_id:
        frais_qs = frais_qs.filter(eleve__classe__niveau_id=niveau_id)

    frais_list = list(frais_qs)
    frais_ids = [f.id for f in frais_list]

    paiements_totaux = {}
    paiements_inscription = {}
    paiements_versement = {}
    if frais_ids:
        paiements_base = Paiement.objects.filter(ecole=ecole, frais_id__in=frais_ids)
        if annee:
            paiements_base = paiements_base.filter(annee_scolaire=annee)

        paiements_data = paiements_base.values("frais_id").annotate(
            total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
        )
        paiements_totaux = {row["frais_id"]: row["total"] for row in paiements_data}

        # Repartition fiable par modalite: "versement" vs "non versement"
        lignes_base = PaiementLigne.objects.filter(
            paiement__ecole=ecole,
            paiement__frais_id__in=frais_ids,
        )
        if annee:
            lignes_base = lignes_base.filter(paiement__annee_scolaire=annee)

        paiements_inscription_data = (
            lignes_base.exclude(modalite__libelle__icontains="versement")
            .values("paiement__frais_id")
            .annotate(total=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField()))
        )
        paiements_inscription = {row["paiement__frais_id"]: row["total"] for row in paiements_inscription_data}

        paiements_versement_data = (
            lignes_base.filter(modalite__libelle__icontains="versement")
            .values("paiement__frais_id")
            .annotate(total=Coalesce(Sum("montant_affecte"), Value(0), output_field=DecimalField()))
        )
        paiements_versement = {row["paiement__frais_id"]: row["total"] for row in paiements_versement_data}

    rows_all = []
    for frais in frais_list:
        eleve = frais.eleve
        classe = eleve.classe
        niveau = classe.niveau if classe else None
        modalites = list(frais.scolarite.modalites.order_by("ordre"))

        inscription_du = sum(
            (m.montant for m in modalites if "versement" not in (m.libelle or "").lower()),
            Decimal("0"),
        )
        versement_du = sum(
            (m.montant for m in modalites if "versement" in (m.libelle or "").lower()),
            Decimal("0"),
        )
        total_du = sum((m.montant for m in modalites), Decimal("0"))

        inscription_paye = paiements_inscription.get(frais.id, Decimal("0"))
        versement_paye = paiements_versement.get(frais.id, Decimal("0"))
        total_paye = paiements_totaux.get(frais.id, Decimal("0"))

        inscription_reste = inscription_du - inscription_paye
        versement_reste = versement_du - versement_paye
        scolarite_reste = total_du - total_paye

        if inscription_reste < 0:
            inscription_reste = Decimal("0")
        if versement_reste < 0:
            versement_reste = Decimal("0")
        if scolarite_reste < 0:
            scolarite_reste = Decimal("0")

        row = {
            "nom": f"{eleve.nom} {eleve.prenoms}".strip(),
            "classe": classe.libelle if classe else "Sans classe",
            "niveau": niveau.libelle if niveau else "Sans niveau",
            "annee": frais.annee_scolaire.libelle,
            "frais_label": frais.scolarite.libelle,
            "inscription_du": inscription_du,
            "inscription_paye": inscription_paye,
            "inscription_reste": inscription_reste,
            "inscription_etat": "SOLDE" if inscription_reste == 0 else "NON SOLDE",
            "versement_du": versement_du,
            "versement_paye": versement_paye,
            "versement_reste": versement_reste,
            "versement_etat": "SOLDE" if versement_reste == 0 else "NON SOLDE",
            "scolarite_du": total_du,
            "total_paye": total_paye,
            "reste_a_payer": scolarite_reste,
            "scolarite_etat": "SOLDE" if scolarite_reste == 0 else "NON SOLDE",
        }
        rows_all.append(row)

    if report_type == "inscriptions_soldees":
        report_title_part = "inscriptions soldees"
        metric = "inscription"
        rows = [r for r in rows_all if r["inscription_etat"] == "SOLDE"]
    elif report_type == "inscriptions_non_soldees":
        report_title_part = "inscriptions non soldees"
        metric = "inscription"
        rows = [r for r in rows_all if r["inscription_etat"] == "NON SOLDE"]
    elif report_type == "versements":
        report_title_part = "versements"
        metric = "versement"
        rows = [r for r in rows_all if r["versement_du"] > 0]
    elif report_type == "versements_soldees":
        report_title_part = "versements soldes"
        metric = "versement"
        rows = [r for r in rows_all if r["versement_du"] > 0 and r["versement_etat"] == "SOLDE"]
    elif report_type == "versements_non_soldees":
        report_title_part = "versements non soldes"
        metric = "versement"
        rows = [r for r in rows_all if r["versement_du"] > 0 and r["versement_etat"] == "NON SOLDE"]
    elif report_type == "frais_scolaires":
        report_title_part = "tous les frais scolaires"
        metric = "scolarite"
        rows = rows_all
    elif report_type == "frais_scolaires_soldes":
        report_title_part = "scolarites soldees"
        metric = "scolarite"
        rows = [r for r in rows_all if r["scolarite_etat"] == "SOLDE"]
    elif report_type == "frais_scolaires_non_soldes":
        report_title_part = "scolarites non soldees"
        metric = "scolarite"
        rows = [r for r in rows_all if r["scolarite_etat"] == "NON SOLDE"]
    else:
        report_type = "inscriptions"
        report_title_part = "inscriptions"
        metric = "inscription"
        rows = rows_all

    if view_type == "recap":
        # Mode RECAP : agrégation par niveau / classe
        report_title = f"Recapitulatif des {report_title_part}"

        recap_regroupement = request.GET.get("recap_regroupement", regroupement)
        if recap_regroupement not in ("niveau", "classe"):
            recap_regroupement = "niveau"

        recap_grouped = defaultdict(list)
        for row in rows:
            if recap_regroupement == "classe":
                key = row.get("classe") or "Sans classe"
            else:
                key = row.get("niveau") or "Sans niveau"
            recap_grouped[key].append(row)

        recap_data = []
        for key in sorted(recap_grouped.keys()):
            data_rows = recap_grouped[key]
            total_du, total_paye, total_reste, taux_rec = _compute_recap_data(data_rows, metric)
            recap_data.append({
                "libelle": key,
                "effectif": len(data_rows),
                **_compute_financial_totals(data_rows),
                "total_du": total_du,
                "total_paye": total_paye,
                "total_reste": total_reste,
                "taux_recouvrement": taux_rec,
            })

        global_totals = _compute_financial_totals(rows)
        total_du_global, total_paye_global, total_reste_global, taux_global = _compute_recap_data(rows, metric)
        global_totals.update({
            "metric_du": total_du_global,
            "metric_paye": total_paye_global,
            "metric_reste": total_reste_global,
            "metric_taux": taux_global,
        })
        effectif_global = sum((g["effectif"] for g in recap_data), 0)

        return render(
            request,
            "paiements/etats_imprimables.html",
            {
                "ecole": ecole,
                "annee": annee,
                "annee_label": annee.libelle if annee else "Toutes les annees",
                "annees": annees_qs,
                "report_type": report_type,
                "report_title": report_title,
                "metric": metric,
                "regroupement": regroupement,
                "recap_regroupement": recap_regroupement,
                "annee_id": "all" if annee is None else str(annee.id),
                "classe_id": classe_id or "",
                "niveau_id": niveau_id or "",
                "selected_classe": selected_classe,
                "selected_niveau": selected_niveau,
                "classes": classes_qs,
                "niveaux": niveaux_qs,
                "view_type": "recap",
                "recap_data": recap_data,
                "total_du_global": total_du_global,
                "total_paye_global": total_paye_global,
                "total_reste_global": total_reste_global,
                "taux_recouvrement_global": taux_global,
                "effectif_global": effectif_global,
                "global_totals": global_totals,
            },
        )

    # Mode POINTS (affichage detaille par eleve)
    if report_type == "inscriptions_soldees":
        report_title = "Point des inscriptions soldees"
    elif report_type == "inscriptions_non_soldees":
        report_title = "Point des inscriptions non soldees"
    elif report_type == "versements":
        report_title = "Point des versements"
    elif report_type == "versements_soldees":
        report_title = "Point des versements soldes"
    elif report_type == "versements_non_soldees":
        report_title = "Point des versements non soldes"
    elif report_type == "frais_scolaires":
        report_title = "Point de tous les frais scolaires"
    elif report_type == "frais_scolaires_soldes":
        report_title = "Point des scolarites soldees"
    elif report_type == "frais_scolaires_non_soldes":
        report_title = "Point des scolarites non soldees"
    else:
        report_title = "Point des inscriptions"

    regroupement = request.GET.get("regroupement", "classe")

    grouped_rows = defaultdict(list)
    for row in rows:
        if regroupement == "niveau":
            key = row.get("niveau") or "Sans niveau"
        elif regroupement == "annee":
            key = row.get("annee") or "Sans annee"
        elif regroupement == "global":
            key = "Toutes les annees" if annee is None else f"Toute l'annee {annee.libelle}"
        else:
            regroupement = "classe"
            key = row.get("classe") or "Sans classe"
        grouped_rows[key].append(row)

    grouped_data = []
    total_du_global = Decimal("0")
    total_paye_global = Decimal("0")
    total_reste_global = Decimal("0")
    for key in sorted(grouped_rows.keys()):
        data_rows = sorted(grouped_rows[key], key=lambda r: (r.get("nom") or "").upper())
        total_du, total_paye, total_reste, taux_rec = _compute_recap_data(data_rows, metric)
        grouped_data.append({
            "groupe": key,
            "rows": data_rows,
            "total_du": total_du,
            "total_paye": total_paye,
            "total_reste": total_reste,
            "taux_recouvrement": taux_rec,
        })
        total_du_global += total_du
        total_paye_global += total_paye
        total_reste_global += total_reste

    taux_global = _calc_taux_recouvrement(total_du_global, total_paye_global)
    global_totals = {
        "total_du": total_du_global,
        "total_paye": total_paye_global,
        "total_reste": total_reste_global,
        "taux_recouvrement": taux_global,
    }

    return render(
        request,
        "paiements/etats_imprimables.html",
        {
            "ecole": ecole,
            "annee": annee,
            "annee_label": annee.libelle if annee else "Toutes les annees",
            "annees": annees_qs,
            "report_type": report_type,
            "report_title": report_title,
            "metric": metric,
            "regroupement": regroupement,
            "annee_id": "all" if annee is None else str(annee.id),
            "classe_id": classe_id or "",
            "niveau_id": niveau_id or "",
            "selected_classe": selected_classe,
            "selected_niveau": selected_niveau,
            "classes": classes_qs,
            "niveaux": niveaux_qs,
            "grouped_data": grouped_data,
            "view_type": "points",
            "total_du_global": total_du_global,
            "total_paye_global": total_paye_global,
            "total_reste_global": total_reste_global,
            "taux_recouvrement_global": taux_global,
            "global_totals": global_totals,
        },
    )
