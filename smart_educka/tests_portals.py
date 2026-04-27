from datetime import date

from datetime import time

from django.test import TestCase
from django.urls import reverse

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau, Periode
from ecoles.models import Ecole
from enseignements.models import (
    AbsenceEleve,
    Bulletin,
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
from paiements.models import FraisScolarite, Paiement, Scolarite
from smart_educka.portal_services import PARENT_SESSION_KEY, PORTAL_ROLE_PARENT, PORTAL_ROLE_SESSION_KEY, PORTAL_ROLE_TEACHER, TEACHER_SESSION_KEY
from students.models import Eleve


class PortalBaseFixtureMixin:
    teacher_password = "ProfPass2026!"
    parent_password = "ParentPass2026!"

    @classmethod
    def setUpTestData(cls):
        cls.annee = AnneeScolaire.objects.create(libelle="2025-2026")
        cls.niveau_6e = Niveau.objects.create(libelle="6e")
        cls.niveau_5e = Niveau.objects.create(libelle="5e")

        cls.ecole = Ecole.objects.create(
            nom_ecole="Smart Educka College",
            code_unique="SECOLL",
            annee_scolaire="2025-2026",
        )
        cls.other_ecole = Ecole.objects.create(
            nom_ecole="Smart Educka Annexe",
            code_unique="SEANNX",
            annee_scolaire="2025-2026",
        )

        EcoleAnneeScolaire.objects.create(ecole=cls.ecole, annee_scolaire=cls.annee, is_active=True)
        EcoleAnneeScolaire.objects.create(ecole=cls.other_ecole, annee_scolaire=cls.annee, is_active=True)

        cls.periode = Periode.objects.create(ecole=cls.ecole, libelle="Trimestre 1", ordre=1)
        cls.other_periode = Periode.objects.create(ecole=cls.other_ecole, libelle="Trimestre 1", ordre=1)

        cls.classe_6a = Classe.objects.create(
            ecole=cls.ecole,
            libelle="6e A",
            niveau=cls.niveau_6e,
            annee_scolaire=cls.annee,
        )
        cls.classe_5a = Classe.objects.create(
            ecole=cls.ecole,
            libelle="5e A",
            niveau=cls.niveau_5e,
            annee_scolaire=cls.annee,
        )
        cls.other_classe = Classe.objects.create(
            ecole=cls.other_ecole,
            libelle="6e B",
            niveau=cls.niveau_6e,
            annee_scolaire=cls.annee,
        )

        cls.matiere_math = Matiere.objects.create(libelle_matiere="Mathematiques")
        cls.matiere_fr = Matiere.objects.create(libelle_matiere="Francais")
        cls.soumatiere_math = SouMatiere.objects.create(libelle_soumatiere="Algebre", matiere=cls.matiere_math)
        cls.soumatiere_fr = SouMatiere.objects.create(libelle_soumatiere="Grammaire", matiere=cls.matiere_fr)

        cls.teacher = Enseignant.objects.create(
            ecole=cls.ecole,
            matricule_ens="PROF-A",
            nom_ens="Kouassi",
            prenom_ens="Aimee",
            matiere=cls.matiere_math,
            type_prof_en_texte="Permanent",
        )
        cls.other_teacher = Enseignant.objects.create(
            ecole=cls.ecole,
            matricule_ens="PROF-B",
            nom_ens="Yao",
            prenom_ens="Mireille",
            matiere=cls.matiere_fr,
            type_prof_en_texte="Vacataire",
        )
        cls.teacher_second_school = Enseignant.objects.create(
            ecole=cls.other_ecole,
            matricule_ens="PROF-C",
            nom_ens="Kouassi",
            prenom_ens="Aimee",
            matiere=cls.matiere_math,
            type_prof_en_texte="Permanent",
        )

        FaireCourEns.objects.create(
            annee_scolaire=cls.annee.libelle,
            enseignant=cls.teacher,
            classe_de_cour=cls.classe_6a,
            matiere=cls.matiere_math,
        )
        FaireCourEns.objects.create(
            annee_scolaire=cls.annee.libelle,
            enseignant=cls.other_teacher,
            classe_de_cour=cls.classe_5a,
            matiere=cls.matiere_fr,
        )
        FaireCourEns.objects.create(
            annee_scolaire=cls.annee.libelle,
            enseignant=cls.teacher_second_school,
            classe_de_cour=cls.other_classe,
            matiere=cls.matiere_math,
        )

        cls.student = Eleve.objects.create(
            ecole=cls.ecole,
            classe=cls.classe_6a,
            matricule="ELV-001",
            nom="Amani",
            prenoms="Jules",
            sexe="M",
            statut="AFFECTE",
            niveau="6e",
            telephone_representant="01020304",
        )
        cls.other_student = Eleve.objects.create(
            ecole=cls.ecole,
            classe=cls.classe_5a,
            matricule="ELV-002",
            nom="Boni",
            prenoms="Sarah",
            sexe="F",
            statut="AFFECTE",
            niveau="5e",
            telephone_representant="05060708",
        )
        cls.parent_other_school_student = Eleve.objects.create(
            ecole=cls.other_ecole,
            classe=cls.other_classe,
            matricule="ELV-003",
            nom="Kone",
            prenoms="Ali",
            sexe="M",
            statut="AFFECTE",
            niveau="6e",
        )

        cls.teacher_evaluation = Evaluation.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            periode=cls.periode,
            classe_de_cour=cls.classe_6a,
            soumatiere=cls.soumatiere_math,
            professeur=cls.teacher,
            libelle_evaluation="Devoir de mathematiques",
            type_evaluation="DEVOIR",
            coef_evaluation=1,
            bareme=20,
            date_evaluation=date(2026, 1, 15),
        )
        cls.other_evaluation = Evaluation.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            periode=cls.periode,
            classe_de_cour=cls.classe_5a,
            soumatiere=cls.soumatiere_fr,
            professeur=cls.other_teacher,
            libelle_evaluation="Composition de francais",
            type_evaluation="COMPOSITION",
            coef_evaluation=2,
            bareme=20,
            date_evaluation=date(2026, 1, 18),
        )

        NoteEvaluation.objects.create(
            ecole=cls.ecole,
            evaluation=cls.teacher_evaluation,
            eleve=cls.student,
            note=15,
        )
        NoteEvaluation.objects.create(
            ecole=cls.ecole,
            evaluation=cls.other_evaluation,
            eleve=cls.other_student,
            note=14,
        )

        AbsenceEleve.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            periode=cls.periode,
            classe_de_cour=cls.classe_6a,
            eleve=cls.student,
            date_absence=date(2026, 2, 3),
            heures=2,
            est_justifiee=True,
            motif="Maladie",
        )

        cls.scolarite = Scolarite.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            niveau=cls.niveau_6e,
            libelle="Scolarite college",
            montant_total=125000,
        )
        cls.frais = FraisScolarite.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            eleve=cls.student,
            scolarite=cls.scolarite,
        )
        Paiement.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            eleve=cls.student,
            frais=cls.frais,
            libelle="Versement 1",
            montant=50000,
            mode="ESPECES",
        )
        cls.student_bulletin = Bulletin.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            periode=cls.periode,
            classe_de_cour=cls.classe_6a,
            eleve=cls.student,
            moy_generale=14.75,
            rang_general=3,
            verifie_enregistrement=True,
        )
        cls.other_student_bulletin = Bulletin.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            periode=cls.periode,
            classe_de_cour=cls.classe_5a,
            eleve=cls.other_student,
            moy_generale=12.50,
            rang_general=5,
            verifie_enregistrement=True,
        )
        cls.jour_lundi, _ = Jour.objects.get_or_create(jour="Lundi")
        cls.jour_mardi, _ = Jour.objects.get_or_create(jour="Mardi")
        cls.plage_matin = PlageHoraire.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            heure_debut=time(7, 30),
            heure_fin=time(9, 30),
        )
        cls.plage_mid = PlageHoraire.objects.create(
            ecole=cls.ecole,
            annee_scolaire=cls.annee,
            heure_debut=time(10, 0),
            heure_fin=time(12, 0),
        )
        Cours.objects.create(
            libelle_cour="Mathematiques 6e A lundi",
            enseignant=cls.teacher,
            classe_de_cour=cls.classe_6a,
            plage_horaire=cls.plage_matin,
            jour=cls.jour_lundi,
            ecole=cls.ecole,
            matiere=cls.matiere_math,
        )
        Cours.objects.create(
            libelle_cour="Francais 6e A mardi",
            enseignant=cls.other_teacher,
            classe_de_cour=cls.classe_6a,
            plage_horaire=cls.plage_mid,
            jour=cls.jour_mardi,
            ecole=cls.ecole,
            matiere=cls.matiere_fr,
        )
        Cours.objects.create(
            libelle_cour="Francais 5e A lundi",
            enseignant=cls.other_teacher,
            classe_de_cour=cls.classe_5a,
            plage_horaire=cls.plage_matin,
            jour=cls.jour_lundi,
            ecole=cls.ecole,
            matiere=cls.matiere_fr,
        )


