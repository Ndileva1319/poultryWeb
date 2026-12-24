"""Idempotent seed of the poultry catalogue.

Creates missing products and never overwrites live stock (safe to run on every
deploy). Use --reset-stock to restore the seed stock levels explicitly."""
from decimal import Decimal

from django.core.management import BaseCommand
from django.core.management.color import no_style
from django.db import connection, transaction

from catalog.models import Product
from catalog.seed import PRODUCTS


class Command(BaseCommand):
    help = "Seed the 9 Dolly & Sabby poultry products (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--reset-stock", action="store_true", help="Reset stock to the seed values.")

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        for row in PRODUCTS:
            defaults = {k: v for k, v in row.items() if k != "id"}
            defaults["price"] = Decimal(defaults["price"])
            product, was_created = Product.objects.get_or_create(id=row["id"], defaults=defaults)
            created += int(was_created)
            if not was_created and options["reset_stock"]:
                product.stock = row["stock"]
                product.save(update_fields=["stock", "updated_at"])
        # Explicit IDs were inserted: move the PostgreSQL sequence past them.
        for sql in connection.ops.sequence_reset_sql(no_style(), [Product]):
            with connection.cursor() as cursor:
                cursor.execute(sql)
        if options["verbosity"] > 0:
            self.stdout.write(self.style.SUCCESS(
                f"Catalogue seeded: {created} created, {len(PRODUCTS) - created} already present."))
