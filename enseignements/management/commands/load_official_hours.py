import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from classes.models import AnneeScolaire
from ecoles.models import Ecole
from enseignements.services.official_hours import (
    OFFICIAL_HOURS_DEFAULT_SOURCE,
    upsert_official_hours_from_records,
)


class Command(BaseCommand):
    help = "Charge les horaires officiels du secondaire general en base."

    def add_arguments(self, parser):
        parser.add_argument("--annee", required=True, help="Libelle de l'annee scolaire cible. Ex: 2025-2026")
        parser.add_argument(
            "--fichier",
            default=str(
                Path(__file__).resolve().parents[2]
                / "data"
                / "official_hours_ci_secondary_2025_2026.json"
            ),
            help="Fichier JSON a charger.",
        )
        parser.add_argument("--ecole-id", type=int, help="Charge les horaires pour une ecole donnee.")
        parser.add_argument(
            "--source",
            default=OFFICIAL_HOURS_DEFAULT_SOURCE,
            help="Texte source a enregistrer sur les horaires.",
        )

    def handle(self, *args, **options):
        annee = AnneeScolaire.objects.filter(libelle=options["annee"]).first()
        if not annee:
            raise CommandError(f"Annee scolaire introuvable: {options['annee']}")

        ecole = None
        if options.get("ecole_id"):
            ecole = Ecole.objects.filter(pk=options["ecole_id"]).first()
            if not ecole:
                raise CommandError(f"Ecole introuvable: {options['ecole_id']}")

        file_path = Path(options["fichier"])
        if not file_path.exists():
            raise CommandError(f"Fichier introuvable: {file_path}")

        records = json.loads(file_path.read_text(encoding="utf-8"))
        count = upsert_official_hours_from_records(
            annee_scolaire=annee,
            records=records,
            ecole=ecole,
            source_reference=options["source"],
        )
        scope = f"ecole #{ecole.id}" if ecole else "reference nationale"
        self.stdout.write(self.style.SUCCESS(f"{count} horaire(s) officiel(s) charges pour {scope} sur {annee.libelle}"))
