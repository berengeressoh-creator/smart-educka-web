from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.mail import EmailMultiAlternatives
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone

from classes.models import Classe
from ecoles.models import DemandeDevis, UserEcole
from enseignements.models import Bulletin, Enseignant
from paiements.models import FraisScolarite, Paiement
from smart_educka.utils import get_annee_active
from students.models import Eleve


logger = logging.getLogger(__name__)


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return date(y, m, 1)


def _pct(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((part / total) * 100, 1)


@dataclass
class KPI:
    eleves: int = 0
    enseignants: int = 0
    filles: int = 0
    garcons: int = 0
    eleves_affectes: int = 0
    eleves_non_affectes: int = 0
    nouveaux_eleves_mois: int = 0
    classes: int = 0
    eleves_classes: int = 0
    capacite_totale: int = 0
    taux_occupation: str = "-"
    paiements_mois: int = 0
    montant_encaisse: int = 0
    impayes: int = 0
    scolarites_non_soldees: int = 0
    scolarites_soldees: int = 0
    relances: int = 0


@login_required
def dashboard(request):
    if getattr(request, "portal_role", None) == "TEACHER":
        return redirect("teacher_dashboard")
    if getattr(request, "portal_role", None) == "PARENT":
        return redirect("parent_dashboard")

    ecole_active = getattr(request, "ecole", None)
    membership = None

    kpis = KPI()
    recent_activity: list[dict[str, Any]] = []
    top_eleves: list[Any] = []
    top_eleves_periode_label = "-"
    payments_chart = {"labels": [], "values": []}
    gender_chart = {"labels": ["Garçons", "Filles"], "values": [0, 0]}
    affectation_chart = {"labels": ["Affectés", "Non affectés"], "values": [0, 0]}
    gender_stats = {
        "garcons": {"count": 0, "rate": 0.0},
        "filles": {"count": 0, "rate": 0.0},
    }
    affectation_stats = {
        "affectes": {"count": 0, "rate": 0.0},
        "non_affectes": {"count": 0, "rate": 0.0},
    }
    last_update = timezone.now().strftime("%d/%m/%Y %H:%M")

    base_context = {
        "kpis": kpis.__dict__,
        "recent_activity": recent_activity,
        "top_eleves": top_eleves,
        "top_eleves_periode_label": top_eleves_periode_label,
        "chart": payments_chart,
        "gender_chart": gender_chart,
        "affectation_chart": affectation_chart,
        "gender_stats": gender_stats,
        "affectation_stats": affectation_stats,
        "last_update": last_update,
        "membership": membership,
    }

    if not ecole_active:
        return render(request, "dashboard.html", base_context)

    membership = UserEcole.objects.filter(user=request.user, ecole=ecole_active, actif=True).first()
    base_context["membership"] = membership

    annee = get_annee_active(ecole_active)
    if not annee:
        return render(request, "dashboard.html", base_context)

    today = timezone.localdate()
    mois_start = _month_start(today)
    mois_next = _add_months(mois_start, 1)

    paiements_qs = Paiement.objects.filter(ecole=ecole_active, annee_scolaire=annee)
    classes_qs = Classe.objects.filter(ecole=ecole_active, annee_scolaire=annee, is_active=True)
    frais_qs = FraisScolarite.objects.filter(ecole=ecole_active, annee_scolaire=annee, actif=True)

    eleves_annee_qs = (
        Eleve.objects.filter(ecole=ecole_active)
        .filter(
            Q(classe__annee_scolaire=annee)
            | Q(paiements__ecole=ecole_active, paiements__annee_scolaire=annee)
        )
        .distinct()
    )
    eleves_total = eleves_annee_qs.count()
    filles_total = eleves_annee_qs.filter(sexe="F").count()
    garcons_total = eleves_annee_qs.filter(sexe="M").count()

    affectes_total = eleves_annee_qs.filter(statut__in=["AFFECTE", "PRISE_CHARGE_A"]).count()
    non_affectes_total = max(eleves_total - affectes_total, 0)

    enseignants_total = (
        Enseignant.objects.filter(
            ecole=ecole_active,
            faire_cours__classe_de_cour__annee_scolaire=annee,
        )
        .distinct()
        .count()
    )

    nouveaux_mois = (
        Eleve.objects.filter(ecole=ecole_active)
        .filter(
            paiements__ecole=ecole_active,
            paiements__annee_scolaire=annee,
            paiements__date_paiement__gte=mois_start,
            paiements__date_paiement__lt=mois_next,
        )
        .distinct()
        .count()
    )

    nb_classes = classes_qs.count()
    capacite_totale = int(classes_qs.aggregate(s=Coalesce(Sum("capacite_max"), Value(0)))["s"] or 0)
    eleves_classes_total = eleves_annee_qs.filter(classe__annee_scolaire=annee).distinct().count()
    taux_occupation = f"{_pct(eleves_classes_total, capacite_totale):.1f}%" if capacite_totale > 0 else "-"

    paiements_mois_qs = paiements_qs.filter(date_paiement__gte=mois_start, date_paiement__lt=mois_next)
    paiements_mois = paiements_mois_qs.count()

    montant_encaisse_dec = (
        paiements_mois_qs.aggregate(
            total=Coalesce(
                Sum("montant"),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=12, decimal_places=0),
            )
        )["total"]
        or Decimal("0")
    )
    montant_encaisse = int(montant_encaisse_dec)

    total_du_dec = (
        frais_qs.aggregate(
            total=Coalesce(
                Sum("scolarite__montant_total"),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=12, decimal_places=0),
            )
        )["total"]
        or Decimal("0")
    )

    total_paye_dec = (
        Paiement.objects.filter(ecole=ecole_active, annee_scolaire=annee, frais__in=frais_qs).aggregate(
            total=Coalesce(
                Sum("montant"),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=12, decimal_places=0),
            )
        )["total"]
        or Decimal("0")
    )

    impayes_dec = total_du_dec - total_paye_dec
    if impayes_dec < 0:
        impayes_dec = Decimal("0")
    impayes = int(impayes_dec)

    paye_expr = Coalesce(
        Sum("paiements__montant"),
        Value(Decimal("0")),
        output_field=DecimalField(max_digits=12, decimal_places=0),
    )
    reste_expr = ExpressionWrapper(
        F("scolarite__montant_total") - paye_expr,
        output_field=DecimalField(max_digits=12, decimal_places=0),
    )
    relances = frais_qs.annotate(reste=reste_expr).filter(reste__gt=0).count()
    total_scolarites = frais_qs.count()
    scolarites_soldees = max(total_scolarites - relances, 0)

    start_6 = _add_months(mois_start, -5)
    end_6 = mois_next
    monthly_qs = (
        paiements_qs.filter(date_paiement__gte=start_6, date_paiement__lt=end_6)
        .annotate(m=TruncMonth("date_paiement"))
        .values("m")
        .annotate(
            total=Coalesce(
                Sum("montant"),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=12, decimal_places=0),
            )
        )
        .order_by("m")
    )

    month_to_total: dict[str, int] = {}
    for row in monthly_qs:
        month_value = row["m"]
        if hasattr(month_value, "date"):
            month_value = month_value.date()
        key = f"{month_value.year:04d}-{month_value.month:02d}"
        month_to_total[key] = int(row["total"] or 0)

    labels: list[str] = []
    values: list[int] = []
    month_cursor = start_6
    mois_fr = ["janv.", "fevr.", "mars", "avr.", "mai", "juin", "juil.", "aout", "sept.", "oct.", "nov.", "dec."]
    for _ in range(6):
        key = f"{month_cursor.year:04d}-{month_cursor.month:02d}"
        labels.append(f"{mois_fr[month_cursor.month - 1]} {month_cursor.year}")
        values.append(month_to_total.get(key, 0))
        month_cursor = _add_months(month_cursor, 1)
    payments_chart = {"labels": labels, "values": values}

    recent_activity = []
    for paiement in paiements_qs.select_related("eleve", "utilisateur").order_by("-date_paiement", "-id")[:10]:
        recent_activity.append(
            {
                "date": paiement.date_paiement.strftime("%d/%m/%Y"),
                "type": "Paiement",
                "detail": f"{paiement.eleve} • {paiement.mode}",
                "montant": int(paiement.montant) if paiement.montant is not None else "-",
                "user": getattr(paiement.utilisateur, "username", "-"),
            }
        )

    latest_periode_id = (
        Bulletin.objects.filter(ecole=ecole_active, annee_scolaire=annee)
        .order_by("-periode__ordre", "-id")
        .values_list("periode_id", flat=True)
        .first()
    )

    if latest_periode_id:
        top_eleves_periode_label = (
            Bulletin.objects.filter(ecole=ecole_active, annee_scolaire=annee, periode_id=latest_periode_id)
            .values_list("periode__libelle", flat=True)
            .first()
            or "-"
        )
        top_eleves = list(
            Bulletin.objects.filter(ecole=ecole_active, annee_scolaire=annee, periode_id=latest_periode_id)
            .select_related("eleve", "classe_de_cour")
            .order_by("-moy_generale", "eleve__nom", "eleve__prenoms")[:5]
        )

    gender_stats = {
        "garcons": {"count": garcons_total, "rate": _pct(garcons_total, eleves_total)},
        "filles": {"count": filles_total, "rate": _pct(filles_total, eleves_total)},
    }
    affectation_stats = {
        "affectes": {"count": affectes_total, "rate": _pct(affectes_total, eleves_total)},
        "non_affectes": {"count": non_affectes_total, "rate": _pct(non_affectes_total, eleves_total)},
    }
    gender_chart = {"labels": ["Garçons", "Filles"], "values": [garcons_total, filles_total]}
    affectation_chart = {
        "labels": ["Affectés", "Non affectés"],
        "values": [affectes_total, non_affectes_total],
    }

    kpis = KPI(
        eleves=eleves_total,
        enseignants=enseignants_total,
        filles=filles_total,
        garcons=garcons_total,
        eleves_affectes=affectes_total,
        eleves_non_affectes=non_affectes_total,
        nouveaux_eleves_mois=nouveaux_mois,
        classes=nb_classes,
        eleves_classes=eleves_classes_total,
        capacite_totale=capacite_totale,
        taux_occupation=taux_occupation,
        paiements_mois=paiements_mois,
        montant_encaisse=montant_encaisse,
        impayes=impayes,
        scolarites_non_soldees=relances,
        scolarites_soldees=scolarites_soldees,
        relances=relances,
    )

    return render(
        request,
        "dashboard.html",
        {
            "kpis": kpis.__dict__,
            "recent_activity": recent_activity,
            "top_eleves": top_eleves,
            "top_eleves_periode_label": top_eleves_periode_label,
            "chart": payments_chart,
            "gender_chart": gender_chart,
            "affectation_chart": affectation_chart,
            "gender_stats": gender_stats,
            "affectation_stats": affectation_stats,
            "last_update": last_update,
            "membership": membership,
        },
    )


