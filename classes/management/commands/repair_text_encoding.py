from django.core.management.base import BaseCommand
from django.db import transaction

from classes.models import Classe, Niveau
from paiements.models import Scolarite
from smart_educka.text_encoding import repair_text_encoding


class Command(BaseCommand):
    help = "Audit and repair common accent corruption in production labels."

    def add_arguments(self, parser):
        parser.add_argument(
            "--commit",
            action="store_true",
            help="Persist changes instead of running in dry-run mode.",
        )

    def handle(self, *args, **options):
        commit = options["commit"]
        targets = [
            (Niveau, "libelle"),
            (Classe, "libelle"),
            (Scolarite, "libelle"),
        ]

        total_changes = 0
        self.stdout.write(self.style.WARNING(
            "Dry-run mode: no database changes will be saved."
            if not commit
            else "Commit mode: repaired values will be saved."
        ))

        for model, field_name in targets:
            model_changes = 0
            queryset = model.objects.all().order_by("pk")
            for obj in queryset.iterator():
                original = getattr(obj, field_name)
                repaired = repair_text_encoding(original)
                if repaired == original:
                    continue

                model_changes += 1
                total_changes += 1
                self.stdout.write(
                    f"[{model.__name__} #{obj.pk}] {field_name}: {original!r} -> {repaired!r}"
                )

                if commit:
                    setattr(obj, field_name, repaired)
                    with transaction.atomic():
                        obj.save(update_fields=[field_name])

            if model_changes:
                self.stdout.write(self.style.SUCCESS(
                    f"{model.__name__}: {model_changes} change(s) detected."
                ))
            else:
                self.stdout.write(f"{model.__name__}: no corruption detected.")

        if not total_changes:
            self.stdout.write(self.style.SUCCESS("No text corruption detected."))
        elif not commit:
            self.stdout.write(self.style.WARNING(
                "Run `python manage.py repair_text_encoding --commit` on production to apply these repairs."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Repair complete. {total_changes} field(s) updated."
            ))
