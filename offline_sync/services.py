from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from classes.models import AnneeScolaire, Classe, Periode
from ecoles.models import Ecole, UserEcole
from enseignements.models import (
    AbsenceEleve,
    Cours,
    Enseignant,
    Evaluation,
    FaireCourEns,
    Jour,
    Matiere,
    NoteEvaluation,
    PlageHoraire,
    SouMatiere,
)
from paiements.models import FraisScolarite, ModalitePaiement, Paiement
from paiements.services import repartir_paiement_sur_modalites
from smart_educka.portal_services import teacher_classes_qs, teacher_evaluations_qs, teacher_students_qs
from smart_educka.utils import get_annee_active
from students.models import Eleve

from .models import DeviceClient, OfflinePaymentSyncLog, SyncConflict


def date_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValidationError("Date invalide.")


def decimal_value(value, field_name="montant"):
    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{field_name} invalide.")


def iso(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def money(value):
    if value is None:
        return "0"
    return str(value)


def canonical_payload_hash(payload):
    normalized = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def active_school_from_request(request):
    ecole = getattr(request, "ecole", None)
    if ecole is not None:
        return ecole
    teacher = teacher_from_request(request)
    if teacher is not None:
        return teacher.ecole
    student = getattr(request, "parent_student", None) or getattr(request.user, "parent_access_student", None)
    if student is not None:
        return student.ecole
    return None


def teacher_from_request(request):
    teacher = getattr(request, "teacher_profile", None)
    if teacher is not None:
        return teacher
    return getattr(request.user, "enseignant_profile", None)


def can_manage_finances(request, ecole) -> bool:
    profile = getattr(request.user, "profile", None)
    if request.user.is_superuser or (profile and profile.est_super_admin):
        return True
    membership = getattr(request, "membership", None)
    if membership and membership.ecole_id == ecole.id:
        return bool(membership.peut_gerer_finances or membership.role in {"FONDATEUR", "DIRECTION", "COMPTA"})
    membership = UserEcole.objects.filter(user=request.user, ecole=ecole, actif=True).first()
    return bool(membership and (membership.peut_gerer_finances or membership.role in {"FONDATEUR", "DIRECTION", "COMPTA"}))


def user_role(request):
    teacher = teacher_from_request(request)
    if teacher is not None:
        return "TEACHER"
    if getattr(request, "parent_student", None) or getattr(request.user, "parent_access_student", None):
        return "PARENT"
    membership = getattr(request, "membership", None)
    if membership:
        return membership.role
    if request.user.is_superuser:
        return "SUPERUSER"
    return "USER"


def record_conflict(request, entity_type, payload, reason, server_id=None, local_id=""):
    ecole = active_school_from_request(request)
    safe_payload = json.loads(json.dumps(payload or {}, default=str))
    return SyncConflict.objects.create(
        user=request.user if request.user.is_authenticated else None,
        ecole=ecole,
        entity_type=entity_type,
        local_id=str(local_id or payload.get("local_id") or payload.get("local_entity_id") or ""),
        server_id=str(server_id) if server_id else None,
        payload_json=safe_payload,
        reason=reason,
    )


def serialize_school(ecole: Ecole | None):
    if ecole is None:
        return None
    return {
        "id": ecole.id,
        "nom_ecole": ecole.nom_ecole,
        "nom_reduit": ecole.nom_reduit,
        "code_unique": ecole.code_unique,
        "ville": ecole.ville,
        "contacts_telephoniques": ecole.contacts_telephoniques,
        "email_ecole": ecole.email_ecole,
        "updated_at": iso(getattr(ecole, "date_modification", None)),
    }


def serialize_year(year: AnneeScolaire | None):
    if year is None:
        return None
    return {"id": year.id, "libelle": year.libelle}


def serialize_class(obj: Classe):
    return {
        "id": obj.id,
        "libelle": obj.libelle,
        "niveau_id": obj.niveau_id,
        "niveau": obj.niveau.libelle if obj.niveau_id else "",
        "annee_scolaire_id": obj.annee_scolaire_id,
        "annee_scolaire": obj.annee_scolaire.libelle if obj.annee_scolaire_id else "",
        "is_active": obj.is_active,
    }


def serialize_student(obj: Eleve):
    return {
        "id": obj.id,
        "matricule": obj.matricule,
        "nom": obj.nom,
        "prenoms": obj.prenoms,
        "nom_complet": f"{obj.nom} {obj.prenoms}".strip(),
        "sexe": obj.sexe,
        "classe_id": obj.classe_id,
        "classe": obj.classe.libelle if obj.classe_id else "",
        "ecole_id": obj.ecole_id,
        "montant_scolarite": money(obj.montant_scolarite),
        "updated_at": iso(getattr(obj, "date_modification", None)),
    }


def serialize_teacher(obj: Enseignant):
    return {
        "id": obj.id,
        "nom": obj.nom_ens,
        "prenoms": obj.prenom_ens,
        "nom_complet": f"{obj.nom_ens} {obj.prenom_ens}".strip(),
        "matricule": obj.matricule_ens,
        "matiere_id": obj.matiere_id,
        "user_id": obj.compte_utilisateur_id,
    }


def serialize_subject(obj: Matiere):
    return {"id": obj.id, "libelle": obj.libelle_matiere}


def serialize_subsubject(obj: SouMatiere):
    return {"id": obj.id, "libelle": obj.libelle_soumatiere, "matiere_id": obj.matiere_id}


def serialize_period(obj: Periode):
    return {"id": obj.id, "libelle": obj.libelle, "ordre": obj.ordre}


def serialize_evaluation(obj: Evaluation):
    return {
        "id": obj.id,
        "libelle_evaluation": obj.libelle_evaluation,
        "type_evaluation": obj.type_evaluation,
        "coef_evaluation": money(obj.coef_evaluation),
        "bareme": money(obj.bareme),
        "date_evaluation": iso(obj.date_evaluation),
        "professeur_id": obj.professeur_id,
        "soumatiere_id": obj.soumatiere_id,
        "classe_de_cour_id": obj.classe_de_cour_id,
        "periode_id": obj.periode_id,
        "annee_scolaire_id": obj.annee_scolaire_id,
        "ecole_id": obj.ecole_id,
    }


def serialize_note(obj: NoteEvaluation):
    return {
        "id": obj.id,
        "evaluation_id": obj.evaluation_id,
        "eleve_id": obj.eleve_id,
        "note": money(obj.note),
        "coef_evaluation": money(obj.coef_evaluation),
        "note_coef": money(obj.note_coef),
        "ecole_id": obj.ecole_id,
    }


def serialize_absence(obj: AbsenceEleve):
    return {
        "id": obj.id,
        "annee_scolaire_id": obj.annee_scolaire_id,
        "periode_id": obj.periode_id,
        "classe_de_cour_id": obj.classe_de_cour_id,
        "eleve_id": obj.eleve_id,
        "date_absence": iso(obj.date_absence),
        "heures": money(obj.heures),
        "est_justifiee": obj.est_justifiee,
        "motif": obj.motif,
        "ecole_id": obj.ecole_id,
    }


def serialize_fee(obj: FraisScolarite):
    return {
        "id": obj.id,
        "eleve_id": obj.eleve_id,
        "scolarite_id": obj.scolarite_id,
        "scolarite": obj.scolarite.libelle,
        "annee_scolaire_id": obj.annee_scolaire_id,
        "actif": obj.actif,
    }


def serialize_modality(obj: ModalitePaiement):
    return {
        "id": obj.id,
        "scolarite_id": obj.scolarite_id,
        "libelle": obj.libelle,
        "ordre": obj.ordre,
        "montant": money(obj.montant),
        "date_echeance": iso(obj.date_echeance),
    }


def serialize_payment(obj: Paiement):
    official = official_receipt_number(obj)
    return {
        "id": obj.id,
        "official_receipt_number": official,
        "eleve_id": obj.eleve_id,
        "frais_id": obj.frais_id,
        "annee_scolaire_id": obj.annee_scolaire_id,
        "date_paiement": iso(obj.date_paiement),
        "mode": obj.mode,
        "montant": money(obj.montant),
        "utilisateur_id": obj.utilisateur_id,
    }


def serialize_course(obj: Cours):
    return {
        "id": obj.id,
        "libelle_cour": obj.libelle_cour,
        "classe_id": obj.classe_de_cour_id,
        "classe": obj.classe_de_cour.libelle if obj.classe_de_cour_id else "",
        "enseignant_id": obj.enseignant_id,
        "matiere_id": obj.matiere_id,
        "matiere": obj.matiere.libelle_matiere if obj.matiere_id else "",
        "jour_id": obj.jour_id,
        "jour": obj.jour.jour if obj.jour_id else "",
        "plage_horaire_id": obj.plage_horaire_id,
        "plage_horaire": str(obj.plage_horaire) if obj.plage_horaire_id else "",
        "updated_at": iso(obj.updated_at),
    }


def payment_balances(ecole, annee, student_ids=None):
    frais_qs = FraisScolarite.objects.filter(ecole=ecole, annee_scolaire=annee, actif=True).select_related("scolarite", "eleve")
    if student_ids is not None:
        frais_qs = frais_qs.filter(eleve_id__in=student_ids)
    rows = []
    for frais in frais_qs:
        total_du = frais.scolarite.modalites.aggregate(
            total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
        )["total"] or Decimal("0")
        total_paye = Paiement.objects.filter(ecole=ecole, annee_scolaire=annee, frais=frais).aggregate(
            total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
        )["total"] or Decimal("0")
        reste = max(total_du - total_paye, Decimal("0"))
        rows.append(
            {
                "eleve_id": frais.eleve_id,
                "frais_id": frais.id,
                "scolarite_id": frais.scolarite_id,
                "total_du": money(total_du),
                "total_paye": money(total_paye),
                "reste_a_payer": money(reste),
                "label": f"{frais.eleve.nom} {frais.eleve.prenoms}".strip(),
            }
        )
    return rows


def bootstrap_payload(request):
    ecole = active_school_from_request(request)
    if ecole is None:
        raise PermissionDenied("Aucune ecole active.")

    active_year = get_annee_active(ecole)
    role = user_role(request)
    teacher = teacher_from_request(request)
    parent_student = getattr(request, "parent_student", None) or getattr(request.user, "parent_access_student", None)

    if role == "TEACHER" and teacher is not None:
        classes_qs = teacher_classes_qs(teacher)
        students_qs = teacher_students_qs(teacher)
        evaluations_qs = teacher_evaluations_qs(teacher)
        class_ids = list(classes_qs.values_list("id", flat=True))
        student_ids = list(students_qs.values_list("id", flat=True))
        subject_ids = set(
            Cours.objects.filter(ecole=ecole, classe_de_cour_id__in=class_ids, matiere__isnull=False).values_list("matiere_id", flat=True)
        )
        subject_ids.update(
            FaireCourEns.objects.filter(classe_de_cour_id__in=class_ids, matiere__isnull=False).values_list("matiere_id", flat=True)
        )
        subjects_qs = Matiere.objects.filter(id__in=subject_ids).order_by("libelle_matiere")
        subsubjects_qs = SouMatiere.objects.filter(matiere_id__in=subject_ids).order_by("libelle_soumatiere")
        notes_qs = NoteEvaluation.objects.filter(ecole=ecole, evaluation__in=evaluations_qs).select_related("evaluation", "eleve")
        absences_qs = AbsenceEleve.objects.filter(ecole=ecole, eleve_id__in=student_ids)
        courses_qs = Cours.objects.filter(ecole=ecole, classe_de_cour_id__in=class_ids).select_related(
            "classe_de_cour", "enseignant", "matiere", "jour", "plage_horaire"
        )
        teachers_qs = Enseignant.objects.filter(pk=teacher.pk)
    elif role == "PARENT" and parent_student is not None:
        classes_qs = Classe.objects.filter(pk=parent_student.classe_id).select_related("niveau", "annee_scolaire")
        students_qs = Eleve.objects.filter(pk=parent_student.pk).select_related("classe")
        evaluations_qs = Evaluation.objects.filter(ecole=ecole, classe_de_cour=parent_student.classe).select_related(
            "classe_de_cour", "soumatiere", "periode", "annee_scolaire", "professeur"
        )
        notes_qs = NoteEvaluation.objects.filter(ecole=ecole, eleve=parent_student).select_related("evaluation", "eleve")
        absences_qs = AbsenceEleve.objects.filter(ecole=ecole, eleve=parent_student)
        subject_ids = list(evaluations_qs.values_list("soumatiere__matiere_id", flat=True).distinct())
        subjects_qs = Matiere.objects.filter(id__in=subject_ids).order_by("libelle_matiere")
        subsubjects_qs = SouMatiere.objects.filter(matiere_id__in=subject_ids).order_by("libelle_soumatiere")
        courses_qs = Cours.objects.filter(ecole=ecole, classe_de_cour=parent_student.classe).select_related(
            "classe_de_cour", "enseignant", "matiere", "jour", "plage_horaire"
        )
        teachers_qs = Enseignant.objects.filter(ecole=ecole, evaluations__in=evaluations_qs).distinct()
    else:
        classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).select_related("niveau", "annee_scolaire")
        if active_year:
            classes_qs = classes_qs.filter(annee_scolaire=active_year)
        students_qs = Eleve.objects.filter(ecole=ecole).select_related("classe")
        if active_year:
            students_qs = students_qs.filter(classe__annee_scolaire=active_year)
        evaluations_qs = Evaluation.objects.filter(ecole=ecole).select_related(
            "classe_de_cour", "soumatiere", "periode", "annee_scolaire", "professeur"
        )
        if active_year:
            evaluations_qs = evaluations_qs.filter(annee_scolaire=active_year)
        notes_qs = NoteEvaluation.objects.filter(ecole=ecole, evaluation__in=evaluations_qs).select_related("evaluation", "eleve")
        absences_qs = AbsenceEleve.objects.filter(ecole=ecole).select_related("eleve", "classe_de_cour", "periode")
        if active_year:
            absences_qs = absences_qs.filter(annee_scolaire=active_year)
        subjects_qs = Matiere.objects.order_by("libelle_matiere")
        subsubjects_qs = SouMatiere.objects.select_related("matiere").order_by("libelle_soumatiere")
        courses_qs = Cours.objects.filter(ecole=ecole).select_related("classe_de_cour", "enseignant", "matiere", "jour", "plage_horaire")
        if active_year:
            courses_qs = courses_qs.filter(classe_de_cour__annee_scolaire=active_year)
        teachers_qs = Enseignant.objects.filter(ecole=ecole).order_by("nom_ens", "prenom_ens")

    student_ids = list(students_qs.values_list("id", flat=True))
    fees_qs = FraisScolarite.objects.filter(ecole=ecole, eleve_id__in=student_ids, actif=True).select_related("scolarite", "annee_scolaire")
    if active_year:
        fees_qs = fees_qs.filter(annee_scolaire=active_year)
    scolarite_ids = list(fees_qs.values_list("scolarite_id", flat=True).distinct())
    modalities_qs = ModalitePaiement.objects.filter(ecole=ecole, scolarite_id__in=scolarite_ids).order_by("scolarite_id", "ordre")
    payments_qs = Paiement.objects.filter(ecole=ecole, eleve_id__in=student_ids).select_related("frais", "annee_scolaire")
    if active_year:
        payments_qs = payments_qs.filter(annee_scolaire=active_year)

    return {
        "server_time": timezone.now().isoformat(),
        "role": role,
        "school_info": serialize_school(ecole),
        "active_school_year": serialize_year(active_year),
        "school_years": [serialize_year(year) for year in AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct()],
        "classes": [serialize_class(obj) for obj in classes_qs],
        "students": [serialize_student(obj) for obj in students_qs],
        "teachers": [serialize_teacher(obj) for obj in teachers_qs],
        "subjects": [serialize_subject(obj) for obj in subjects_qs],
        "subsubjects": [serialize_subsubject(obj) for obj in subsubjects_qs],
        "periods": [serialize_period(obj) for obj in Periode.objects.filter(ecole=ecole).order_by("ordre")],
        "evaluations": [serialize_evaluation(obj) for obj in evaluations_qs],
        "notes": [serialize_note(obj) for obj in notes_qs],
        "absences": [serialize_absence(obj) for obj in absences_qs],
        "fees": [serialize_fee(obj) for obj in fees_qs],
        "payment_modalities": [serialize_modality(obj) for obj in modalities_qs],
        "payment_balances": payment_balances(ecole, active_year, student_ids) if active_year else [],
        "payments": [serialize_payment(obj) for obj in payments_qs],
        "payment_modes": [{"id": key, "label": label} for key, label in Paiement.MODE_CHOICES],
        "cashbox": {"id": f"CAISSE-{ecole.id}", "label": f"Caisse {ecole.nom_reduit or ecole.nom_ecole}"},
        "authorized_users": [
            {"id": user_ecole.user_id, "username": user_ecole.user.username, "role": user_ecole.role}
            for user_ecole in UserEcole.objects.filter(ecole=ecole, actif=True).select_related("user")
        ],
        "timetable_cache": {
            "courses": [serialize_course(obj) for obj in courses_qs],
            "days": [{"id": obj.id, "jour": obj.jour, "ordre": obj.ordre_jour} for obj in Jour.objects.all()],
            "slots": [
                {
                    "id": obj.id,
                    "plage_horaire": str(obj),
                    "heure_debut": iso(obj.heure_debut),
                    "heure_fin": iso(obj.heure_fin),
                    "ordre": obj.ordre_creneau,
                }
                for obj in PlageHoraire.objects.filter(ecole=ecole, actif=True).order_by("ordre_creneau", "heure_debut")
            ],
        },
    }


