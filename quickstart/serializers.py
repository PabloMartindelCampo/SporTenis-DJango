import os
import re
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers

from .models import Brand, Category, Inventory, InventoryMovement, Sneaker
from .services import register_movement

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def validate_image(image):
    """Shared validation for brand logos and sneaker images."""
    if image is None:
        return image
    ext = os.path.splitext(image.name)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        raise serializers.ValidationError(
            f"Format not allowed ({ext}). Use: {', '.join(sorted(IMAGE_EXTENSIONS))}."
        )
    max_mb = getattr(settings, "MAX_IMAGE_MB", 2)
    if image.size > max_mb * 1024 * 1024:
        raise serializers.ValidationError(f"The image cannot be larger than {max_mb} MB.")
    return image


# ---------------------------------------------------------------- Categories

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "description"]

    def validate_name(self, value):
        qs = Category.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A category with that name already exists.")
        return value


# ---------------------------------------------------------------- Inventory

class InventorySizeSerializer(serializers.ModelSerializer):
    """One size with its stock. Used nested inside Sneaker."""
    low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Inventory
        fields = ["id", "size", "quantity", "min_stock", "low_stock"]

    def validate_size(self, value):
        # Only whole or half sizes: 25, 25.5, 26...
        if (value * 2) % 1 != 0:
            raise serializers.ValidationError("The size must be a whole or half size "
                                              "(e.g. 26 or 26.5).")
        return value


class InventorySerializer(InventorySizeSerializer):
    """/inventory/ endpoint. The quantity only changes through movements."""
    sneaker_name = serializers.CharField(source="sneaker.__str__", read_only=True)
    sku = serializers.CharField(source="sneaker.sku", read_only=True)
    initial_quantity = serializers.IntegerField(write_only=True, required=False, min_value=0,
                                                default=0)

    class Meta(InventorySizeSerializer.Meta):
        fields = ["id", "sneaker", "sku", "sneaker_name", "size", "quantity", "initial_quantity",
                  "min_stock", "low_stock"]
        read_only_fields = ["quantity"]
        validators = []

    def validate(self, attrs):
        sneaker = attrs.get("sneaker", getattr(self.instance, "sneaker", None))
        size = attrs.get("size", getattr(self.instance, "size", None))
        qs = Inventory.objects.filter(sneaker=sneaker, size=size)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                {"size": f"That model already has size {size} registered."}
            )
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        initial_quantity = validated_data.pop("initial_quantity", 0)
        inventory = Inventory.objects.create(quantity=0, **validated_data)
        if initial_quantity:
            register_movement(inventory, InventoryMovement.Type.IN, initial_quantity,
                              user=self.context["request"].user, reason="Initial stock")
            inventory.refresh_from_db()
        return inventory

    def update(self, instance, validated_data):
        validated_data.pop("initial_quantity", None)
        return super().update(instance, validated_data)


class MovementSerializer(serializers.ModelSerializer):
    user = serializers.CharField(source="user.username", read_only=True, default=None)
    sneaker = serializers.CharField(source="inventory.sneaker.__str__", read_only=True)
    size = serializers.DecimalField(source="inventory.size", max_digits=3, decimal_places=1,
                                    read_only=True)

    class Meta:
        model = InventoryMovement
        fields = ["id", "inventory", "sneaker", "size", "type", "quantity", "previous_stock",
                  "resulting_stock", "reason", "user", "date"]
        read_only_fields = ["previous_stock", "resulting_stock", "date"]

    def validate(self, attrs):
        if attrs["type"] != InventoryMovement.Type.ADJUSTMENT and attrs["quantity"] < 1:
            raise serializers.ValidationError(
                {"quantity": "Stock in and stock out movements must be at least 1 pair."}
            )
        if attrs["type"] == InventoryMovement.Type.ADJUSTMENT and not attrs.get("reason"):
            raise serializers.ValidationError(
                {"reason": "Adjustments must include a reason (e.g. physical count)."}
            )
        inv = attrs["inventory"]
        if attrs["type"] == InventoryMovement.Type.OUT and attrs["quantity"] > inv.quantity:
            raise serializers.ValidationError(
                {"quantity": f"Insufficient stock: there are {inv.quantity} pairs in size "
                             f"{inv.size} and you are trying to remove {attrs['quantity']}."}
            )
        return attrs

    def create(self, validated_data):
        # The logic (add, subtract, validate stock) lives in services.py
        return register_movement(user=self.context["request"].user, **validated_data)


# ---------------------------------------------------------------- Brands

class BrandSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "logo"]


class BrandSerializer(serializers.ModelSerializer):
    total_models = serializers.IntegerField(read_only=True)

    class Meta:
        model = Brand
        fields = ["id", "name", "country", "logo", "total_models"]

    def validate_name(self, value):
        qs = Brand.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A brand with that name already exists.")
        return value

    def validate_logo(self, value):
        return validate_image(value)


# ---------------------------------------------------------------- Sneakers

