from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Niveau
from ecoles.models import Ecole
from paiements.models import FraisScolarite, ModalitePaiement, Paiement, PaiementLigne, Scolarite
from paiements.views import _repartir_paiement
from students.models import Eleve


NS = {
    'a': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}

SCHOOL_CONFIG = {
    'entete_ligne1': "Republique de Côte d'Ivoire",
    'entete_ligne2': 'Union - Discipline - Travail',
    'entete_ligne3': "Ministère de l'Education Nationale et de l'Alphabétisation",
    'annee_scolaire': '2025-2026',
    'nom_ecole': 'COLLÈGE PRIVÉ MON AVENIR DE BÉOUMI',
    'nom_reduit': 'CPMAB',
    'ville': 'Béoumi',
    'situation_geographique': "Béoumi, N'dèbo",
    'adresse_postale': '0101524086 / 0709261325 / 0757896955',
    'contacts_telephoniques': '',
    'email_ecole': '',
    'code_ecole': '054688',
    'statut_ecole': 'PRIVE',
    'sigle_ecole': 'CPMAB',
    'dren': 'Bouaké 2',
    'directeur_des_etudes': '',
    'code_unique': 'CAB0008',
}

STATUS_MAP = {
    'Affecté(e)': 'AFFECTE',
    'Affecte(e)': 'AFFECTE',
    'Non Affecté(e)': 'NON_AFFECTE',
    'Non Affecte(e)': 'NON_AFFECTE',
    'Prise en charge A': 'PRISE_CHARGE_A',
    'Prise en charge NA': 'PRISE_CHARGE_NA',
    'Prise en charge N A': 'PRISE_CHARGE_NA',
}
SEXE_MAP = {'M': 'M', 'F': 'F'}


@dataclass
class StudentRow:
    matricule: str
    full_name: str
    classe: str
    telephone: str
    sexe: str
    statut: str
    annee: str


@dataclass
class TuitionRow:
    matricule: str
    full_name: str
    niveau: str
    classe: str
    amount: int
    annee: str


def normalize_spaces(value) -> str:
    if value is None:
        return ''
    text = str(value).replace('\xa0', ' ')
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def to_int(value, default=0) -> int:
    if value is None or value == '':
        return default
    text = str(value).strip()
    if not text:
        return default
    return int(Decimal(text))


def amount_label(amount: int) -> str:
    return f"{amount:,}".replace(',', '.')


def split_name(full_name: str) -> tuple[str, str]:
    parts = normalize_spaces(full_name).split(' ')
    if not parts:
        return '', ''
    if len(parts) == 1:
        return parts[0], parts[0]
    return parts[0], ' '.join(parts[1:])


def derive_niveau_from_classe(classe_label: str) -> str:
    classe = normalize_spaces(classe_label)
    parts = classe.split(' ')
    if parts and parts[-1].isdigit():
        return ' '.join(parts[:-1]).strip()
    return classe


def round_to_5000(value: Decimal) -> int:
    rounded = (value / Decimal('5000')).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * Decimal('5000')
    return int(rounded)


def build_main_modalites(total: int) -> list[tuple[str, int]]:
    inscription = 30000 if total >= 120000 else min(30000, total)
    remaining = total - inscription
    if remaining <= 0:
        return [('Inscription', total)]

    first = round_to_5000(Decimal(remaining) / Decimal(3))
    second = round_to_5000(Decimal(remaining - first) / Decimal(2))
    third = total - inscription - first - second
    return [
        ('Inscription', inscription),
        ('1er Versement', first),
        ('2eme Versement', second),
        ('3eme Versement', third),
    ]


def build_special_modalites() -> list[tuple[str, int]]:
    return [
        ('Inscription', 30000),
        ('Frais Annexes', 35000),
    ]


def payment_amount(modalites: list[tuple[str, int]], student_index: int) -> int:
    if student_index % 3 == 0:
        return sum(amount for _, amount in modalites)
    if len(modalites) >= 4:
        return modalites[0][1] + modalites[1][1]
    return modalites[0][1]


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