class PortalIdentifierTests(PortalBaseFixtureMixin, TestCase):
    def test_teacher_identifier_is_generated_and_school_scoped(self):
        self.assertTrue(self.teacher.identifiant_unique_professeur.startswith("PROF-SECOLL-"))
        self.assertTrue(self.teacher_second_school.identifiant_unique_professeur.startswith("PROF-SEANNX-"))
        self.assertNotEqual(
            self.teacher.identifiant_unique_professeur,
            self.teacher_second_school.identifiant_unique_professeur,
        )

    def test_student_identifier_is_generated(self):
        self.assertTrue(self.student.identifiant_unique_eleve.startswith("ELEVE-SECOLL-"))
        self.assertNotEqual(self.student.identifiant_unique_eleve, self.other_student.identifiant_unique_eleve)


class TeacherPortalFlowTests(PortalBaseFixtureMixin, TestCase):
    def test_teacher_first_login_creates_password_and_scopes_data(self):
        lookup_response = self.client.post(
            reverse("login"),
            {
                "portal": "teacher",
                "action": "lookup",
                "teacher_lookup-identifier": self.teacher.identifiant_unique_professeur,
            },
        )
        self.assertContains(lookup_response, "Bienvenue")
        self.assertContains(lookup_response, "Creer mon mot de passe")

        login_response = self.client.post(
            reverse("login"),
            {
                "portal": "teacher",
                "action": "set_password",
                "teacher_set-identifier": self.teacher.identifiant_unique_professeur,
                "teacher_set-password1": self.teacher_password,
                "teacher_set-password2": self.teacher_password,
            },
            follow=True,
        )
        self.assertRedirects(login_response, reverse("teacher_dashboard"))
        self.teacher.refresh_from_db()
        self.assertTrue(bool(self.teacher.mot_de_passe_professeur))

        session = self.client.session
        self.assertEqual(session[PORTAL_ROLE_SESSION_KEY], PORTAL_ROLE_TEACHER)
        self.assertEqual(session[TEACHER_SESSION_KEY], self.teacher.pk)

        students_response = self.client.get(reverse("teacher_students"))
        self.assertContains(students_response, "Amani Jules")
        self.assertNotContains(students_response, "Boni Sarah")

        evaluations_response = self.client.get(reverse("teacher_evaluations"))
        self.assertContains(evaluations_response, "Devoir de mathematiques")
        self.assertNotContains(evaluations_response, "Composition de francais")


