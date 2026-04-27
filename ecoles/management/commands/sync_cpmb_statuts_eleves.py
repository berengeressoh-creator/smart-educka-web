from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ecoles.models import Ecole
from students.models import Eleve

NS = {
    "a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}

STATUS_MAP = {
    "Affecté(e)": "AFFECTE",
    "Affecte(e)": "AFFECTE",
    "Non Affecté(e)": "NON_AFFECTE",
    "Non Affecte(e)": "NON_AFFECTE",
    "Prise en charge A": "PRISE_CHARGE_A",
    "Prise en charge NA": "PRISE_CHARGE_NA",
    "Prise en charge N A": "PRISE_CHARGE_NA",
}


def normalize_spaces(value) -> str:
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
    help = "Synchronise les statuts des élèves de CAB0008 depuis le fichier Excel source."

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

        rows = [row for row in read_xlsx_rows(xlsx_path)[1:] if normalize_spaces(row[0] if row else "")]
        updates: list[tuple[Eleve, str]] = []
        missing_students: list[str] = []
        unknown_statuses: set[str] = set()

        for row in rows:
            matricule = normalize_spaces(row[0] if len(row) > 0 else "")
            source_status = normalize_spaces(row[5] if len(row) > 5 else "")
            target_status = STATUS_MAP.get(source_status)
            if not matricule:
                continue
            if not target_status:
                unknown_statuses.add(source_status or "<vide>")
                continue
            eleve = Eleve.objects.filter(ecole=ecole, matricule=matricule).first()
            if eleve is None:
                missing_students.append(matricule)
                continue
            if eleve.statut != target_status:
                updates.append((eleve, target_status))

        self.stdout.write(self.style.WARNING("Mode simulation" if not commit else "Mode import réel"))
        self.stdout.write(f"Lignes lues: {len(rows)}")
        self.stdout.write(f"Elèves à mettre à jour: {len(updates)}")
        self.stdout.write(f"Elèves introuvables: {len(missing_students)}")
        self.stdout.write(f"Statuts inconnus: {len(unknown_statuses)}")
        if unknown_statuses:
            self.stdout.write("Liste des statuts inconnus:")
            for value in sorted(unknown_statuses):
                self.stdout.write(f" - {value}")

        if not commit:
            self.stdout.write(self.style.SUCCESS("Simulation terminée. Relancez avec --commit pour écrire en base."))
            return

        with transaction.atomic():
            for eleve, statut in updates:
                eleve.statut = statut
                eleve.save(update_fields=["statut"])

        self.stdout.write(self.style.SUCCESS(f"Synchronisation terminée: {len(updates)} statuts mis à jour."))
