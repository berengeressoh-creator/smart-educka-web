from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau
from ecoles.models import Ecole, UserEcole

from .forms import EleveForm
from .models import Eleve


class EleveCreationFixtureMixin:
    @classmethod
    def setUpTestData(cls):
        cls.annee = AnneeScolaire.objects.create(libelle="2026-2027")
        cls.niveau = Niveau.objects.create(libelle="6e")
        cls.ecole = Ecole.objects.create(
            nom_ecole="Smart Educka Test",
            code_unique="SEDTEST",
            annee_scolaire="2026-2027",
        )
        EcoleAnneeScolaire.objects.create(ecole=cls.ecole, annee_scolaire=cls.annee, is_active=True)
        cls.classe = Classe.objects.create(
            ecole=cls.ecole,
            libelle="6e A",
            niveau=cls.niveau,
            annee_scolaire=cls.annee,
        )


class EleveFormTests(EleveCreationFixtureMixin, TestCase):
    def test_form_defaults_fee_to_zero_when_field_is_omitted(self):
        form = EleveForm(
            data={
                "matricule": "ELV-100",
                "nom": "Doe",
                "prenoms": "Jane",
                "sexe": "F",
                "statut": "AFFECTE",
                "niveau": self.niveau.libelle,
                "classe": str(self.classe.id),
                "telephone_representant": "01020304",
            },
            ecole=self.ecole,
        )

        self.assertTrue(form.is_valid(), form.errors)

        eleve = form.save(commit=False)
        eleve.ecole = self.ecole
        eleve.save()

        self.assertEqual(eleve.montant_scolarite, Decimal("0"))
        self.assertTrue(eleve.identifiant_unique_eleve.startswith("ELEVE-SEDTEST-"))


@override_settings(ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"])
class EleveCreateViewTests(EleveCreationFixtureMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_user(username="gestion-eleves", password="Pass12345!")
        UserEcole.objects.create(
            user=cls.user,
            ecole=cls.ecole,
            role="DIRECTION",
            peut_gerer_eleves=True,
            actif=True,
        )

    def setUp(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["active_ecole_id"] = self.ecole.id
        session.save()

    def test_create_student_succeeds_without_fee_amount_in_post_data(self):
        response = self.client.post(
            reverse("students:eleve_create"),
            data={
                "matricule": "ELV-101",
                "nom": "Konan",
                "prenoms": "Aimee",
                "sexe": "F",
                "statut": "AFFECTE",
                "niveau": self.niveau.libelle,
                "classe": str(self.classe.id),
                "telephone_representant": "05060708",
            },
        )

        self.assertRedirects(response, reverse("students:eleve_list"))

        eleve = Eleve.objects.get(matricule="ELV-101")
        self.assertEqual(eleve.ecole, self.ecole)
        self.assertEqual(eleve.montant_scolarite, Decimal("0"))
        self.assertTrue(eleve.identifiant_unique_eleve.startswith("ELEVE-SEDTEST-"))
