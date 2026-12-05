import secrets
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.authtoken.models import Token
from operations.models import Product, StockMovement


class Command(BaseCommand):
    help = "Create an isolated synthetic demo merchant and print its local API token."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")

    @transaction.atomic
    def handle(self, *args, **options):
        if get_user_model().objects.filter(username=options["username"]).exists():
            raise CommandError("Username exists. Choose another; existing credentials are never replaced.")
        user = get_user_model().objects.create_user(username=options["username"], password=secrets.token_urlsafe(32))
        token = Token.objects.create(user=user)
        for sku, name, price, stock in [("TEA-01", "Tea pack", "120.00", 40), ("RICE-01", "Rice bag", "650.00", 12)]:
            product = Product.objects.create(owner=user, sku=sku, name=name, unit_price=price, stock=stock)
            StockMovement.objects.create(product=product, delta=stock, reason="initial")
        self.stdout.write(f"Demo merchant: {user.username}\nLocal API token (keep private): {token.key}")
