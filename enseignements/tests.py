from decimal import Decimal
from datetime import date, time

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau, Periode, SalleDeCours
from ecoles.models import Ecole, UserEcole
from paiements.models import FraisScolarite, Scolarite
from students.models import Eleve

from ecoles.models import FonctionAdmin

from .forms import ManualPointageForm
from .models import (
    AbsenceEleve,
    AffectationNiveauEnseignant,
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    Bulletin,
    ConfigurationPedagogiqueMatiere,
    Cours,
    DisponibiliteProfesseur,
    Evaluation,
    Enseignant,
    FaireCourEns,
    HoraireOfficielNiveau,
    Jour,
    Matiere,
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
)
from .services.official_hours import load_official_hours_to_level_requirements
from .services.pedagogical_rules import get_pedagogical_block_rule
from .services.timetable_generator import generate_timetable




class TauxEnseignantSettingsViewTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(nom_ecole="College Taux", code_unique="TAUX")
        self.annee = AnneeScolaire.objects.create(libelle="2025-2026")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)
        self.user = User.objects.create_user("gestionnaire", password="pass")
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)
        self.client.login(username="gestionnaire", password="pass")
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_page_shows_permanent_and_vacataire_tabs(self):
        response = self.client.get(reverse("enseignements:taux_enseignant_settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Prof permanents")
        self.assertContains(response, "Prof vacataires")

    def test_can_create_vacataire_and_permanent_rates_from_single_page(self):
        url = reverse("enseignements:taux_enseignant_settings")

        vacataire_response = self.client.post(
            url,
            {
                "taux_type": "vacataire",
                "tab": "vacataires",
                "vacataire-libelle": "Vacataire standard",
                "vacataire-montant_taux_horaire": "2500",
                "vacataire-taxe_prelever_pourcentage": "5",
                "vacataire-annee_scolaire": self.annee.id,
                "vacataire-actif": "on",
            },
        )
        self.assertRedirects(vacataire_response, f"{url}?tab=vacataires")
        self.assertTrue(TauxHoraire.objects.filter(ecole=self.ecole, libelle="Vacataire standard").exists())

        permanent_response = self.client.post(
            url,
            {
                "taux_type": "permanent",
                "tab": "permanents",
                "permanent-libelle": "Permanent standard",
                "permanent-montant_heure_supplementaire": "3000",
                "permanent-taxe_pourcentage": "3",
                "permanent-annee_scolaire": self.annee.id,
                "permanent-actif": "on",
            },
        )
        self.assertRedirects(permanent_response, f"{url}?tab=permanents")
        self.assertTrue(TauxPermanent.objects.filter(ecole=self.ecole, libelle="Permanent standard").exists())


class ManualPointageFormTests(SimpleTestCase):
    def test_rejects_start_date_outside_selected_month(self):
        form = ManualPointageForm(
            data={
                "mois_pointage": "2026-03",
                "date_debut": "2026-04-01",
                "date_fin": "2026-03-31",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["date_debut"], ["La date de debut doit appartenir au mois concerne."])

    def test_rejects_end_date_outside_selected_month(self):
        form = ManualPointageForm(
            data={
                "mois_pointage": "2026-03",
                "date_debut": "2026-03-01",
                "date_fin": "2026-04-05",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["date_fin"], ["La date de fin doit appartenir au mois concerne."])

class PointageSalaireSyncTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(
            nom_ecole="College Test",
            code_unique="TEST-SALAIRES",
        )
        self.annee = AnneeScolaire.objects.create(libelle="2025-2026")
        self.enseignant = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-001",
            nom_ens="ACHY",
            prenom_ens="KOREKI JEAN-EUDES",
            type_prof_en_texte="Vacataire",
        )
        self.taux_horaire = TauxHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            libelle="Vacataire 1500",
            montant_taux_horaire=Decimal("1500"),
            taxe_prelever_pourcentage=Decimal("0"),
            actif=True,
        )
        self.salaire = SalaireEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            enseignant=self.enseignant,
            taux_horaire=self.taux_horaire,
            mois_salaire="2026-03",
            type_prof="Vacataire",
        )

    def test_pointage_updates_refresh_salary_hours(self):
        pointage_1 = Pointage.objects.create(
            ecole=self.ecole,
            enseignant=self.enseignant,
            mois_pointage="2026-03",
            date_debut="2026-03-02",
            date_fin="2026-03-12",
            nbre_heure=Decimal("12"),
            libelle_annee_scolaire=self.annee.libelle,
        )
        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("12"))
        self.assertEqual(self.salaire.montant_brut, Decimal("18000"))

        pointage_2 = Pointage.objects.create(
            ecole=self.ecole,
            enseignant=self.enseignant,
            mois_pointage="2026-03",
            date_debut="2026-03-15",
            date_fin="2026-03-20",
            nbre_heure=Decimal("14"),
            libelle_annee_scolaire=self.annee.libelle,
        )
        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("26"))
        self.assertEqual(self.salaire.montant_brut, Decimal("39000"))

        pointage_2.nbre_heure = Decimal("10")
        pointage_2.save()
        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("22"))

        pointage_2.mois_pointage = "2026-04"
        pointage_2.combo_mois = "2026-04"
        pointage_2.save()
        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("12"))

        pointage_1.delete()
        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("0"))


class PlanningConflictTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin-planning", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Planning",
            code_unique="TEST-PLANNING",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee = AnneeScolaire.objects.create(libelle="2026-2027")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)
        self.niveau = Niveau.objects.create(libelle="6e")

        self.salle_a = SalleDeCours.objects.create(ecole=self.ecole, libelle="Salle A")
        self.salle_b = SalleDeCours.objects.create(ecole=self.ecole, libelle="Salle B")

        self.classe_a = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e A",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            salle=self.salle_a,
        )
        self.classe_b = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e B",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            salle=self.salle_b,
        )

        self.matiere_math = Matiere.objects.create(libelle_matiere="Mathematiques")
        self.matiere_fr = Matiere.objects.create(libelle_matiere="Francais")

        self.prof_shared = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-PL-001",
            nom_ens="Kouassi",
            prenom_ens="Aime",
            matiere=self.matiere_math,
            type_prof_en_texte="Permanent",
        )
        self.prof_other = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-PL-002",
            nom_ens="Yao",
            prenom_ens="Mireille",
            matiere=self.matiere_fr,
            type_prof_en_texte="Permanent",
        )

        FaireCourEns.objects.create(
            annee_scolaire=self.annee.libelle,
            enseignant=self.prof_shared,
            classe_de_cour=self.classe_a,
            matiere=self.matiere_math,
        )
        FaireCourEns.objects.create(
            annee_scolaire=self.annee.libelle,
            enseignant=self.prof_shared,
            classe_de_cour=self.classe_b,
            matiere=self.matiere_math,
        )
        FaireCourEns.objects.create(
            annee_scolaire=self.annee.libelle,
            enseignant=self.prof_other,
            classe_de_cour=self.classe_b,
            matiere=self.matiere_fr,
        )

        self.jour_lundi, _ = Jour.objects.get_or_create(jour="Lundi")
        self.plage = PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(7, 30),
            heure_fin=time(9, 30),
        )

        self.cours_a = Cours.objects.create(
            libelle_cour="Mathematiques 6e A",
            enseignant=self.prof_shared,
            classe_de_cour=self.classe_a,
            plage_horaire=self.plage,
            jour=self.jour_lundi,
            ecole=self.ecole,
            salle_de_cour=self.salle_a,
            matiere=self.matiere_math,
            libelle_annee_scolaire=self.annee.libelle,
        )
        self.cours_b = Cours.objects.create(
            libelle_cour="Francais 6e B",
            enseignant=self.prof_other,
            classe_de_cour=self.classe_b,
            plage_horaire=self.plage,
            jour=self.jour_lundi,
            ecole=self.ecole,
            salle_de_cour=self.salle_b,
            matiere=self.matiere_fr,
            libelle_annee_scolaire=self.annee.libelle,
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_update_slot_rejects_teacher_conflict_on_same_timeslot(self):
        response = self.client.post(
            reverse("enseignements:planning_cours"),
            {
                "action": "update_slot",
                "classe": self.classe_b.id,
                "cours_id": self.cours_b.id,
                "matiere_id": self.matiere_math.id,
                "enseignant_id": self.prof_shared.id,
                "salle_id": self.salle_b.id,
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Ce professeur a deja cours en 6e A", response.json()["error"])
        self.cours_b.refresh_from_db()
        self.assertEqual(self.cours_b.enseignant_id, self.prof_other.id)

    def test_update_slot_rejects_room_conflict_on_same_timeslot(self):
        response = self.client.post(
            reverse("enseignements:planning_cours"),
            {
                "action": "update_slot",
                "classe": self.classe_b.id,
                "cours_id": self.cours_b.id,
                "matiere_id": self.matiere_fr.id,
                "enseignant_id": self.prof_other.id,
                "salle_id": self.salle_a.id,
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Cette salle est deja utilisee par la classe 6e A", response.json()["error"])
        self.cours_b.refresh_from_db()
        self.assertEqual(self.cours_b.salle_de_cour_id, self.salle_b.id)


class TimetableGenerationServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="generator-user", password="secret123")
        self.ecole = Ecole.objects.create(nom_ecole="College EDT", code_unique="TEST-EDT")
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)
        self.annee = AnneeScolaire.objects.create(libelle="2032-2033")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)
        self.niveau = Niveau.objects.create(libelle="3e")
        self.salle = SalleDeCours.objects.create(ecole=self.ecole, libelle="Salle EDT")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="3e A",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            salle=self.salle,
            is_active=True,
        )
        self.matiere = Matiere.objects.create(libelle_matiere="Histoire")
        self.prof = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-GEN-001",
            nom_ens="Niamke",
            prenom_ens="Paul",
            matiere=self.matiere,
            type_prof_en_texte="Permanent",
        )
        self.jour_lundi, _ = Jour.objects.get_or_create(jour="Lundi", defaults={"ordre_jour": 1})
        self.jour_mardi, _ = Jour.objects.get_or_create(jour="Mardi", defaults={"ordre_jour": 2})
        self.plage_1 = PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(7, 30),
            heure_fin=time(8, 30),
            ordre_creneau=1,
        )
        self.plage_2 = PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(8, 30),
            heure_fin=time(9, 30),
            ordre_creneau=2,
        )
        FaireCourEns.objects.create(
            annee_scolaire=self.annee.libelle,
            enseignant=self.prof,
            classe_de_cour=self.classe,
            coef_matiere=1,
            nombre_heures_par_semaine=2,
            actif=True,
        )

    def test_generate_timetable_places_blocks_and_creates_log(self):
        report = generate_timetable(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            classes=[self.classe],
            dry_run=False,
            cree_par=self.user,
        )

        self.assertEqual(report["placed_count"], 2)
        self.assertEqual(report["unplaced_count"], 0)
        self.assertIsNotNone(report["log"])
        rows = Cours.objects.filter(ecole=self.ecole, classe_de_cour=self.classe, matiere=self.matiere)
        self.assertEqual(rows.count(), 2)
        self.assertTrue(all(row.genere_automatiquement for row in rows))

    def test_generate_timetable_reports_unplaced_when_teacher_unavailable(self):
        for jour in Jour.objects.all():
            for plage in (self.plage_1, self.plage_2):
                DisponibiliteProfesseur.objects.create(
                    ecole=self.ecole,
                    annee_scolaire=self.annee,
                    professeur=self.prof,
                    jour=jour,
                    plage_horaire=plage,
                    disponible=False,
                )

        report = generate_timetable(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            classes=[self.classe],
            dry_run=True,
        )

        self.assertEqual(report["placed_count"], 0)
        self.assertEqual(report["unplaced_count"], 2)
        self.assertIn("Professeur indisponible", report["unplaced"][0]["raison"])


class TimetableGenerationNewRulesTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(nom_ecole="College Regles EDT", code_unique="TEST-EDT-RULES")
        self.annee = AnneeScolaire.objects.create(libelle="2033-2034")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)
        self.niveau_6e = Niveau.objects.create(libelle="6e EDT")
        self.niveau_5e = Niveau.objects.create(libelle="5e EDT")
        self.classe_6e_a = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e EDT A",
            niveau=self.niveau_6e,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.classe_6e_b = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e EDT B",
            niveau=self.niveau_6e,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.matiere = Matiere.objects.create(libelle_matiere="Sciences EDT")
        self.prof_6e = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-6E",
            nom_ens="N'Guessan",
            prenom_ens="Awa",
            matiere=self.matiere,
        )
        self.prof_5e = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-5E",
            nom_ens="Kone",
            prenom_ens="Ali",
            matiere=self.matiere,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=self.prof_6e,
            niveau=self.niveau_6e,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=self.prof_5e,
            niveau=self.niveau_5e,
        )
        self.jour_lundi, _ = Jour.objects.get_or_create(jour="Lundi", defaults={"ordre_jour": 1})
        for index in range(1, 4):
            PlageHoraire.objects.create(
                ecole=self.ecole,
                annee_scolaire=self.annee,
                heure_debut=time(7 + index, 0),
                heure_fin=time(8 + index, 0),
                ordre_creneau=index,
            )

    def test_class_override_has_priority_over_level_need(self):
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=1,
        )
        BesoinHoraireClasse.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            classe=self.classe_6e_b,
            matiere=self.matiere,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, dry_run=False)

        self.assertEqual(report["unplaced_count"], 0)
        self.assertEqual(
            Cours.objects.filter(ecole=self.ecole, classe_de_cour=self.classe_6e_a, matiere=self.matiere).count(),
            1,
        )
        self.assertEqual(
            Cours.objects.filter(ecole=self.ecole, classe_de_cour=self.classe_6e_b, matiere=self.matiere).count(),
            2,
        )

    def test_teacher_must_be_assigned_to_class_level(self):
        AffectationNiveauEnseignant.objects.filter(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=self.prof_6e,
            niveau=self.niveau_6e,
        ).delete()
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=1,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 0)
        self.assertEqual(report["unplaced_count"], 1)
        self.assertIn("Aucun professeur", report["unplaced"][0]["raison"])

    def test_teacher_weekly_volume_limits_generation(self):
        self.prof_6e.volume_horaire = Decimal("1")
        self.prof_6e.save(update_fields=["volume_horaire"])
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 1)
        self.assertEqual(report["unplaced_count"], 1)
        self.assertIn("Volume horaire", report["unplaced"][0]["raison"])

    def test_saturday_is_unavailable_by_default(self):
        Jour.objects.all().delete()
        Jour.objects.create(jour="Samedi", ordre_jour=6)
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=1,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 0)
        self.assertEqual(report["unplaced_count"], 1)
        self.assertIn("indisponible", report["unplaced"][0]["raison"].lower())

    def test_generation_prefers_teacher_main_subject_over_secondary_subject(self):
        matiere_histoire = Matiere.objects.create(libelle_matiere="Histoire EDT")
        prof_principal = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-HIST-1",
            nom_ens="Bamba",
            prenom_ens="Rita",
            matiere=matiere_histoire,
        )
        prof_secondaire = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-HIST-2",
            nom_ens="Soro",
            prenom_ens="Moussa",
            matiere=self.matiere,
            autre_matiere_1=matiere_histoire,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=prof_principal,
            niveau=self.niveau_6e,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=prof_secondaire,
            niveau=self.niveau_6e,
        )
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=matiere_histoire,
            nombre_heures=1,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 1)
        self.assertEqual(report["placements"][0]["professeur"].id, prof_principal.id)

    def test_generation_does_not_assign_teacher_on_secondary_subject(self):
        matiere_edhc = Matiere.objects.create(libelle_matiere="EDHC EDT")
        prof_math = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-MATH-MAIN",
            nom_ens="Achy",
            prenom_ens="Jean-Eudes",
            matiere=self.matiere,
            autre_matiere_1=matiere_edhc,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=prof_math,
            niveau=self.niveau_6e,
        )
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=matiere_edhc,
            nombre_heures=1,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 0)
        self.assertEqual(report["unplaced_count"], 1)
        self.assertIn("Aucun professeur", report["unplaced"][0]["raison"])

    def test_generation_keeps_single_teacher_per_class_subject(self):
        prof_6e_bis = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-6E-BIS",
            nom_ens="Yao",
            prenom_ens="Mariam",
            matiere=self.matiere,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=prof_6e_bis,
            niveau=self.niveau_6e,
        )
        self.prof_6e.volume_horaire = Decimal("1")
        self.prof_6e.save(update_fields=["volume_horaire"])
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 1)
        self.assertEqual(report["unplaced_count"], 1)
        self.assertEqual({item["professeur"].id for item in report["placements"]}, {self.prof_6e.id})
        self.assertIn("Volume horaire", report["unplaced"][0]["raison"])

    def test_generation_prioritizes_two_consecutive_hours_for_target_subjects_from_4eme(self):
        niveau_4e = Niveau.objects.create(libelle="4eme EDT")
        classe_4e = Classe.objects.create(
            ecole=self.ecole,
            libelle="4e EDT A",
            niveau=niveau_4e,
            annee_scolaire=self.annee,
            is_active=True,
        )
        matiere_math = Matiere.objects.create(libelle_matiere="Mathématique")
        prof_math = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-RULE-MATH-4E",
            nom_ens="Yao",
            prenom_ens="Nadia",
            matiere=matiere_math,
        )
        AffectationNiveauEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            professeur=prof_math,
            niveau=niveau_4e,
        )
        ConfigurationPedagogiqueMatiere.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=niveau_4e,
            matiere=matiere_math,
            duree_seance_preferee=2,
            bloc_consecutif_obligatoire=False,
            decoupage_autorise=True,
        )
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=niveau_4e,
            matiere=matiere_math,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[classe_4e], dry_run=True)

        self.assertEqual(report["placed_count"], 2)
        self.assertEqual(len(report["placements"]), 2)
        self.assertEqual(report["placements"][0]["jour"].id, report["placements"][1]["jour"].id)
        self.assertEqual(report["placements"][1]["plage"].ordre_creneau - report["placements"][0]["plage"].ordre_creneau, 1)
        self.assertEqual(report["placements"][0]["placement_mode"], "bloc_2h")
        self.assertEqual(report["placements"][1]["placement_mode"], "bloc_2h")

    def test_pedagogical_rule_defaults_to_simple_hour_when_missing(self):
        rule = get_pedagogical_block_rule(
            self.annee,
            self.niveau_6e,
            self.matiere,
            ecole=self.ecole,
        )

        self.assertEqual(rule.preferred_duration, 1)
        self.assertFalse(rule.consecutive_block_required)
        self.assertTrue(rule.splitting_allowed)

    def test_two_hour_rule_can_fallback_to_split_when_no_consecutive_block_exists(self):
        Jour.objects.all().delete()
        Jour.objects.create(jour="Lundi", ordre_jour=1)
        PlageHoraire.objects.filter(ecole=self.ecole, annee_scolaire=self.annee).delete()
        PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(8, 0),
            heure_fin=time(9, 0),
            ordre_creneau=1,
        )
        PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(10, 0),
            heure_fin=time(11, 0),
            ordre_creneau=3,
        )
        ConfigurationPedagogiqueMatiere.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            duree_seance_preferee=2,
            bloc_consecutif_obligatoire=False,
            decoupage_autorise=True,
        )
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 2)
        self.assertEqual([item["placement_mode"] for item in report["placements"]], ["decoupe", "decoupe"])

    def test_two_hour_rule_reports_unplaced_when_block_is_obligatory(self):
        Jour.objects.all().delete()
        Jour.objects.create(jour="Lundi", ordre_jour=1)
        PlageHoraire.objects.filter(ecole=self.ecole, annee_scolaire=self.annee).delete()
        PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(8, 0),
            heure_fin=time(9, 0),
            ordre_creneau=1,
        )
        PlageHoraire.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            heure_debut=time(10, 0),
            heure_fin=time(11, 0),
            ordre_creneau=3,
        )
        ConfigurationPedagogiqueMatiere.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            duree_seance_preferee=2,
            bloc_consecutif_obligatoire=True,
            decoupage_autorise=False,
        )
        BesoinHoraireNiveau.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau_6e,
            matiere=self.matiere,
            nombre_heures=2,
        )

        report = generate_timetable(ecole=self.ecole, annee_scolaire=self.annee, classes=[self.classe_6e_a], dry_run=True)

        self.assertEqual(report["placed_count"], 0)
        self.assertEqual(report["unplaced_count"], 2)
        self.assertIn("bloc obligatoire", report["unplaced"][0]["raison"].lower())


class PermanentSalaireCalculationTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(
            nom_ecole="College Permanent",
            code_unique="TEST-PERMANENT",
        )
        self.annee = AnneeScolaire.objects.create(libelle="2026-2027")
        self.enseignant = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="PERM-001",
            nom_ens="AMANI",
            prenom_ens="KOFFI DIEUDONNE LATAS",
            type_prof_en_texte="Permanent",
            volume_horaire=Decimal("10"),
            salaire_fixe=Decimal("100000"),
        )
        self.taux_permanent = TauxPermanent.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            libelle="Permanent 2000",
            montant_heure_supplementaire=Decimal("2000"),
            taxe_pourcentage=Decimal("10"),
            actif=True,
        )
        self.salaire = SalaireEnseignant.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            enseignant=self.enseignant,
            taux_permanent=self.taux_permanent,
            mois_salaire="2026-03",
            type_prof="Permanent",
        )

    def test_permanent_uses_volume_horaire_for_extra_hours_and_tax(self):
        Pointage.objects.create(
            ecole=self.ecole,
            enseignant=self.enseignant,
            mois_pointage="2026-03",
            date_debut="2026-03-01",
            date_fin="2026-03-31",
            nbre_heure=Decimal("14"),
            libelle_annee_scolaire=self.annee.libelle,
        )

        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("14"))
        self.assertEqual(self.salaire.heure_supplementaire, Decimal("4"))
        self.assertEqual(self.salaire.montant_heure_supplementaire, Decimal("8000"))
        self.assertEqual(self.salaire.taxe_preleve, Decimal("800"))
        self.assertEqual(self.salaire.montant_net, Decimal("107200"))

    def test_permanent_keeps_negative_extra_hours_visible_without_tax(self):
        Pointage.objects.create(
            ecole=self.ecole,
            enseignant=self.enseignant,
            mois_pointage="2026-03",
            date_debut="2026-03-01",
            date_fin="2026-03-31",
            nbre_heure=Decimal("8"),
            libelle_annee_scolaire=self.annee.libelle,
        )

        self.salaire.refresh_from_db()
        self.assertEqual(self.salaire.total_heures_effectuees, Decimal("8"))
        self.assertEqual(self.salaire.heure_supplementaire, Decimal("-2"))
        self.assertEqual(self.salaire.montant_heure_supplementaire, Decimal("-4000"))
        self.assertEqual(self.salaire.taxe_preleve, Decimal("0"))
        self.assertEqual(self.salaire.montant_net, Decimal("96000"))


class PersonnelAdminSalaireTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(
            nom_ecole="College Admin",
            code_unique="TEST-ADMIN-SALARY",
        )
        self.annee = AnneeScolaire.objects.create(libelle="2027-2028")
        self.fonction = FonctionAdmin.objects.create(
            ecole=self.ecole,
            libelle_fonction="Gerant",
            salaire_base=Decimal("200000"),
            annee_scolaire=self.annee,
            actif=True,
        )
        self.personnel = PersonnelAdministratif.objects.create(
            ecole=self.ecole,
            matricule_personnel="ADM-001",
            nom_personnel="KONAN",
            prenoms_personnel="YOCOLY DESIRE GERVAIS",
            fonction_admin=self.fonction,
            actif=True,
        )

    def test_personnel_admin_salary_recalculation(self):
        salaire = SalairePersonnelAdministratif.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            personnel=self.personnel,
            mois_salaire="2026-03",
        )
        salaire.recalculer(save=True)
        salaire.refresh_from_db()

        self.assertEqual(salaire.nom_complet, "KONAN YOCOLY DESIRE GERVAIS")
        self.assertEqual(salaire.fonction, "Gerant")
        self.assertEqual(salaire.salaire_base, Decimal("200000"))
        self.assertEqual(salaire.avs, Decimal("0"))
        self.assertEqual(salaire.cotisation_exceptionnelle, Decimal("0"))
        self.assertEqual(salaire.montant_net, Decimal("200000"))
        self.assertEqual(salaire.statut, "BROUILLON")


class PersonnelAdminListFiltersTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin-staff-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Personnel",
            code_unique="TEST-STAFF-LIST",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee_active = AnneeScolaire.objects.create(libelle="2025-2026")
        self.annee_old = AnneeScolaire.objects.create(libelle="2024-2025")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee_active, is_active=True)
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee_old, is_active=False)

        self.fonction_active = FonctionAdmin.objects.create(
            ecole=self.ecole,
            libelle_fonction="Secretaire",
            salaire_base=Decimal("120000"),
            annee_scolaire=self.annee_active,
            actif=True,
        )
        self.fonction_old = FonctionAdmin.objects.create(
            ecole=self.ecole,
            libelle_fonction="Caissiere",
            salaire_base=Decimal("110000"),
            annee_scolaire=self.annee_old,
            actif=True,
        )

        self.personnel_active = PersonnelAdministratif.objects.create(
            ecole=self.ecole,
            matricule_personnel="ADM-ACT",
            nom_personnel="KONE",
            prenoms_personnel="Alice",
            fonction_admin=self.fonction_active,
            actif=True,
        )
        self.personnel_old = PersonnelAdministratif.objects.create(
            ecole=self.ecole,
            matricule_personnel="ADM-OLD",
            nom_personnel="YAO",
            prenoms_personnel="Brice",
            fonction_admin=self.fonction_old,
            actif=True,
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_personnel_admin_list_defaults_to_active_year(self):
        response = self.client.get(reverse("enseignements:personnel_admin_list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_annee"], self.annee_active)
        self.assertContains(response, "KONE")
        self.assertNotContains(response, "YAO")

    def test_personnel_admin_list_print_uses_selected_year(self):
        response = self.client.get(
            reverse("enseignements:personnel_admin_list_print"),
            {"annee_scolaire": self.annee_old.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "LISTE DU PERSONNEL ADMINISTRATIF")
        self.assertContains(response, "2024-2025")
        self.assertContains(response, "YAO")
        self.assertNotContains(response, "KONE")


class MatiereGlobalUniquenessTests(TestCase):
    def test_matiere_is_global_and_unique_even_without_same_regroupement(self):
        regroupement = RegroupementMatiere.objects.create(libelle_regroupement="Sciences")
        Matiere.objects.create(
            libelle_matiere="  Mathématique  ",
            regroupement=regroupement,
        )

        with self.assertRaises(ValidationError):
            Matiere.objects.create(libelle_matiere="mathématique")

        self.assertEqual(Matiere.objects.count(), 1)

    def test_matiere_save_normalizes_group_label(self):
        regroupement = RegroupementMatiere.objects.create(libelle_regroupement="Lettres")
        matiere = Matiere.objects.create(
            libelle_matiere="  Français  ",
            libelle_regroupement="",
            regroupement=regroupement,
        )

        self.assertEqual(matiere.libelle_matiere, "Français")
        self.assertEqual(matiere.libelle_regroupement, "Lettres")


class EnseignantListFiltersTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="teachers-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Enseignants",
            code_unique="TEST-TEACHERS",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee_1 = AnneeScolaire.objects.create(libelle="2025-2026")
        self.annee_2 = AnneeScolaire.objects.create(libelle="2026-2027")
        self.niveau_6e = Niveau.objects.create(libelle="6e")
        self.niveau_3e = Niveau.objects.create(libelle="3e")

        self.classe_6e = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e A",
            niveau=self.niveau_6e,
            annee_scolaire=self.annee_1,
            is_active=True,
        )
        self.classe_3e = Classe.objects.create(
            ecole=self.ecole,
            libelle="3e B",
            niveau=self.niveau_3e,
            annee_scolaire=self.annee_2,
            is_active=True,
        )

        self.matiere_math = Matiere.objects.create(libelle_matiere="Mathématique")
        self.matiere_fr = Matiere.objects.create(libelle_matiere="Français")

        self.enseignant_math = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-MATH",
            nom_ens="KOUADIO",
            prenom_ens="Math",
            matiere=self.matiere_math,
            contact_ens="01010101",
        )
        self.enseignant_fr = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="ENS-FR",
            nom_ens="KONE",
            prenom_ens="Francais",
            matiere=self.matiere_fr,
            contact_ens="02020202",
        )

        FaireCourEns.objects.create(
            enseignant=self.enseignant_math,
            annee_scolaire=self.annee_1.libelle,
            classe_de_cour=self.classe_6e,
        )
        FaireCourEns.objects.create(
            enseignant=self.enseignant_fr,
            annee_scolaire=self.annee_2.libelle,
            classe_de_cour=self.classe_3e,
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_enseignant_list_filters_by_year_level_and_class(self):
        response = self.client.get(
            reverse("enseignements:enseignant_list"),
            {
                "annee_scolaire": self.annee_1.id,
                "niveau": self.niveau_6e.id,
                "classe": self.classe_6e.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        rows = response.context["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["enseignant"], self.enseignant_math)
        self.assertContains(response, "6e A")
        self.assertNotContains(response, "3e B")

    def test_enseignant_list_print_keeps_active_filters(self):
        response = self.client.get(
            reverse("enseignements:enseignant_list_print"),
            {
                "annee_scolaire": self.annee_2.id,
                "niveau": self.niveau_3e.id,
                "classe": self.classe_3e.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "LISTE DES ENSEIGNANTS")
        self.assertContains(response, "3e B")
        self.assertContains(response, "2026-2027")
        self.assertContains(response, "KONE")
        self.assertNotContains(response, "KOUADIO")


class FaireCourEnsRulesTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(
            nom_ecole="College Affectations",
            code_unique="TEST-AFFECT",
        )
        self.annee = AnneeScolaire.objects.create(libelle="2029-2030")
        self.niveau_6e = Niveau.objects.create(libelle="6ème")
        self.niveau_1ere_a = Niveau.objects.create(libelle="1ère A1")
        self.classe_6e = Classe.objects.create(
            ecole=self.ecole,
            libelle="6ème 1",
            niveau=self.niveau_6e,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.classe_1ere_a = Classe.objects.create(
            ecole=self.ecole,
            libelle="1ère A1",
            niveau=self.niveau_1ere_a,
            annee_scolaire=self.annee,
            is_active=True,
        )

        self.matiere_philo = Matiere.objects.create(libelle_matiere="Philosophie")
        self.matiere_math = Matiere.objects.create(libelle_matiere="Mathématique")
        self.prof_philo_1 = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="PHILO-1",
            nom_ens="KOUASSI",
            prenom_ens="Jean",
            matiere=self.matiere_philo,
        )
        self.prof_philo_2 = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="PHILO-2",
            nom_ens="KOUADIO",
            prenom_ens="Paul",
            matiere=self.matiere_philo,
        )
        self.prof_math_1 = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="MATH-1",
            nom_ens="AMANI",
            prenom_ens="Luc",
            matiere=self.matiere_math,
        )
        self.prof_math_2 = Enseignant.objects.create(
            ecole=self.ecole,
            matricule_ens="MATH-2",
            nom_ens="KOFFI",
            prenom_ens="Marc",
            matiere=self.matiere_math,
        )

    def test_disallows_philosophy_in_sixieme(self):
        with self.assertRaises(ValidationError):
            FaireCourEns.objects.create(
                enseignant=self.prof_philo_1,
                annee_scolaire=self.annee.libelle,
                classe_de_cour=self.classe_6e,
            )

    def test_disallows_two_teachers_for_same_subject_in_same_class(self):
        FaireCourEns.objects.create(
            enseignant=self.prof_math_1,
            annee_scolaire=self.annee.libelle,
            classe_de_cour=self.classe_1ere_a,
        )

        with self.assertRaises(ValidationError):
            FaireCourEns.objects.create(
                enseignant=self.prof_math_2,
                annee_scolaire=self.annee.libelle,
                classe_de_cour=self.classe_1ere_a,
            )


class NoteListFilteringTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="notes-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Notes",
            code_unique="TEST-NOTES",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee = AnneeScolaire.objects.create(libelle="2028-2029")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)

        self.niveau = Niveau.objects.create(libelle="3e")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="3e A",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.periode = Periode.objects.create(ecole=self.ecole, libelle="Trimestre 1", ordre=1)

        self.matiere_math = Matiere.objects.create(libelle_matiere="Mathematiques")
        self.soumatiere_algebre = SouMatiere.objects.create(
            libelle_soumatiere="Algebre",
            matiere=self.matiere_math,
        )
        self.matiere_fr = Matiere.objects.create(libelle_matiere="Francais")
        self.soumatiere_grammaire = SouMatiere.objects.create(
            libelle_soumatiere="Grammaire",
            matiere=self.matiere_fr,
        )

        self.eleve = Eleve.objects.create(
            ecole=self.ecole,
            classe=self.classe,
            matricule="EL-001",
            nom="Kouame",
            prenoms="Amani",
            sexe="M",
        )

        self.scolarite = Scolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau,
            libelle="Scolarite 3e",
            montant_total=Decimal("150000"),
        )
        FraisScolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            eleve=self.eleve,
            scolarite=self.scolarite,
            actif=True,
        )

        self.evaluation_math = Evaluation.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            periode=self.periode,
            classe_de_cour=self.classe,
            soumatiere=self.soumatiere_algebre,
            libelle_evaluation="Devoir 1",
            type_evaluation="DEVOIR",
            coef_evaluation=Decimal("1"),
            bareme=Decimal("20"),
            date_evaluation=date(2028, 10, 7),
        )
        self.evaluation_fr = Evaluation.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            periode=self.periode,
            classe_de_cour=self.classe,
            soumatiere=self.soumatiere_grammaire,
            libelle_evaluation="Interro 1",
            type_evaluation="INTERRO",
            coef_evaluation=Decimal("1"),
            bareme=Decimal("20"),
            date_evaluation=date(2028, 10, 8),
        )
        self.note_math = NoteEvaluation.objects.create(
            ecole=self.ecole,
            evaluation=self.evaluation_math,
            eleve=self.eleve,
            note=Decimal("15"),
        )
        NoteEvaluation.objects.create(
            ecole=self.ecole,
            evaluation=self.evaluation_fr,
            eleve=self.eleve,
            note=Decimal("12"),
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_note_list_requires_class_and_subject_filters(self):
        response = self.client.get(reverse("enseignements:note_list"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_show_results"])
        self.assertEqual(list(response.context["notes"]), [])

        response = self.client.get(reverse("enseignements:note_list"), {"classe": self.classe.id})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_show_results"])
        self.assertEqual(list(response.context["notes"]), [])

    def test_note_list_restores_last_valid_search(self):
        response = self.client.get(
            reverse("enseignements:note_list"),
            {"classe": self.classe.id, "soumatiere": self.soumatiere_algebre.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_show_results"])
        self.assertFalse(response.context["restored_search"])
        self.assertEqual(list(response.context["notes"]), [self.note_math])

        response = self.client.get(reverse("enseignements:note_list"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_show_results"])
        self.assertTrue(response.context["restored_search"])
        self.assertEqual(response.context["selected"]["classe"], str(self.classe.id))
        self.assertEqual(response.context["selected"]["soumatiere"], str(self.soumatiere_algebre.id))
        self.assertEqual(list(response.context["notes"]), [self.note_math])

    def test_note_list_is_paginated_by_100_rows(self):
        for index in range(2, 102):
            eleve = Eleve.objects.create(
                ecole=self.ecole,
                classe=self.classe,
                matricule=f"EL-{index:03d}",
                nom=f"Nom{index:03d}",
                prenoms="Test",
                sexe="M",
            )
            FraisScolarite.objects.create(
                ecole=self.ecole,
                annee_scolaire=self.annee,
                eleve=eleve,
                scolarite=self.scolarite,
                actif=True,
            )
            NoteEvaluation.objects.create(
                ecole=self.ecole,
                evaluation=self.evaluation_math,
                eleve=eleve,
                note=Decimal("10"),
            )

        response = self.client.get(
            reverse("enseignements:note_list"),
            {"classe": self.classe.id, "soumatiere": self.soumatiere_algebre.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.per_page, 100)
        self.assertEqual(response.context["page_obj"].paginator.count, 101)
        self.assertEqual(len(response.context["notes"]), 100)

        response = self.client.get(
            reverse("enseignements:note_list"),
            {"classe": self.classe.id, "soumatiere": self.soumatiere_algebre.id, "page": 2},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["notes"]), 1)
        self.assertEqual(response.context["page_obj"].number, 2)

    def test_evaluation_notes_exposes_student_identity_in_rows(self):
        response = self.client.get(
            reverse("enseignements:evaluation_notes", args=[self.evaluation_math.id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rows"]), 1)
        row = response.context["rows"][0]
        self.assertEqual(row["eleve"].id, self.eleve.id)
        self.assertEqual(row["eleve"].matricule, "EL-001")
        self.assertEqual(row["eleve"].nom, "Kouame")
        self.assertEqual(row["eleve"].prenoms, "Amani")


class StudentContextExposureTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="eleves-ui-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Eleves UI",
            code_unique="TEST-ELEVES-UI",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee = AnneeScolaire.objects.create(libelle="2029-2030")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)

        self.niveau = Niveau.objects.create(libelle="4e")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="4e B",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.periode = Periode.objects.create(ecole=self.ecole, libelle="Trimestre 1", ordre=1)

        self.eleve = Eleve.objects.create(
            ecole=self.ecole,
            classe=self.classe,
            matricule="EL-CTX-001",
            nom="Yao",
            prenoms="Clarisse",
            sexe="F",
        )

        self.scolarite = Scolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau,
            libelle="Scolarite 4e",
            montant_total=Decimal("125000"),
        )
        FraisScolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            eleve=self.eleve,
            scolarite=self.scolarite,
            actif=True,
        )

        self.bulletin = Bulletin.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            periode=self.periode,
            classe_de_cour=self.classe,
            eleve=self.eleve,
            moy_generale=Decimal("13.50"),
            rang_general=1,
            verifie_enregistrement=True,
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_absence_list_exposes_student_instance_in_rows(self):
        response = self.client.get(
            reverse("enseignements:absence_list"),
            {
                "classe_id": self.classe.id,
                "periode_id": self.periode.id,
                "annee_id": self.annee.id,
                "date_absence": "2030-01-15",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rows"]), 1)
        row = response.context["rows"][0]
        self.assertEqual(row["eleve"].id, self.eleve.id)
        self.assertEqual(row["eleve"].matricule, "EL-CTX-001")
        self.assertEqual(row["eleve"].nom, "Yao")
        self.assertEqual(row["eleve"].prenoms, "Clarisse")

    def test_conduite_list_exposes_student_instance_in_rows(self):
        response = self.client.get(
            reverse("enseignements:conduite_list"),
            {
                "classe_id": self.classe.id,
                "periode_id": self.periode.id,
                "annee_id": self.annee.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rows"]), 1)
        row = response.context["rows"][0]
        self.assertEqual(row["eleve"].id, self.eleve.id)
        self.assertEqual(row["eleve"].matricule, "EL-CTX-001")
        self.assertEqual(row["eleve"].nom, "Yao")
        self.assertEqual(row["eleve"].prenoms, "Clarisse")

    def test_bulletin_print_context_contains_student_instance(self):
        response = self.client.get(reverse("enseignements:bulletin_print", args=[self.bulletin.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["eleve"].id, self.eleve.id)
        self.assertEqual(response.context["eleve"].matricule, "EL-CTX-001")
        self.assertEqual(response.context["eleve"].nom, "Yao")
        self.assertEqual(response.context["eleve"].prenoms, "Clarisse")


class AbsenceHistoryVisibilityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="absence-history-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Historique Absence",
            code_unique="TEST-ABS-HISTORY",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee_absence = AnneeScolaire.objects.create(libelle="2030-2031")
        self.annee_active = AnneeScolaire.objects.create(libelle="2031-2032")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee_active, is_active=True)

        self.niveau = Niveau.objects.create(libelle="5e")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="5e C",
            niveau=self.niveau,
            annee_scolaire=self.annee_absence,
            is_active=True,
        )
        self.periode = Periode.objects.create(ecole=self.ecole, libelle="Trimestre 2", ordre=2)

        self.eleve = Eleve.objects.create(
            ecole=self.ecole,
            classe=self.classe,
            matricule="EL-HIST-001",
            nom="Konan",
            prenoms="Murielle",
            sexe="F",
        )

        self.scolarite = Scolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee_absence,
            niveau=self.niveau,
            libelle="Scolarite 5e",
            montant_total=Decimal("130000"),
        )
        FraisScolarite.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee_absence,
            eleve=self.eleve,
            scolarite=self.scolarite,
            actif=True,
        )

        self.absence = AbsenceEleve.objects.create(
            ecole=self.ecole,
            annee_scolaire=self.annee_absence,
            periode=self.periode,
            classe_de_cour=self.classe,
            eleve=self.eleve,
            date_absence=date(2031, 3, 14),
            heures=Decimal("2.00"),
            est_justifiee=False,
            motif="Maladie",
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_absence_history_lists_saved_absences_without_year_filter(self):
        response = self.client.get(reverse("enseignements:absence_history"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected"]["annee_id"], "")
        self.assertQuerySetEqual(
            response.context["eleves"],
            [self.eleve],
            transform=lambda eleve: eleve,
            ordered=False,
        )
        self.assertEqual(len(response.context["absences"]), 1)
        self.assertEqual(response.context["absences"][0].id, self.absence.id)

    def test_absence_history_can_filter_on_the_absence_year(self):
        response = self.client.get(
            reverse("enseignements:absence_history"),
            {"annee_id": self.annee_absence.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["absences"]), 1)
        self.assertEqual(response.context["absences"][0].id, self.absence.id)


class OfficialHoursLoadingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="official-hours-user", password="secret123")
        self.ecole = Ecole.objects.create(
            nom_ecole="College Horaires Officiels",
            code_unique="TEST-HORAIRES-OFFICIELS",
        )
        UserEcole.objects.create(user=self.user, ecole=self.ecole, role="DIRECTION", actif=True)

        self.annee = AnneeScolaire.objects.create(libelle="2032-2033")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole, annee_scolaire=self.annee, is_active=True)

        self.niveau = Niveau.objects.create(libelle="6e")
        self.classe = Classe.objects.create(
            ecole=self.ecole,
            libelle="6e A",
            niveau=self.niveau,
            annee_scolaire=self.annee,
            is_active=True,
        )
        self.matiere_math = Matiere.objects.create(libelle_matiere="Mathematiques")
        self.matiere_fr = Matiere.objects.create(libelle_matiere="Francais")

        HoraireOfficielNiveau.objects.create(
            annee_scolaire=self.annee,
            niveau=self.niveau,
            matiere=self.matiere_math,
            nombre_heures_semaine=Decimal("4.00"),
            volume_reference="4h",
            source_reference="DPFC test",
        )
        HoraireOfficielNiveau.objects.create(
            annee_scolaire=self.annee,
            niveau=self.niveau,
            matiere=self.matiere_fr,
            nombre_heures_semaine=Decimal("5.00"),
            volume_reference="5h",
            source_reference="DPFC test",
        )

        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_service_loads_official_hours_into_level_and_class_needs(self):
        result = load_official_hours_to_level_requirements(
            ecole=self.ecole,
            annee_scolaire=self.annee,
            niveau=self.niveau,
            overwrite=True,
        )

        self.assertEqual(result.total_reference_rows, 2)
        self.assertEqual(BesoinHoraireNiveau.objects.filter(ecole=self.ecole, niveau=self.niveau).count(), 2)
        self.assertEqual(BesoinHoraireClasse.objects.filter(ecole=self.ecole, classe=self.classe).count(), 2)

    def test_requirement_create_view_can_import_official_hours(self):
        response = self.client.post(
            reverse("enseignements:timetable_requirement_create"),
            {
                "action": "load_official",
                "annee_scolaire": self.annee.id,
                "niveau": self.niveau.id,
                "overwrite_existing": "on",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            BesoinHoraireNiveau.objects.filter(
                ecole=self.ecole,
                annee_scolaire=self.annee,
                niveau=self.niveau,
                matiere=self.matiere_math,
            ).exists()
        )
