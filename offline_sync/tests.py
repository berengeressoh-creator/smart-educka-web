from decimal import Decimal
from datetime import time

from django.contrib.auth.models import User
from django.test import TestCase

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau, Periode
from ecoles.models import Ecole, UserEcole
from enseignements.models import Cours, Enseignant, Jour, Matiere, PlageHoraire, SouMatiere
from paiements.models import FraisScolarite, ModalitePaiement, Paiement, Scolarite
from students.models import Eleve

from .models import OfflinePaymentSyncLog, SyncConflict


class OfflineSyncFixtureMixin:
    def setUp(self):
        self.ecole = Ecole.objects.create(nom_ecole="College PWA", code_unique="PWA")
        self.annee = AnneeScolaire.objects.create(libelle="2025-2026")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)
        self.niveau = Niveau.objects.create(libelle="6e")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e A",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.periode = Periode.objects.create(ecole=self.ecole, libelle="Trimestre 1", ordre=1)
        self.student = Eleve.objects.create(
            ecole=self.ecole,
            classe=self.classe,
            matricule="E001",
            nom="Kouame",
            prenoms="Aya",
            sexe="F",
        )

        self.finance_user = User.objects.create_user("compta", password="pass")
        UserEcole.objects.create(
            user=self.finance_user,
            ecole=self.ecole,
            role="COMPTA",
            peut_gerer_finances=True,
            actif=True,
        )
        self.scolarite = Scolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau,
            libelle="Scolarite 6e",
            montant_total=Decimal("1000"),
        )
        self.modalite = ModalitePaiement.objects.create(
            ecole=self.ecole,
            scolarite=self.scolarite,
            libelle="Inscription",
            ordre=1,
            montant=Decimal("1000"),
        )
        self.frais = FraisScolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            eleve=self.student,
            scolarite=self.scolarite,
            actif=True,
        )

        self.teacher_user = User.objects.create_user("prof", password="pass")
        UserEcole.objects.create(user=self.teacher_user, ecole=self.ecole, role="PROF", actif=True)
        self.matiere = Matiere.objects.create(libelle_matiere="Mathematiques")
        self.soumatiere = SouMatiere.objects.create(matiere=self.matiere, libelle_soumatiere="Algebre")
        self.teacher = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="P001",
            nom_ens="Nguessan",
            prenom_ens="Paul",
            matiere=self.matiere,
            compte_utilisateur=self.teacher_user,
        )
        self.jour, _ = Jour.objects.get_or_create(jour="Lundi", defaults={"ordre_jour": 1})
        self.slot = PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(8, 0),
            heure_fin=time(9, 0),
            ordre_creneau=1,
        )
        Cours.objects.create(
            libelle_cour="Maths 6e A",
            enseignant=self.teacher,
            classe_de_cour=self.classe,
            plage_horaire=self.slot,
            jour=self.jour,
            ecole=self.ecole,
            matiere=self.matiere,
        )

    def login_with_school(self, user):
        self.client.login(username=user.username, password="pass")
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()


class PwaEndpointTests(TestCase):
    def test_manifest_and_service_worker_are_available(self):
        manifest = self.client.get("/manifest.json")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.json()["short_name"], "Smart-Educka")

        service_worker = self.client.get("/service-worker.js")
        self.assertEqual(service_worker.status_code, 200)
        self.assertContains(service_worker, "smart-educka-pwa-v1")
        self.assertEqual(service_worker["Service-Worker-Allowed"], "/")


class OfflinePaymentSyncTests(OfflineSyncFixtureMixin, TestCase):
    def test_offline_payment_sync_is_idempotent(self):
        self.login_with_school(self.finance_user)
        payload = {
            "provisional_receipt_number": "PROV-CAISSE01-DEV01-20260424-0001",
            "payload_hash": "hash-payment-1",
            "id_eleve": self.student.id,
            "montant": "500",
            "mode_paiement": "ESPECES",
            "type_paiement": "Paiement scolarite",
            "caisse_id": "CAISSE01",
            "device_id": "DEV01",
            "annee_scolaire_id": self.annee.id,
            "date_paiement_local": "2026-04-24",
        }

        response = self.client.post("/api/offline-payments/sync/", payload, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "SYNCED")
        self.assertEqual(Paiement.objects.count(), 1)

        duplicate = self.client.post("/api/offline-payments/sync/", payload, content_type="application/json")
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["status"], "DUPLICATE")
        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(OfflinePaymentSyncLog.objects.get().status, "SYNCED")

    def test_offline_payment_conflict_when_amount_exceeds_balance(self):
        self.login_with_school(self.finance_user)
        payload = {
            "provisional_receipt_number": "PROV-CAISSE01-DEV01-20260424-0002",
            "payload_hash": "hash-payment-conflict",
            "id_eleve": self.student.id,
            "montant": "1500",
            "mode_paiement": "ESPECES",
            "caisse_id": "CAISSE01",
            "device_id": "DEV01",
            "annee_scolaire_id": self.annee.id,
        }

        response = self.client.post("/api/offline-payments/sync/", payload, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "CONFLICT")
        self.assertEqual(Paiement.objects.count(), 0)
        self.assertEqual(SyncConflict.objects.filter(entity_type="PAYMENT", status="OPEN").count(), 1)


class GenericSyncPushTests(OfflineSyncFixtureMixin, TestCase):
    def test_teacher_can_sync_evaluation_grades_and_absences(self):
        self.login_with_school(self.teacher_user)
        payload = {
            "operations": [
                {
                    "operation_id": "op-eval-1",
                    "operation_type": "CREATE",
                    "entity_type": "EVALUATION",
                    "local_entity_id": "local-eval-1",
                    "payload_json": {
                        "local_id": "local-eval-1",
                        "libelle_evaluation": "Devoir offline",
                        "type_evaluation": "DEVOIR",
                        "date_evaluation": "2026-04-24",
                        "classe_de_cour_id": self.classe.id,
                        "soumatiere_id": self.soumatiere.id,
                        "periode_id": self.periode.id,
                        "coef_evaluation": "1",
                        "bareme": "20",
                    },
                },
                {
                    "operation_id": "op-grade-1",
                    "operation_type": "CREATE",
                    "entity_type": "GRADE",
                    "local_entity_id": "local-grade-1",
                    "payload_json": {
                        "local_evaluation_id": "local-eval-1",
                        "notes": [{"eleve_id": self.student.id, "note": "15"}],
                    },
                },
                {
                    "operation_id": "op-absence-1",
                    "operation_type": "CREATE",
                    "entity_type": "ABSENCE",
                    "local_entity_id": "local-absence-1",
                    "payload_json": {
                        "classe_id": self.classe.id,
                        "periode_id": self.periode.id,
                        "date_absence": "2026-04-24",
                        "absences": [{"eleve_id": self.student.id, "heures": "2", "est_justifiee": False, "motif": "Maladie"}],
                    },
                },
            ]
        }

        response = self.client.post("/api/sync/push/", payload, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        statuses = [item["status"] for item in response.json()["results"]]
        self.assertEqual(statuses, ["SYNCED", "SYNCED", "SYNCED"])
        self.assertEqual(self.student.notes_evaluations.count(), 1)
        self.assertEqual(self.student.absences.count(), 1)
