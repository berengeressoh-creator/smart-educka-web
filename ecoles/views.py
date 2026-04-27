from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .models import DemandeDevis, Ecole, UserEcole, UserProfile


def _est_super(user):
    return user.is_superuser or (hasattr(user, "profile") and getattr(user.profile, "est_super_admin", False))


def _ecoles_accessibles(user):
    """Retourne les ecoles accessibles a cet utilisateur."""
    if _est_super(user):
        return Ecole.objects.filter(is_active=True).order_by("nom_ecole")

    return (
        Ecole.objects.filter(
            is_active=True,
            utilisateurs__user=user,
            utilisateurs__actif=True,
        )
        .distinct()
        .order_by("nom_ecole")
    )


@login_required
def selectionner_ecole(request):
    ecoles = _ecoles_accessibles(request.user)

    if not ecoles.exists():
        return render(request, "ecoles/selectionner_ecole.html", {"ecoles": ecoles})

    if ecoles.count() == 1 and request.method == "GET":
        ecole = ecoles.first()
        request.session["active_ecole_id"] = ecole.id
        request.session.modified = True
        return redirect("dashboard")

    if request.method == "POST":
        ecole_id = request.POST.get("ecole_id")
        if not ecole_id:
            messages.error(request, "Veuillez choisir une ecole.")
            return redirect("ecoles:selectionner_ecole")

        ecole = get_object_or_404(Ecole, id=ecole_id, is_active=True)

        if not _est_super(request.user):
            ok = UserEcole.objects.filter(user=request.user, ecole=ecole, actif=True).exists()
            if not ok:
                messages.error(request, "Vous n'avez pas acces a cette ecole.")
                return redirect("ecoles:selectionner_ecole")

        request.session["active_ecole_id"] = ecole.id
        request.session.modified = True
        return redirect("dashboard")

    return render(request, "ecoles/selectionner_ecole.html", {"ecoles": ecoles})


@login_required
def activer_ecole(request, ecole_id):
    ecole = get_object_or_404(Ecole, id=ecole_id, is_active=True)

    if not _est_super(request.user):
        ok = UserEcole.objects.filter(user=request.user, ecole=ecole, actif=True).exists()
        if not ok:
            messages.error(request, "Vous n'avez pas acces a cette ecole.")
            return redirect("ecoles:selectionner_ecole")

    request.session["active_ecole_id"] = ecole.id
    request.session.modified = True
    messages.success(request, f"Ecole activee : {ecole.nom_ecole}")
    return redirect("dashboard")


@login_required
def config_view(request):
    return render(request, "ecoles/config.html")


@login_required
def update_profile_photo(request):
    if request.method != "POST":
        return redirect("dashboard")

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    photo = request.FILES.get("photo")

    if photo:
        profile.photo = photo
        profile.save(update_fields=["photo"])
        messages.success(request, "Photo de profil mise a jour.")
    else:
        messages.error(request, "Aucune photo selectionnee.")

    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or reverse("dashboard")
    return redirect(next_url)


@login_required
def demandes_devis_list(request):
    queryset = DemandeDevis.objects.all()

    search = (request.GET.get("q") or "").strip()
    statut = (request.GET.get("statut") or "").strip()
    besoin = (request.GET.get("besoin") or "").strip()

    if search:
        queryset = queryset.filter(
            Q(nom_complet__icontains=search)
            | Q(structure__icontains=search)
            | Q(email__icontains=search)
            | Q(message__icontains=search)
        )

    if statut:
        queryset = queryset.filter(statut=statut)

    if besoin:
        queryset = queryset.filter(besoin_principal=besoin)

    besoins = (
        DemandeDevis.objects.order_by("besoin_principal")
        .values_list("besoin_principal", flat=True)
        .distinct()
    )

    return render(
        request,
        "ecoles/demandes_devis_list.html",
        {
            "demandes": queryset,
            "search": search,
            "statut": statut,
            "besoin": besoin,
            "besoins": besoins,
            "total": queryset.count(),
            "nouveaux": DemandeDevis.objects.filter(statut="NOUVELLE").count(),
        },
    )
