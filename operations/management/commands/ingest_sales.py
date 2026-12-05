import json
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from operations.etl import ingest


class Command(BaseCommand):
    help = "Ingest a versioned sales CSV into the merchant warehouse."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--owner", required=True)

    def handle(self, *args, **options):
        owner = get_user_model().objects.get(username=options["owner"])
        run = ingest(owner, options["path"])
        self.stdout.write(json.dumps({field: getattr(run, field) for field in
                                     ["id", "status", "input_rows", "loaded", "unchanged", "rejected"]}))