def official_receipt_number(payment):
    school_code = getattr(payment.ecole, "code_unique", "") or f"ECOLE{payment.ecole_id}"
    return f"REC-{school_code}-{payment.id:06d}"


def payment_rest_to_pay(ecole, annee, frais):
    total_du = frais.scolarite.modalites.aggregate(
        total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["total"] or Decimal("0")
    total_paye = Paiement.objects.filter(ecole=ecole, annee_scolaire=annee, frais=frais).aggregate(
        total=Coalesce(Sum("montant"), Value(0), output_field=DecimalField())
    )["total"] or Decimal("0")
    return max(total_du - total_paye, Decimal("0"))


def sync_offline_payment_payload(request, payload):
    ecole = active_school_from_request(request)
    if ecole is None:
        raise PermissionDenied("Aucune ecole active.")
    if not can_manage_finances(request, ecole):
        raise PermissionDenied("Utilisateur non autorise a synchroniser les paiements.")

    provisional = str(payload.get("provisional_receipt_number") or "").strip()
    if not provisional:
        raise ValidationError("Numero de recu provisoire manquant.")

    payload_hash = str(payload.get("payload_hash") or "").strip() or canonical_payload_hash(payload)
    existing = OfflinePaymentSyncLog.objects.filter(provisional_receipt_number=provisional).first()
    if existing is None:
        existing = OfflinePaymentSyncLog.objects.filter(payload_hash=payload_hash).first()
    if existing and existing.server_payment_id:
        return {
            "status": "DUPLICATE",
            "message": "Paiement deja synchronise.",
            "server_payment_id": existing.server_payment_id,
            "official_receipt_number": existing.official_receipt_number,
            "provisional_receipt_number": existing.provisional_receipt_number,
        }

    amount = decimal_value(payload.get("montant"), "montant")
    if amount <= 0:
        raise ValidationError("Le montant doit etre positif.")

    device_id = str(payload.get("device_id") or "").strip()
    caisse = str(payload.get("caisse_id") or payload.get("caisse") or "").strip()
    if not device_id:
        raise ValidationError("Device ID manquant.")
    if not caisse:
        raise ValidationError("Caisse manquante.")

    DeviceClient.objects.update_or_create(
        device_id=device_id,
        defaults={
            "nom_poste": str(payload.get("nom_poste") or device_id)[:120],
            "caisse": caisse[:80],
            "ecole": ecole,
            "user": request.user,
            "actif": True,
        },
    )

    annee = get_annee_active(ecole)
    if payload.get("annee_scolaire_id"):
        annee = AnneeScolaire.objects.filter(pk=payload.get("annee_scolaire_id"), ecoles__ecole=ecole).first() or annee
    if annee is None:
        raise ValidationError("Aucune annee scolaire active.")

    eleve = Eleve.objects.filter(pk=payload.get("id_eleve") or payload.get("eleve_id"), ecole=ecole).select_related("classe").first()
    if eleve is None:
        raise ValidationError("Eleve introuvable dans cette ecole.")

    mode = str(payload.get("mode_paiement") or payload.get("mode") or "ESPECES").upper()
    valid_modes = {key for key, _ in Paiement.MODE_CHOICES}
    if mode not in valid_modes:
        raise ValidationError("Mode de paiement invalide.")

    frais = FraisScolarite.objects.filter(ecole=ecole, eleve=eleve, annee_scolaire=annee, actif=True).select_related("scolarite").first()
    if frais is None:
        raise ValidationError("Aucun frais scolaire actif pour cet eleve.")

    modalite_id = payload.get("modalite_paiement") or payload.get("modalite_paiement_id")
    if modalite_id:
        modalite_ok = ModalitePaiement.objects.filter(pk=modalite_id, ecole=ecole, scolarite=frais.scolarite).exists()
        if not modalite_ok:
            raise ValidationError("Modalite de paiement invalide.")

    log_defaults = {
        "device_id": device_id,
        "caisse": caisse,
        "user": request.user,
        "ecole": ecole,
        "annee_scolaire": annee,
        "eleve": eleve,
        "montant": amount,
        "payload_hash": payload_hash,
        "status": "RECEIVED",
        "error_message": "",
    }
    try:
        log, _ = OfflinePaymentSyncLog.objects.get_or_create(
            provisional_receipt_number=provisional,
            defaults=log_defaults,
        )
    except IntegrityError:
        log = OfflinePaymentSyncLog.objects.filter(payload_hash=payload_hash).first()
        if log and log.server_payment_id:
            return {
                "status": "DUPLICATE",
                "message": "Paiement deja synchronise.",
                "server_payment_id": log.server_payment_id,
                "official_receipt_number": log.official_receipt_number,
                "provisional_receipt_number": log.provisional_receipt_number,
            }
        raise

    rest = payment_rest_to_pay(ecole, annee, frais)
    if amount > rest:
        reason = f"Montant superieur au solde restant. Solde restant: {rest}."
        log.status = "CONFLICT"
        log.error_message = reason
        log.save(update_fields=["status", "error_message"])
        record_conflict(request, "PAYMENT", payload, reason, local_id=provisional)
        return {
            "status": "CONFLICT",
            "message": reason,
            "provisional_receipt_number": provisional,
        }

    with transaction.atomic():
        payment = Paiement.objects.create(
            ecole=ecole,
            annee_scolaire=annee,
            eleve=eleve,
            frais=frais,
            montant=amount,
            mode=mode,
            libelle=str(payload.get("type_paiement") or "Paiement scolarite")[:120],
            date_paiement=date_value(payload.get("date_paiement_local")) or timezone.localdate(),
            utilisateur=request.user,
        )
        repartir_paiement_sur_modalites(payment)
        official = official_receipt_number(payment)
        log.server_payment = payment
        log.status = "SYNCED"
        log.official_receipt_number = official
        log.error_message = ""
        log.validated_at = timezone.now()
        log.save(update_fields=["server_payment", "status", "official_receipt_number", "error_message", "validated_at"])

    return {
        "status": "SYNCED",
        "message": "Paiement synchronise.",
        "server_payment_id": payment.id,
        "official_receipt_number": official,
        "provisional_receipt_number": provisional,
    }


def sync_evaluation(request, payload):
    teacher = teacher_from_request(request)
    if teacher is None:
        raise PermissionDenied("Seul un professeur peut synchroniser une evaluation.")
    ecole = teacher.ecole
    active_year = get_annee_active(ecole)
    if active_year is None:
        raise ValidationError("Aucune annee scolaire active.")

    classes = teacher_classes_qs(teacher)
    classe = classes.filter(pk=payload.get("classe_de_cour_id") or payload.get("classe_de_cour")).first()
    if classe is None:
        raise PermissionDenied("Classe non autorisee pour ce professeur.")

    soumatiere = SouMatiere.objects.filter(pk=payload.get("soumatiere_id") or payload.get("soumatiere")).select_related("matiere").first()
    periode = Periode.objects.filter(pk=payload.get("periode_id") or payload.get("periode"), ecole=ecole).first()
    if soumatiere is None or periode is None:
        raise ValidationError("Sous-matiere ou periode invalide.")

    if not Cours.objects.filter(ecole=ecole, classe_de_cour=classe, matiere=soumatiere.matiere, enseignant=teacher).exists():
        raise PermissionDenied("Ce professeur n'enseigne pas cette matiere dans cette classe.")

    defaults = {
        "type_evaluation": payload.get("type_evaluation") or "DEVOIR",
        "coef_evaluation": decimal_value(payload.get("coef_evaluation") or 1, "coefficient"),
        "bareme": decimal_value(payload.get("bareme") or 20, "bareme"),
        "professeur": teacher,
        "ecole": ecole,
    }
    obj, created = Evaluation.objects.update_or_create(
        ecole=ecole,
        annee_scolaire=active_year,
        periode=periode,
        classe_de_cour=classe,
        soumatiere=soumatiere,
        libelle_evaluation=str(payload.get("libelle_evaluation") or "").strip(),
        date_evaluation=date_value(payload.get("date_evaluation")) or timezone.localdate(),
        defaults=defaults,
    )
    return {
        "status": "SYNCED" if created else "DUPLICATE",
        "server_id": obj.id,
        "server_evaluation_id": obj.id,
        "message": "Evaluation synchronisee." if created else "Evaluation deja presente, reference serveur retournee.",
    }


def sync_grades(request, payload, local_mapping=None):
    teacher = teacher_from_request(request)
    if teacher is None:
        raise PermissionDenied("Seul un professeur peut synchroniser des notes.")
    ecole = teacher.ecole
    evaluation_id = payload.get("evaluation_id") or payload.get("server_evaluation_id")
    if not evaluation_id and local_mapping:
        evaluation_id = local_mapping.get(payload.get("local_evaluation_id") or payload.get("evaluation_local_id"))
    evaluation = teacher_evaluations_qs(teacher).filter(pk=evaluation_id).first()
    if evaluation is None:
        raise ValidationError("Evaluation introuvable ou non autorisee.")

    rows = payload.get("notes") or payload.get("rows") or []
    if not rows and payload.get("eleve_id"):
        rows = [{"eleve_id": payload.get("eleve_id"), "note": payload.get("note")}]
    allowed_students = teacher_students_qs(teacher, [evaluation.classe_de_cour_id])
    synced_ids = []
    for row in rows:
        if row.get("note") in (None, ""):
            continue
        eleve = allowed_students.filter(pk=row.get("eleve_id")).first()
        if eleve is None:
            raise PermissionDenied("Un eleve n'est pas autorise pour cette evaluation.")
        note_value = decimal_value(row.get("note"), "note")
        if note_value < 0 or note_value > evaluation.bareme:
            raise ValidationError("Note hors bareme.")
        note, _ = NoteEvaluation.objects.update_or_create(
            evaluation=evaluation,
            eleve=eleve,
            defaults={"ecole": ecole, "note": note_value},
        )
        synced_ids.append(note.id)
    return {"status": "SYNCED", "server_id": evaluation.id, "note_ids": synced_ids, "message": "Notes synchronisees."}


def sync_absences(request, payload):
    teacher = teacher_from_request(request)
    ecole = active_school_from_request(request)
    if ecole is None:
        raise PermissionDenied("Aucune ecole active.")
    active_year = get_annee_active(ecole)
    if active_year is None:
        raise ValidationError("Aucune annee scolaire active.")
    if teacher is not None:
        classe = teacher_classes_qs(teacher).filter(pk=payload.get("classe_de_cour_id") or payload.get("classe_id")).first()
        students_qs = teacher_students_qs(teacher, [classe.id]) if classe else Eleve.objects.none()
    else:
        classe = Classe.objects.filter(pk=payload.get("classe_de_cour_id") or payload.get("classe_id"), ecole=ecole).first()
        students_qs = Eleve.objects.filter(ecole=ecole, classe=classe)
    if classe is None:
        raise PermissionDenied("Classe non autorisee.")

    periode = Periode.objects.filter(pk=payload.get("periode_id"), ecole=ecole).first()
    if periode is None:
        raise ValidationError("Periode invalide.")
    absence_date = date_value(payload.get("date_absence")) or timezone.localdate()
    rows = payload.get("absences") or payload.get("rows") or []
    synced_ids = []
    for row in rows:
        eleve = students_qs.filter(pk=row.get("eleve_id")).first()
        if eleve is None:
            raise PermissionDenied("Un eleve n'est pas autorise pour cette absence.")
        raw_hours = row.get("heures")
        if raw_hours in (None, ""):
            AbsenceEleve.objects.filter(
                ecole=ecole,
                annee_scolaire=active_year,
                periode=periode,
                classe_de_cour=classe,
                eleve=eleve,
                date_absence=absence_date,
            ).delete()
            continue
        hours = decimal_value(raw_hours, "heures")
        if hours < 0 or hours > 24:
            raise ValidationError("Heures d'absence invalides.")
        absence, _ = AbsenceEleve.objects.update_or_create(
            ecole=ecole,
            annee_scolaire=active_year,
            periode=periode,
            classe_de_cour=classe,
            eleve=eleve,
            date_absence=absence_date,
            defaults={
                "heures": hours,
                "est_justifiee": bool(row.get("est_justifiee")),
                "motif": str(row.get("motif") or "")[:255],
            },
        )
        synced_ids.append(absence.id)
    return {"status": "SYNCED", "server_id": classe.id, "absence_ids": synced_ids, "message": "Absences synchronisees."}
