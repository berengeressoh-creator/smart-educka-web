from django.contrib.auth.models import User
from django.test import TestCase

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau, Periode
from ecoles.models import Ecole
from reports.services.drena_context_builder import build_drena_context, drena_report_filename
from reports.services.drena_excel_exporter import export_drena_excel
from reports.services.drena_report_generator import render_drena_document
from students.models import Eleve


class DrenaContextBuilderTests(TestCase):
    def setUp(self):
        self.annee = AnneeScolaire.objects.create(libelle="2025-2026")
        self.ecole_a = Ecole.objects.create(nom_ecole="Ecole A", code_unique="A001")
        self.ecole_b = Ecole.objects.create(nom_ecole="Ecole B", code_unique="B001")
        EcoleAnneeScolaire.objects.create(ecole=self.ecole_a, annee_scolaire=self.annee, is_active=True)
        Periode.objects.create(ecole=self.ecole_a, libelle="Trimestre 1", ordre=1)
        Periode.objects.create(ecole=self.ecole_b, libelle="Trimestre 1", ordre=1)
        niveau = Niveau.objects.create(libelle="6e")
        classe_a = Classe.objects.create(ecole=self.ecole_a, libelle="6e A", niveau=niveau, annee_scolaire=self.annee)
        classe_b = Classe.objects.create(ecole=self.ecole_b, libelle="6e B", niveau=niveau, annee_scolaire=self.annee)
        Eleve.objects.create(ecole=self.ecole_a, classe=classe_a, matricule="A-001", nom="Aka", prenoms="Jean", sexe="M")
        Eleve.objects.create(ecole=self.ecole_b, classe=classe_b, matricule="B-001", nom="Koffi", prenoms="Anne", sexe="F")

    def test_context_is_scoped_to_connected_school(self):
        context = build_drena_context(self.ecole_a, self.annee, "T1")
        self.assertEqual(len(context["eleves"]), 1)
        self.assertEqual(context["eleves"][0].matricule, "A-001")
        self.assertEqual(context["results"]["summary"]["effectif_total"], 1)

    def test_filename_uses_requested_trimester(self):
        filename = drena_report_filename(self.ecole_a, self.annee, "T3")
        self.assertTrue(filename.startswith("rapport_drena_T3_fin_annee_ecole_a_2025_2026"))

    def test_word_and_excel_exports_are_generated(self):
        context = build_drena_context(self.ecole_a, self.annee, "T1")
        docx_buffer = render_drena_document(context)
        xlsx_buffer = export_drena_excel(context)
        self.assertGreater(len(docx_buffer.getvalue()), 1000)
        self.assertGreater(len(xlsx_buffer.getvalue()), 1000)
