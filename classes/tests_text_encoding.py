from django.test import SimpleTestCase

from smart_educka.text_encoding import repair_text_encoding


class RepairTextEncodingTests(SimpleTestCase):
    def test_repairs_utf8_mojibake(self):
        self.assertEqual(
            repair_text_encoding("ScolaritÃ© 120.000"),
            "Scolarité 120.000",
        )

    def test_repairs_replacement_character_ordinals(self):
        self.assertEqual(repair_text_encoding("6�me2"), "6ème2")
        self.assertEqual(repair_text_encoding("1�re A2"), "1ère A2")

    def test_leaves_clean_text_unchanged(self):
        self.assertEqual(repair_text_encoding("5ème 2"), "5ème 2")
