from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from datetime import time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from classes.models import AnneeScolaire
from ecoles.models import Ecole, FonctionAdmin
from enseignements.models import Enseignant, Matiere, PersonnelAdministratif, PlageHoraire, normalize_referential_label
from students.models import LienParental, Localite


NS = {
    'a': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}

FUNCTIONS = [
    ('BIBLIOTHECAIRE', 75000),
    ('AGENT DE SECURITE', 50000),
    ('TECHNICIENNE DE SURFACE', 50000),
    ('GERANT', 200000),
    ('ASSISTANTE COMPTABLE', 187396),
    ('EDUCATEUR 2', 50000),
    ('DIRECTEUR DES ETUDES', 201947),
    ('EDUCATRICE', 105970),
    ('EDUCATEUR 1', 107249),
    ('CAISSIERE', 107047),
    ('CORRESPONDANT FICHIER', 93660),
    ('CAISSIER', 98711),
    ('OUVRIER', 50000),
    ('SECRETAIRE', 75000),
    ('VIGILE', 50000),
]

TIME_SLOTS = [
    ('07:15', '08:10', 'Matin'),
    ('08:10', '09:05', 'Matin'),
    ('09:05', '10:00', 'Matin'),
    ('10:20', '11:15', 'Matin'),
    ('11:15', '12:10', 'Matin'),
    ('14:00', '14:55', 'Après-Midi'),
    ('14:55', '15:50', 'Après-Midi'),
    ('15:50', '16:45', 'Après-Midi'),
    ('16:45', '17:40', 'Après-Midi'),
]


def normalize_spaces(value) -> str:
    if value is None:
        return ''
    text = str(value).replace('\xa0', ' ')
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def col_to_index(ref: str) -> int:
    letters = ''.join(ch for ch in ref if ch.isalpha())
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch.upper()) - 64)
    return value - 1


