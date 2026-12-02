from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import Sum


class Brand(models.Model):
    name = models.CharField(max_length=60, unique=True)
    country = models.CharField(max_length=60, blank=True)
    logo = models.ImageField(upload_to="brands/", blank=True, null=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Category(models.Model):
    """Running, Basketball, Casual, Soccer, etc."""
    name = models.CharField(max_length=60, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Sneaker(models.Model):
    class Gender(models.TextChoices):
        MEN = "M", "Men"
        WOMEN = "W", "Women"
        UNISEX = "U", "Unisex"
        KIDS = "K", "Kids"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        DISCONTINUED = "DISCONTINUED", "Discontinued"

    # Relationships
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="sneakers")
    categories = models.ManyToManyField(Category, related_name="sneakers", blank=True)

    # Product data
    sku = models.CharField("SKU", max_length=20, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    color = models.CharField(max_length=40)
    gender = models.CharField(max_length=1, choices=Gender.choices, default=Gender.UNISEX)
    price = models.DecimalField(max_digits=8, decimal_places=2,
                                validators=[MinValueValidator(Decimal("0.01"))])
    sale_price = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    image = models.ImageField(upload_to="sneakers/", blank=True, null=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.ACTIVE)

    # Users who marked it as a favorite (many-to-many with User)
    favorites = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="favorite_sneakers",
                                       blank=True)

    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.brand} {self.name} ({self.color})"

    @property
    def total_stock(self):
        return self.inventory.aggregate(total=Sum("quantity"))["total"] or 0

    @property
    def available(self):
        return self.status == self.Status.ACTIVE and self.total_stock > 0


class Inventory(models.Model):
    """Stock of a sneaker model in a specific size."""
    sneaker = models.ForeignKey(Sneaker, on_delete=models.CASCADE, related_name="inventory")
    size = models.DecimalField(max_digits=3, decimal_places=1,
                               validators=[MinValueValidator(Decimal("12")),
                                           MaxValueValidator(Decimal("35"))])
    quantity = models.PositiveIntegerField(default=0)
    min_stock = models.PositiveIntegerField(default=2)

    class Meta:
        ordering = ["sneaker", "size"]
        verbose_name_plural = "inventory"
        constraints = [
            models.UniqueConstraint(fields=["sneaker", "size"], name="unique_sneaker_size"),
        ]

    def __str__(self):
        return f"{self.sneaker.sku} size {self.size}: {self.quantity}"

    @property
    def low_stock(self):
        return self.quantity <= self.min_stock


class InventoryMovement(models.Model):
    """Stock history: stock in, stock out and adjustments. It is never edited or deleted."""

    class Type(models.TextChoices):
        IN = "IN", "Stock in"                 # new merchandise: adds
        OUT = "OUT", "Stock out"              # sale or loss: subtracts
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"  # physical count: sets the quantity

    inventory = models.ForeignKey(Inventory, on_delete=models.CASCADE, related_name="movements")
    type = models.CharField(max_length=10, choices=Type.choices)
    quantity = models.PositiveIntegerField()
    previous_stock = models.PositiveIntegerField()
    resulting_stock = models.PositiveIntegerField()
    reason = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             null=True, related_name="inventory_movements")
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.get_type_display()} {self.quantity} - {self.inventory}"