def parse_students(path: Path) -> list[StudentRow]:
    rows = read_xlsx_rows(path)
    students = []
    for row in rows[1:]:
        if not row or not normalize_spaces(row[0] if len(row) > 0 else ''):
            continue
        students.append(StudentRow(
            matricule=normalize_spaces(row[0] if len(row) > 0 else ''),
            full_name=normalize_spaces(row[1] if len(row) > 1 else ''),
            classe=normalize_spaces(row[2] if len(row) > 2 else ''),
            telephone=normalize_spaces(row[3] if len(row) > 3 else ''),
            sexe=SEXE_MAP.get(normalize_spaces(row[4] if len(row) > 4 else '').upper(), 'M'),
            statut=STATUS_MAP.get(normalize_spaces(row[5] if len(row) > 5 else ''), 'AFFECTE'),
            annee=normalize_spaces(row[6] if len(row) > 6 else SCHOOL_CONFIG['annee_scolaire']),
        ))
    return students


def parse_tuitions(path: Path) -> dict[str, TuitionRow]:
    rows = read_xlsx_rows(path)
    mapping = {}
    for row in rows[1:]:
        matricule = normalize_spaces(row[0] if len(row) > 0 else '')
        if not matricule or matricule.lower() in {'somme', 'compteur'}:
            continue
        amount = to_int(row[4] if len(row) > 4 else 0)
        if amount <= 0:
            continue
        mapping[matricule] = TuitionRow(
            matricule=matricule,
            full_name=normalize_spaces(row[1] if len(row) > 1 else ''),
            niveau=normalize_spaces(row[2] if len(row) > 2 else ''),
            classe=normalize_spaces(row[3] if len(row) > 3 else ''),
            amount=amount,
            annee=normalize_spaces(row[5] if len(row) > 5 else SCHOOL_CONFIG['annee_scolaire']),
        )
    return mapping