def _cors_origin_for_request(request):
    origin = request.headers.get("Origin", "")
    if origin and origin in settings.SITE_CONTACT_ALLOWED_ORIGINS:
        return origin
    return ""


def _apply_site_contact_cors(request, response):
    origin = _cors_origin_for_request(request)
    if origin:
        response["Access-Control-Allow-Origin"] = origin
        response["Vary"] = "Origin"
    response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    response["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@csrf_exempt
def site_quote_request_api(request):
    if request.method == "OPTIONS":
        return _apply_site_contact_cors(request, HttpResponse(status=204))

    if request.method != "POST":
        return _apply_site_contact_cors(
            request,
            JsonResponse({"ok": False, "message": "Methode non autorisee."}, status=405),
        )

    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return _apply_site_contact_cors(
                request,
                JsonResponse({"ok": False, "message": "Payload JSON invalide."}, status=400),
            )
    else:
        payload = request.POST.dict()

    data = {
        "nom_complet": (payload.get("name") or payload.get("nom_complet") or "").strip(),
        "structure": (payload.get("company") or payload.get("structure") or "").strip(),
        "email": (payload.get("email") or "").strip(),
        "besoin_principal": (payload.get("need") or payload.get("besoin_principal") or "").strip(),
        "message": (payload.get("message") or "").strip(),
    }

    missing_fields = [
        label
        for key, label in (
            ("nom_complet", "nom complet"),
            ("structure", "structure"),
            ("email", "email"),
            ("besoin_principal", "besoin principal"),
            ("message", "message"),
        )
        if not data[key]
    ]
    if missing_fields:
        return _apply_site_contact_cors(
            request,
            JsonResponse(
                {
                    "ok": False,
                    "message": "Veuillez renseigner tous les champs obligatoires.",
                    "missing_fields": missing_fields,
                },
                status=400,
            ),
        )

    demande = DemandeDevis.objects.create(
        **data,
        origine_ip=request.META.get("HTTP_X_FORWARDED_FOR", request.META.get("REMOTE_ADDR", "")).split(",")[0].strip() or None,
        user_agent=request.META.get("HTTP_USER_AGENT", ""),
    )

    internal_sent = False
    ack_sent = False
    email_errors = []

    recipients = [email for email in settings.SITE_CONTACT_NOTIFICATION_EMAILS if email]
    if recipients:
        try:
            internal_email = EmailMultiAlternatives(
                subject=f"[Site Samol] Nouvelle demande de devis - {demande.besoin_principal}",
                body=(
                    "Une nouvelle demande de devis a ete envoyee depuis le site Samol Technologies.\n\n"
                    f"Nom complet : {demande.nom_complet}\n"
                    f"Structure : {demande.structure}\n"
                    f"Email : {demande.email}\n"
                    f"Besoin principal : {demande.besoin_principal}\n"
                    f"Message :\n{demande.message}\n"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=recipients,
                reply_to=[demande.email],
            )
            internal_email.send(fail_silently=False)
            internal_sent = True
        except Exception as exc:
            logger.exception("Envoi email interne devis echoue")
            email_errors.append(f"notification_interne: {exc}")

    try:
        ack_email = EmailMultiAlternatives(
            subject="Votre demande a bien ete recue - Samol Technologies",
            body=(
                f"Bonjour {demande.nom_complet},\n\n"
                "Nous avons bien recu votre demande. Notre equipe vous recontactera rapidement.\n\n"
                f"Besoin principal : {demande.besoin_principal}\n"
                f"Structure : {demande.structure}\n\n"
                "Samol Technologies"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[demande.email],
        )
        ack_email.send(fail_silently=False)
        ack_sent = True
    except Exception as exc:
        logger.exception("Envoi accuse de reception devis echoue")
        email_errors.append(f"accuse_reception: {exc}")

    demande.notification_envoyee = internal_sent
    demande.accuse_reception_envoye = ack_sent
    demande.erreur_email = " | ".join(email_errors)
    if internal_sent or ack_sent:
        demande.date_notification = timezone.now()
    demande.save(
        update_fields=[
            "notification_envoyee",
            "accuse_reception_envoye",
            "erreur_email",
            "date_notification",
            "date_modification",
        ]
    )

    return _apply_site_contact_cors(
        request,
        JsonResponse(
            {
                "ok": True,
                "message": "Votre demande a bien ete enregistree. Nous vous recontacterons rapidement.",
                "stored": True,
                "email_notification_sent": internal_sent,
                "email_ack_sent": ack_sent,
            },
            status=201,
        ),
    )


def satech_site(request):
    return render(request, "satech_site.html")


def satech_public_asset(request, asset_name: str):
    safe_name = Path(unquote(asset_name)).name
    asset_path = settings.BASE_DIR / "static" / "satech_public" / safe_name

    if not asset_path.exists() or not asset_path.is_file():
        raise Http404("Asset introuvable")

    return FileResponse(asset_path.open("rb"))

