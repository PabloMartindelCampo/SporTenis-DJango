"""python manage.py load_data

Creates test users, brands, categories, sneakers with stock per size and some sales.
Running it again does not duplicate anything.
"""
import io
import random
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from rest_framework.authtoken.models import Token

from quickstart.models import Brand, Category, Inventory, InventoryMovement, Sneaker
from quickstart.services import register_movement

BRANDS = [("Nike", "United States"), ("Adidas", "Germany"), ("Puma", "Germany"),
          ("New Balance", "United States"), ("Converse", "United States"),
          ("Vans", "United States")]

CATEGORIES = [("Running", "For running"), ("Basketball", "For the court"),
              ("Casual", "Everyday wear"), ("Soccer", "Soccer cleats and shoes"),
              ("Skate", "Flat, durable sole"), ("Training", "Gym and training")]

# sku, name, brand, categories, color, gender, price, sale price, hex color
SNEAKERS = [
    ("NK-PEG41-NG", "Pegasus 41", "Nike", ["Running"], "Black/White", "U", "2899", None, "#1f2937"),
    ("NK-AF1-BL", "Air Force 1 '07", "Nike", ["Casual"], "White", "U", "2499", "2199", "#e5e7eb"),
    ("NK-LBJ22-RJ", "LeBron XXII", "Nike", ["Basketball"], "Red", "M", "4599", None, "#b91c1c"),
    ("AD-ULTRA-GR", "Ultraboost 5", "Adidas", ["Running"], "Gray", "W", "3799", "3299", "#6b7280"),
    ("AD-SAMBA-NG", "Samba OG", "Adidas", ["Casual", "Soccer"], "Black", "U", "2399", None, "#111827"),
    ("AD-PRED-AZ", "Predator League", "Adidas", ["Soccer"], "Blue", "M", "1899", None, "#1d4ed8"),
    ("PM-SUEDE-VD", "Suede Classic", "Puma", ["Casual"], "Green", "U", "1699", "1399", "#15803d"),
    ("PM-VELO-NR", "Velocity Nitro 3", "Puma", ["Running"], "Orange", "W", "2799", None, "#ea580c"),
    ("NB-574-GR", "574 Core", "New Balance", ["Casual"], "Gray", "U", "2199", None, "#9ca3af"),
    ("NB-990V6-AZ", "990v6", "New Balance", ["Running", "Casual"], "Navy blue", "M", "4999", None, "#1e3a8a"),
    ("CV-CHUCK-NG", "Chuck Taylor All Star", "Converse", ["Casual"], "Black", "U", "1299", None, "#0f172a"),
    ("VN-OLDSK-NB", "Old Skool", "Vans", ["Skate", "Casual"], "Black/White", "U", "1599", None, "#27272a"),
    ("NK-METCON-BL", "Metcon 9", "Nike", ["Training"], "White", "W", "2999", None, "#f3f4f6"),
    ("PM-KIDS-RS", "Smash v2 Kids", "Puma", ["Casual"], "Pink", "K", "899", None, "#db2777"),
]

ADULT_SIZES = ["24", "24.5", "25", "25.5", "26", "26.5", "27", "27.5", "28", "29"]
KIDS_SIZES = ["17", "18", "19", "20", "21"]


def placeholder_image(text, color_hex):
    """Generates a simple PNG with the sneaker name (requires Pillow)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (600, 400), color_hex)
    d = ImageDraw.Draw(img)
    light = sum(int(color_hex[i:i + 2], 16) for i in (1, 3, 5)) > 450
    ink = "#111111" if light else "#ffffff"
    # Very simple sneaker silhouette
    d.rounded_rectangle([120, 210, 480, 280], radius=30, outline=ink, width=6)
    d.polygon([(140, 210), (220, 140), (330, 150), (380, 210)], outline=ink, width=6)
    d.line([(120, 300), (480, 300)], fill=ink, width=8)
    d.text((300, 350), text, fill=ink, anchor="mm", font_size=28)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return ContentFile(buffer.getvalue())


class Command(BaseCommand):
    help = "Loads sample data for the SporTenis store."

    def handle(self, *args, **options):
        random.seed(42)

        admin, created = User.objects.get_or_create(
            username="admin", defaults={"email": "admin@sportenis.local", "is_staff": True,
                                        "is_superuser": True})
        if created:
            admin.set_password("Admin12345")
            admin.save()
        customer, created = User.objects.get_or_create(
            username="customer", defaults={"email": "customer@sportenis.local"})
        if created:
            customer.set_password("Customer12345")
            customer.save()
        for u in (admin, customer):
            Token.objects.get_or_create(user=u)

        brands = {n: Brand.objects.get_or_create(name=n, defaults={"country": c})[0]
                  for n, c in BRANDS}
        categories = {n: Category.objects.get_or_create(name=n, defaults={"description": d})[0]
                      for n, d in CATEGORIES}

        new_count = 0
        for sku, name, brand, cats, color, gender, price, sale, hex_ in SNEAKERS:
            if Sneaker.objects.filter(sku=sku).exists():
                continue
            sneaker = Sneaker.objects.create(
                sku=sku, name=name, brand=brands[brand], color=color, gender=gender,
                price=Decimal(price), sale_price=Decimal(sale) if sale else None,
                description=f"{brand} {name} in {color.lower()}.",
            )
            sneaker.categories.set([categories[c] for c in cats])
            sneaker.image.save(f"{sku.lower()}.png",
                               placeholder_image(f"{brand} {name}", hex_), save=True)

            sizes = KIDS_SIZES if gender == "K" else ADULT_SIZES
            for size in sizes:
                inv = Inventory.objects.create(sneaker=sneaker, size=Decimal(size), quantity=0)
                quantity = random.choice([0, 1, 2, 3, 5, 8, 10, 12])
                if quantity:
                    register_movement(inv, InventoryMovement.Type.IN, quantity,
                                      user=admin, reason="Initial stock")
                    # Some sales so there is history
                    if quantity > 3 and random.random() < 0.5:
                        register_movement(inv, InventoryMovement.Type.OUT,
                                          random.randint(1, 3), user=admin,
                                          reason="In-store sale")
            new_count += 1

        # The Chuck Taylor is discontinued to test the status filter
        Sneaker.objects.filter(sku="CV-CHUCK-NG").update(status=Sneaker.Status.DISCONTINUED)
        # The customer already has a couple of favorites
        for sku in ("NK-AF1-BL", "AD-SAMBA-NG"):
            Sneaker.objects.get(sku=sku).favorites.add(customer)

        self.stdout.write(self.style.SUCCESS(f"Done: {new_count} new sneakers."))
        self.stdout.write("Test users:")
        self.stdout.write(f"  admin    / Admin12345     token: {admin.auth_token.key}")
        self.stdout.write(f"  customer / Customer12345  token: {customer.auth_token.key}")
