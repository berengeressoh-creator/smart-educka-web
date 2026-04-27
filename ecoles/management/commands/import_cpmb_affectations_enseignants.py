from __future__ import annotations

import csv
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from classes.models import AnneeScolaire, Classe
from ecoles.models import Ecole
from enseignements.models import Enseignant, FaireCourEns


def normalize_spaces(value: str | None) -> str:
    if value is None:
        return ""
    text = str(value).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_key(value: str | None) -> str:
    return normalize_spaces(value).upper()


class Command(BaseCommand):
    help = "Importe les affectations professeur-classe de CAB0008 depuis un CSV préparé."

    def add_arguments(self, parser):
        parser.add_argument("--csv-path", required=True)
        parser.add_argument("--commit", action="store_true")

    def handle(self, *args, **options):
        csv_path = Path(options["csv_path"])
        commit = options["commit"]

        if not csv_path.exists():
            raise CommandError(f"Fichier introuvable: {csv_path}")

        ecole = Ecole.objects.filter(code_unique="CAB0008").first()
        if not ecole:
            raise CommandError("L'école CAB0008 n'existe pas encore dans la base.")

        annee = AnneeScolaire.objects.filter(libelle=ecole.annee_scolaire).first()
        if not annee:
            raise CommandError(f"Année scolaire introuvable: {ecole.annee_scolaire}")

        class_map = {
            normalize_key(classe.libelle): classe
            for classe in Classe.objects.filter(ecole=ecole, annee_scolaire=annee).select_related("niveau", "groupe")
        }

        teacher_map: dict[str, list[Enseignant]] = {}
        for enseignant in Enseignant.objects.filter(ecole=ecole):
            key = normalize_key(f"{enseignant.nom_ens} {enseignant.prenom_ens}")
            teacher_map.setdefault(key, []).append(enseignant)

        duplicate_teacher_keys = {
            key: enseignants for key, enseignants in teacher_map.items() if len(enseignants) > 1
        }
        if duplicate_teacher_keys:
            details = ", ".join(
                f"{key} ({len(enseignants)})" for key, enseignants in sorted(duplicate_teacher_keys.items())
            )
            raise CommandError(f"Noms d'enseignants dupliqués dans la base: {details}")

        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)

        seen_pairs: set[tuple[int, int]] = set()
        missing_teachers: set[str] = set()
        missing_classes: set[str] = set()
        empty_rows = 0
        duplicate_pairs = 0
        prepared: list[tuple[Enseignant, Classe]] = []

        for row in rows:
            teacher_name = normalize_spaces(row.get("NomEtPrenomAnim"))
            class_label = normalize_spaces(row.get("LibelleClasse"))

            if not teacher_name and not class_label:
                empty_rows += 1
                continue
            if not teacher_name or not class_label:
                if teacher_name:
                    missing_classes.add(f"Ligne sans classe pour {teacher_name}")
                else:
                    missing_teachers.add(f"Ligne sans enseignant pour {class_label}")
                continue

            enseignant = teacher_map.get(normalize_key(teacher_name), [None])[0]
            classe = class_map.get(normalize_key(class_label))

            if enseignant is None:
                missing_teachers.add(teacher_name)
                continue
            if classe is None:
                missing_classes.add(class_label)
                continue

            pair = (enseignant.id, classe.id)
            if pair in seen_pairs:
                duplicate_pairs += 1
                continue
            seen_pairs.add(pair)
            prepared.append((enseignant, classe))

        self.stdout.write(self.style.WARNING("Mode simulation" if not commit else "Mode import réel"))
        self.stdout.write(f"Lignes lues: {len(rows)}")
        self.stdout.write(f"Affectations uniques préparées: {len(prepared)}")
        self.stdout.write(f"Doubles ignorés: {duplicate_pairs}")
        self.stdout.write(f"Lignes vides ignorées: {empty_rows}")
        self.stdout.write(f"Enseignants introuvables: {len(missing_teachers)}")
        self.stdout.write(f"Classes introuvables: {len(missing_classes)}")

        if missing_teachers:
            self.stdout.write("Liste enseignants introuvables:")
            for value in sorted(missing_teachers):
                self.stdout.write(f" - {value}")

        if missing_classes:
            self.stdout.write("Liste classes introuvables:")
            for value in sorted(missing_classes):
                self.stdout.write(f" - {value}")

        if not commit:
            self.stdout.write(self.style.SUCCESS("Simulation terminée. Relancez avec --commit pour écrire en base."))
            return

        with transaction.atomic():
            created = 0
            updated = 0
            for enseignant, classe in prepared:
                affectation = FaireCourEns.objects.filter(
                    annee_scolaire=annee.libelle,
                    enseignant=enseignant,
                    classe_de_cour=classe,
                ).first()
                if affectation is None:
                    FaireCourEns.objects.create(
                        annee_scolaire=annee.libelle,
                        enseignant=enseignant,
                        classe_de_cour=classe,
                        libelle_classe=classe.libelle,
                        libelle_niveau=classe.niveau.libelle if classe.niveau else "",
                        groupe=classe.groupe,
                        classe_et_annee_scolaire=f"{classe.libelle} - {annee.libelle}",
                    )
                    created += 1
                    continue

                changed = False
                if affectation.libelle_classe != classe.libelle:
                    affectation.libelle_classe = classe.libelle
                    changed = True
                niveau_label = classe.niveau.libelle if classe.niveau else ""
                if affectation.libelle_niveau != niveau_label:
                    affectation.libelle_niveau = niveau_label
                    changed = True
                if affectation.groupe_id != classe.groupe_id:
                    affectation.groupe = classe.groupe
                    changed = True
                expected = f"{classe.libelle} - {annee.libelle}"
                if affectation.classe_et_annee_scolaire != expected:
                    affectation.classe_et_annee_scolaire = expected
                    changed = True
                if changed:
                    affectation.save()
                    updated += 1

        self.stdout.write(f"Affectations créées: {created}")
        self.stdout.write(f"Affectations mises à jour: {updated}")
        self.stdout.write(self.style.SUCCESS("Import des affectations professeur-classe terminé pour CAB0008."))
