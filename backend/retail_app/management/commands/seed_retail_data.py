"""Management command to seed RetailAI_Data sample branch rows into the DB."""

from django.core.management.base import BaseCommand
from retail_app.services.sheet_sync import seed_sample_entries


class Command(BaseCommand):
    help = "Seed the 5 sample branch entries if the BranchEntry table is empty."

    def handle(self, *args, **options):
        created = seed_sample_entries()
        if created:
            self.stdout.write(self.style.SUCCESS(f"Seeded {created} sample branch entries."))
        else:
            self.stdout.write("Database already contains branch entries; skipping seed.")
