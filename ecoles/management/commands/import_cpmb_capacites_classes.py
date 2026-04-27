from __future__ import annotations

import csv
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from classes.models import AnneeScolaire, Classe
from ecoles.models import Ecole

NS = {
    "a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def normalize_spaces(value: str | None) -> str:
    if value is None:
        return ""
    text = str(value).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def col_to_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha())
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch.upper()) - 64)
    return value - 1


def read_xlsx_rows(path: Path) -> list[list[str | None]]:
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", NS):
                shared.append("".join(node.text or "" for node in si.findall('.//a:t', NS)))

        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        rel_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rels = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rel_root}
        sheets = workbook.find("a:sheets", NS)
        if sheets is None or len(sheets) == 0:
            return []
        first_sheet = sheets[0]
        target = rels[first_sheet.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']]
        xml_path = "xl/" + target if not target.startswith("xl/") else target
        ws_root = ET.fromstring(zf.read(xml_path))
        sheet_data = ws_root.find("a:sheetData", NS)
        if sheet_data is None:
            return []

        rows: list[list[str | None]] = []
        for row in sheet_data.findall("a:row", NS):
            values: list[str | None] = []
            current_col = 0
            for cell in row.findall("a:c", NS):
                idx = col_to_index(cell.attrib.get("r", ""))
                while current_col < idx:
                    values.append(None)
                    current_col += 1
                cell_type = cell.attrib.get("t")
                value = None
                if cell_type == "inlineStr":
                    value = "".join(t.text or "" for t in cell.findall('.//a:t', NS))
                else:
                    v = cell.find("a:v", NS)
                    if v is not None:
                        raw = v.text
                        value = shared[int(raw)] if cell_type == "s" and raw is not None else raw
                values.append(value)
                current_col += 1
            rows.append(values)
        return rows


class Command(BaseCommand):
    help = "Importe les capacites des classes de CAB0008 depuis un fichier Excel."

    def add_arguments(self, parser):
        parser.add_argument("--xlsx-path", required=True)
        parser.add_argument("--commit", action="store_true")

    def handle(self, *args, **options):
        xlsx_path = Path(options["xlsx_path"])
        commit = options["commit"]
        if not xlsx_path.exists():
            raise CommandError(f"Fichier introuvable: {xlsx_path}")

        ecole = Ecole.objects.filter(code_unique="CAB0008").first()
        if not ecole:
            raise CommandError("L'école CAB0008 n'existe pas encore dans la base.")

        annee = AnneeScolaire.objects.filter(libelle=ecole.annee_scolaire).first()
        if not annee:
            raise CommandError(f"Année scolaire introuvable: {ecole.annee_scolaire}")

        rows = read_xlsx_rows(xlsx_path)
        data_rows = [row for row in rows[1:] if normalize_spaces(row[0] if row else "")]

        capacities: dict[str, int] = {}
        for row in data_rows:
            classe_label = normalize_spaces(row[0] if len(row) > 0 else "")
            raw_capacity = normalize_spaces(row[1] if len(row) > 1 else "")
            if not classe_label or not raw_capacity:
                continue
            raw_digits = raw_capacity.replace(" ", "")
            if not raw_digits.isdigit():
                raise CommandError(f"Capacité invalide pour {classe_label}: {raw_capacity}")
            capacities[classe_label] = int(raw_digits)

        classes_qs = Classe.objects.filter(ecole=ecole, annee_scolaire=annee)
        class_map = {normalize_spaces(c.libelle): c for c in classes_qs}

        missing_in_db = sorted(label for label in capacities if label not in class_map)
        missing_in_file = sorted(c.libelle for c in classes_qs if normalize_spaces(c.libelle) not in capacities)

        self.stdout.write(self.style.WARNING("Mode simulation" if not commit else "Mode import réel"))
        self.stdout.write(f"Lignes capacité lues: {len(capacities)}")
        self.stdout.write(f"Classes trouvées en base: {classes_qs.count()}")
        self.stdout.write(f"Classes du fichier absentes en base: {len(missing_in_db)}")
        self.stdout.write(f"Classes de la base absentes du fichier: {len(missing_in_file)}")
        if missing_in_db:
            self.stdout.write("Liste fichier -> absentes base:")
            for value in missing_in_db:
                self.stdout.write(f" - {value}")
        if missing_in_file:
            self.stdout.write("Liste base -> absentes fichier:")
            for value in missing_in_file:
                self.stdout.write(f" - {value}")

        if not commit:
            self.stdout.write(self.style.SUCCESS("Simulation terminée. Relancez avec --commit pour écrire en base."))
            return

        updated = 0
        with transaction.atomic():
            for label, capacity in capacities.items():
                classe = class_map.get(label)
                if classe is None:
                    continue
                if classe.capacite_max != capacity:
                    classe.capacite_max = capacity
                    classe.save(update_fields=["capacite_max"])
                    updated += 1

        self.stdout.write(f"Classes mises à jour: {updated}")
        self.stdout.write(self.style.SUCCESS("Import des capacités terminé pour CAB0008."))