def read_xlsx_rows(path: Path) -> list[list[str | None]]:
    with zipfile.ZipFile(path) as zf:
        shared = []
        if 'xl/sharedStrings.xml' in zf.namelist():
            root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
            for si in root.findall('a:si', NS):
                shared.append(''.join(node.text or '' for node in si.findall('.//a:t', NS)))

        workbook = ET.fromstring(zf.read('xl/workbook.xml'))
        rel_root = ET.fromstring(zf.read('xl/_rels/workbook.xml.rels'))
        rels = {rel.attrib['Id']: rel.attrib['Target'] for rel in rel_root}
        sheets = workbook.find('a:sheets', NS)
        if sheets is None or len(sheets) == 0:
            return []
        first_sheet = sheets[0]
        target = rels[first_sheet.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']]
        xml_path = 'xl/' + target if not target.startswith('xl/') else target
        ws_root = ET.fromstring(zf.read(xml_path))
        sheet_data = ws_root.find('a:sheetData', NS)
        if sheet_data is None:
            return []

        rows = []
        for row in sheet_data.findall('a:row', NS):
            values = []
            current_col = 0
            for cell in row.findall('a:c', NS):
                idx = col_to_index(cell.attrib.get('r', ''))
                while current_col < idx:
                    values.append(None)
                    current_col += 1
                cell_type = cell.attrib.get('t')
                value = None
                if cell_type == 'inlineStr':
                    value = ''.join(t.text or '' for t in cell.findall('.//a:t', NS))
                else:
                    v = cell.find('a:v', NS)
                    if v is not None:
                        raw = v.text
                        value = shared[int(raw)] if cell_type == 's' and raw is not None else raw
                values.append(value)
                current_col += 1
            rows.append(values)
        return rows


def parse_time(value: str) -> time:
    hour, minute = value.split(':')
    return time(hour=int(hour), minute=int(minute))


def sexe_label(value: str) -> str:
    value = normalize_spaces(value).upper()
    if value == 'F':
        return 'Feminin'
    if value == 'M':
        return 'Masculin'
    return ''


class Command(BaseCommand):
    help = "Importe enseignants, personnel administratif, fonctions, liens parentaux, localités et plages horaires pour l'école CAB0008."

    def add_arguments(self, parser):
        parser.add_argument('--professeurs-xlsx', required=True)
        parser.add_argument('--liens-xlsx', required=True)
        parser.add_argument('--localites-xlsx', required=True)
        parser.add_argument('--personnel-xlsx', required=True)
        parser.add_argument('--commit', action='store_true')

    def handle(self, *args, **options):
        ecole = Ecole.objects.filter(code_unique='CAB0008').first()
        if not ecole:
            raise CommandError("L'école CAB0008 n'existe pas encore dans la base.")

        annee = AnneeScolaire.objects.filter(libelle=ecole.annee_scolaire).first()
        if not annee:
            raise CommandError(f"Année scolaire introuvable: {ecole.annee_scolaire}")

        professeurs_path = Path(options['professeurs_xlsx'])
        liens_path = Path(options['liens_xlsx'])
        localites_path = Path(options['localites_xlsx'])
        personnel_path = Path(options['personnel_xlsx'])
        commit = options['commit']

        for path in [professeurs_path, liens_path, localites_path, personnel_path]:
            if not path.exists():
                raise CommandError(f'Fichier introuvable: {path}')

        prof_rows = [row for row in read_xlsx_rows(professeurs_path)[1:] if normalize_spaces(row[0] if row else '')]
        lien_rows = [row for row in read_xlsx_rows(liens_path)[1:] if normalize_spaces(row[0] if row else '')]
        localite_rows = [row for row in read_xlsx_rows(localites_path)[1:] if normalize_spaces(row[0] if row else '')]
        personnel_rows = [row for row in read_xlsx_rows(personnel_path)[1:] if normalize_spaces(row[0] if row else '')]

        self.stdout.write(self.style.WARNING('Mode simulation' if not commit else 'Mode import réel'))
        self.stdout.write(f'Professeurs: {len(prof_rows)}')
        self.stdout.write(f'Personnel administratif: {len(personnel_rows)}')
        self.stdout.write(f'Fonctions: {len(FUNCTIONS)}')
        self.stdout.write(f'Liens parentaux: {len(lien_rows)}')
        self.stdout.write(f'Localités: {len(localite_rows)}')
        self.stdout.write(f'Plages horaires: {len(TIME_SLOTS)}')

        if not commit:
            self.stdout.write(self.style.SUCCESS('Simulation terminée. Relancez avec --commit pour écrire en base.'))
            return

        with transaction.atomic():
            fonction_map = {}
            for libelle, salaire in FUNCTIONS:
                fonction, _ = FonctionAdmin.objects.update_or_create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    libelle_fonction=libelle,
                    defaults={
                        'salaire_base': Decimal(salaire),
                        'actif': True,
                    },
                )
                fonction_map[libelle] = fonction

            for row in lien_rows:
                libelle = normalize_spaces(row[0])
                if libelle:
                    LienParental.objects.get_or_create(libelle=libelle)

            for row in localite_rows:
                libelle = normalize_spaces(row[0])
                if libelle:
                    Localite.objects.get_or_create(ecole=ecole, libelle=libelle)

            for start, end, creneau in TIME_SLOTS:
                PlageHoraire.objects.update_or_create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    heure_debut=parse_time(start),
                    heure_fin=parse_time(end),
                    defaults={
                        'creneau': creneau,
                    },
                )

            matiere_map = {}
            for row in prof_rows:
                matricule = normalize_spaces(row[0])
                nom = normalize_spaces(row[1] if len(row) > 1 else '')
                prenoms = normalize_spaces(row[2] if len(row) > 2 else '')
                telephone = normalize_spaces(row[3] if len(row) > 3 else '')
                matiere_label = normalize_referential_label(normalize_spaces(row[4] if len(row) > 4 else ''))
                sexe_code = normalize_spaces(row[5] if len(row) > 5 else '').upper()
                type_prof = normalize_spaces(row[6] if len(row) > 6 else '')

                matiere = None
                if matiere_label:
                    matiere = matiere_map.get(matiere_label)
                    if matiere is None:
                        matiere = Matiere.objects.filter(libelle_matiere__iexact=matiere_label).first()
                        if matiere is None:
                            matiere = Matiere.objects.create(libelle_matiere=matiere_label)
                        matiere_map[matiere_label] = matiere

                Enseignant.objects.update_or_create(
                    ecole=ecole,
                    matricule_ens=matricule,
                    defaults={
                        'nom_ens': nom,
                        'prenom_ens': prenoms,
                        'contact_ens': telephone,
                        'libelle_matiere': matiere_label,
                        'matiere': matiere,
                        'type_prof_en_combo': type_prof,
                        'type_prof_en_texte': type_prof,
                        'sexe_ens': sexe_code,
                        'libelle_sexe_ens': sexe_label(sexe_code),
                    },
                )

            for row in personnel_rows:
                matricule = normalize_spaces(row[0])
                nom = normalize_spaces(row[1] if len(row) > 1 else '')
                prenoms = normalize_spaces(row[2] if len(row) > 2 else '')
                telephone = normalize_spaces(row[3] if len(row) > 3 else '')
                fonction_label = normalize_spaces(row[4] if len(row) > 4 else '')
                PersonnelAdministratif.objects.update_or_create(
                    ecole=ecole,
                    matricule_personnel=matricule,
                    defaults={
                        'nom_personnel': nom,
                        'prenoms_personnel': prenoms,
                        'telephone_personnel1': telephone,
                        'fonction_admin': fonction_map.get(fonction_label),
                    },
                )

        self.stdout.write(self.style.SUCCESS('Import des référentiels et du personnel terminé pour CAB0008.'))