class SneakerSummarySerializer(serializers.ModelSerializer):
    total_stock = serializers.SerializerMethodField()

    class Meta:
        model = Sneaker
        fields = ["id", "sku", "name", "color", "price", "sale_price", "image", "status",
                  "total_stock"]

    def get_total_stock(self, obj):
        return sum(i.quantity for i in obj.inventory.all())


class BrandDetailSerializer(BrandSerializer):
    """Brand with all its sneaker models nested."""
    sneakers = SneakerSummarySerializer(many=True, read_only=True)

    class Meta(BrandSerializer.Meta):
        fields = BrandSerializer.Meta.fields + ["sneakers"]


class SneakerSerializer(serializers.ModelSerializer):
    # Read: full nested objects
    brand = BrandSummarySerializer(read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    # Write: only the IDs
    brand_id = serializers.PrimaryKeyRelatedField(queryset=Brand.objects.all(), source="brand",
                                                  write_only=True)
    category_ids = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all(),
                                                      source="categories", many=True,
                                                      write_only=True, required=False)
    # Nested inventory: always returned and can be sent when creating
    inventory = InventorySizeSerializer(many=True, required=False)

    gender_display = serializers.CharField(source="get_gender_display", read_only=True)
    total_stock = serializers.SerializerMethodField()
    available = serializers.SerializerMethodField()
    is_favorite = serializers.SerializerMethodField()

    class Meta:
        model = Sneaker
        fields = ["id", "sku", "name", "description", "brand", "brand_id", "categories",
                  "category_ids", "color", "gender", "gender_display", "price",
                  "sale_price", "image", "status", "total_stock", "available",
                  "is_favorite", "inventory", "created", "updated"]
        read_only_fields = ["status", "created", "updated"]

    # ----- computed fields

    def get_total_stock(self, obj):
        return sum(i.quantity for i in obj.inventory.all())

    def get_available(self, obj):
        return obj.status == Sneaker.Status.ACTIVE and self.get_total_stock(obj) > 0

    def get_is_favorite(self, obj):
        # In lists it comes annotated from SneakerViewSet (a single query for the whole page)
        if hasattr(obj, "annotated_favorite"):
            return obj.annotated_favorite
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        return obj.favorites.filter(pk=request.user.pk).exists()

    # ----- field validations

    def validate_sku(self, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9-]{4,20}", value):
            raise serializers.ValidationError(
                "The SKU must be 4 to 20 characters long: letters, numbers or hyphens."
            )
        return value

    def validate_name(self, value):
        if len(value.strip()) < 3:
            raise serializers.ValidationError("The name must be at least 3 characters long.")
        return value.strip()

    def validate_price(self, value):
        if value > Decimal("50000"):
            raise serializers.ValidationError("The price cannot be greater than $50,000.")
        return value

    def validate_image(self, value):
        return validate_image(value)

    def validate_inventory(self, value):
        sizes = [item["size"] for item in value]
        repeated = {str(s) for s in sizes if sizes.count(s) > 1}
        if repeated:
            raise serializers.ValidationError(
                f"Repeated sizes: {', '.join(sorted(repeated))}."
            )
        return value

    # ----- validation across several fields

    def validate(self, attrs):
        price = attrs.get("price", getattr(self.instance, "price", None))
        sale_price = attrs.get("sale_price", getattr(self.instance, "sale_price", None))
        if sale_price is not None and price is not None and sale_price >= price:
            raise serializers.ValidationError(
                {"sale_price": "The sale price must be lower than the regular price."}
            )
        if self.instance and "inventory" in attrs:
            raise serializers.ValidationError(
                {"inventory": "The inventory is not edited here; use /api/inventory/ "
                              "or /api/movements/."}
            )
        return attrs

    # ----- creation with nested inventory

    @transaction.atomic
    def create(self, validated_data):
        inventory_data = validated_data.pop("inventory", [])
        categories = validated_data.pop("categories", [])
        sneaker = Sneaker.objects.create(**validated_data)
        sneaker.categories.set(categories)

        user = self.context["request"].user
        for item in inventory_data:
            quantity = item.pop("quantity", 0)
            inv = Inventory.objects.create(sneaker=sneaker, quantity=0, **item)
            if quantity:
                register_movement(inv, InventoryMovement.Type.IN, quantity,
                                  user=user, reason="Initial stock")
        return sneaker


class BestSellerSerializer(SneakerSerializer):
    pairs_sold = serializers.IntegerField(read_only=True)

    class Meta(SneakerSerializer.Meta):
        fields = SneakerSerializer.Meta.fields + ["pairs_sold"]


class StatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Sneaker.Status.choices)


class ImageSerializer(serializers.Serializer):
    image = serializers.ImageField()

    def validate_image(self, value):
        return validate_image(value)


# ---------------------------------------------------------------- Users

class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True,
                                     validators=[validate_password])
    email = serializers.EmailField(required=True)

    class Meta:
        model = User
        fields = ["username", "email", "password"]

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already registered.")
        return value

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already registered.")
        return value

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class UserSerializer(serializers.ModelSerializer):
    total_favorites = serializers.IntegerField(source="favorite_sneakers.count", read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "email", "is_staff", "total_favorites"]
        read_only_fields = ["is_staff"]

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value