class Command(BaseCommand):
    help = 'Importe l\'école CPMAB, ses élèves, ses scolarités et ses paiements depuis les fichiers Excel fournis.'

    def add_arguments(self, parser):
        parser.add_argument('--eleves-xlsx', required=True)
        parser.add_argument('--scolarites-xlsx', required=True)
        parser.add_argument('--commit', action='store_true', help='Enregistre réellement les données en base.')

    def handle(self, *args, **options):
        eleves_path = Path(options['eleves_xlsx'])
        scolarites_path = Path(options['scolarites_xlsx'])
        commit = options['commit']

        if not eleves_path.exists():
            raise CommandError(f'Fichier introuvable: {eleves_path}')
        if not scolarites_path.exists():
            raise CommandError(f'Fichier introuvable: {scolarites_path}')
        if Ecole.objects.filter(code_unique=SCHOOL_CONFIG['code_unique']).exists():
            raise CommandError(
                f"Une école avec le code unique {SCHOOL_CONFIG['code_unique']} existe déjà. "
                'Supprimez-la manuellement ou changez le code unique avant de relancer l\'import.'
            )

        students = parse_students(eleves_path)
        tuition_map = parse_tuitions(scolarites_path)
        unique_amounts = sorted({row.amount for row in tuition_map.values() if row.amount > 0})
        missing_tuition_count = sum(1 for student in students if student.matricule not in tuition_map)
        sold_count = sum(1 for idx, _ in enumerate(students, start=1) if idx % 3 == 0)
        partial_count = len(students) - sold_count

        self.stdout.write(self.style.WARNING('Mode simulation' if not commit else 'Mode import réel'))
        self.stdout.write(f'Élèves détectés: {len(students)}')
        self.stdout.write(f'Scolarités fichier 2: {len(tuition_map)}')
        self.stdout.write(f'Montants uniques fichier 2: {unique_amounts}')
        self.stdout.write(f'Élèves hors fichier 2: {missing_tuition_count}')
        self.stdout.write(f'Paiements prévus: {len(students)} ({sold_count} soldés, {partial_count} partiels)')

        if not commit:
            self.stdout.write(self.style.SUCCESS('Simulation terminée. Relancez avec --commit pour écrire en base.'))
            return

        with transaction.atomic():
            ecole = Ecole.objects.create(**SCHOOL_CONFIG)
            annee, _ = AnneeScolaire.objects.get_or_create(libelle=SCHOOL_CONFIG['annee_scolaire'])
            EcoleAnneeScolaire.objects.filter(ecole=ecole, is_active=True).update(is_active=False)
            EcoleAnneeScolaire.objects.get_or_create(ecole=ecole, annee_scolaire=annee, defaults={'is_active': True})
            EcoleAnneeScolaire.objects.filter(ecole=ecole, annee_scolaire=annee).update(is_active=True)

            niveaux_cache: dict[str, Niveau] = {}
            classes_cache: dict[str, Classe] = {}
            scolarites_cache: dict[int, Scolarite] = {}

            for amount in unique_amounts:
                scolarite = Scolarite.objects.create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    niveau=None,
                    libelle=f"Scolarité {amount_label(amount)}",
                    montant_total=amount,
                    is_active=True,
                )
                for ordre, (libelle, montant) in enumerate(build_main_modalites(amount), start=1):
                    ModalitePaiement.objects.create(
                        ecole=ecole,
                        scolarite=scolarite,
                        libelle=libelle,
                        ordre=ordre,
                        montant=montant,
                    )
                scolarites_cache[amount] = scolarite

            special_scolarite = Scolarite.objects.create(
                ecole=ecole,
                annee_scolaire=annee,
                niveau=None,
                libelle='Scolarité spéciale 65.000',
                montant_total=65000,
                is_active=True,
            )
            for ordre, (libelle, montant) in enumerate(build_special_modalites(), start=1):
                ModalitePaiement.objects.create(
                    ecole=ecole,
                    scolarite=special_scolarite,
                    libelle=libelle,
                    ordre=ordre,
                    montant=montant,
                )

            for index, student in enumerate(students, start=1):
                classe_label = normalize_spaces(student.classe)
                niveau_label = derive_niveau_from_classe(classe_label)
                niveau = niveaux_cache.get(niveau_label)
                if niveau is None:
                    niveau, _ = Niveau.objects.get_or_create(libelle=niveau_label)
                    niveaux_cache[niveau_label] = niveau

                classe = classes_cache.get(classe_label)
                if classe is None:
                    classe = Classe.objects.create(
                        ecole=ecole,
                        libelle=classe_label,
                        niveau=niveau,
                        annee_scolaire=annee,
                        capacite_max=120,
                        cycle='COLLEGE' if 'ème' in niveau_label else 'LYCEE',
                        is_active=True,
                    )
                    classes_cache[classe_label] = classe

                nom, prenoms = split_name(student.full_name)
                eleve = Eleve.objects.create(
                    ecole=ecole,
                    classe=classe,
                    matricule=student.matricule,
                    nom=nom,
                    prenoms=prenoms,
                    sexe=student.sexe,
                    telephone1=student.telephone or None,
                    statut=student.statut,
                    niveau=niveau_label,
                    montant_scolarite=0,
                )

                tuition = tuition_map.get(student.matricule)
                if tuition and tuition.amount in scolarites_cache:
                    scolarite = scolarites_cache[tuition.amount]
                else:
                    scolarite = special_scolarite

                frais = FraisScolarite.objects.create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    eleve=eleve,
                    scolarite=scolarite,
                    actif=True,
                )
                Eleve.objects.filter(pk=eleve.pk).update(montant_scolarite=scolarite.montant_total)

                modalites = list(scolarite.modalites.order_by('ordre').values_list('libelle', 'montant'))
                montant_paiement = payment_amount(modalites, index)
                paiement = Paiement.objects.create(
                    ecole=ecole,
                    annee_scolaire=annee,
                    eleve=eleve,
                    frais=frais,
                    montant=montant_paiement,
                    mode='ESPECES',
                    libelle='Paiement importé',
                    date_paiement=timezone.localdate(),
                )
                _repartir_paiement(paiement)

        self.stdout.write(self.style.SUCCESS(
            f"Import terminé: école '{SCHOOL_CONFIG['nom_ecole']}', {len(students)} élèves, {len(unique_amounts) + 1} scolarités et {len(students)} paiements créés."
        ))