class ParentPortalFlowTests(PortalBaseFixtureMixin, TestCase):
    def test_parent_first_login_creates_password_and_limits_dashboard(self):
        lookup_response = self.client.post(
            reverse("login"),
            {
                "portal": "parent",
                "action": "lookup",
                "parent_lookup-identifier": self.student.identifiant_unique_eleve,
            },
        )
        self.assertContains(lookup_response, "Eleve reconnu")
        self.assertContains(lookup_response, "Creer mon mot de passe")

        login_response = self.client.post(
            reverse("login"),
            {
                "portal": "parent",
                "action": "set_password",
                "parent_set-identifier": self.student.identifiant_unique_eleve,
                "parent_set-password1": self.parent_password,
                "parent_set-password2": self.parent_password,
            },
            follow=True,
        )
        self.assertRedirects(login_response, reverse("parent_dashboard"))
        self.student.refresh_from_db()
        self.assertTrue(bool(self.student.mot_de_passe_parent))

        session = self.client.session
        self.assertEqual(session[PORTAL_ROLE_SESSION_KEY], PORTAL_ROLE_PARENT)
        self.assertEqual(session[PARENT_SESSION_KEY], self.student.pk)

        dashboard_response = self.client.get(reverse("parent_dashboard"))
        self.assertContains(dashboard_response, "Amani Jules")
        self.assertNotContains(dashboard_response, "Boni Sarah")
        self.assertNotContains(dashboard_response, "Composition de francais")

        notes_response = self.client.get(f"{reverse('parent_dashboard')}?section=notes")
        self.assertContains(notes_response, "Devoir de mathematiques")
        self.assertNotContains(notes_response, "Composition de francais")

        payments_response = self.client.get(f"{reverse('parent_dashboard')}?section=paiements")
        self.assertContains(payments_response, "Versement 1")

        bulletins_response = self.client.get(f"{reverse('parent_dashboard')}?section=bulletins")
        self.assertContains(bulletins_response, "Trimestre 1")
        self.assertContains(bulletins_response, "14,75/20")
        self.assertContains(bulletins_response, reverse("parent_bulletin_print", args=[self.student_bulletin.pk]))
        self.assertNotContains(bulletins_response, reverse("parent_bulletin_print", args=[self.other_student_bulletin.pk]))

        print_response = self.client.get(reverse("parent_bulletin_print", args=[self.student_bulletin.pk]))
        self.assertEqual(print_response.status_code, 200)
        self.assertContains(print_response, "Amani Jules")
        forbidden_response = self.client.get(reverse("parent_bulletin_print", args=[self.other_student_bulletin.pk]))
        self.assertEqual(forbidden_response.status_code, 404)

        planning_response = self.client.get(f"{reverse('parent_dashboard')}?section=emploi_du_temps")
        self.assertContains(planning_response, "Emploi du temps de l'eleve")
        self.assertContains(planning_response, "Mathematiques")
        self.assertContains(planning_response, "Mardi")
        self.assertContains(planning_response, "Francais")
        self.assertContains(planning_response, "Kouassi")
        self.assertNotContains(planning_response, "Francais 5e A lundi")
