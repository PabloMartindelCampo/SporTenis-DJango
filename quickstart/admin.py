from django.contrib import admin, messages
from django.db.models import Count, IntegerField, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils.html import format_html

from .models import Brand, Category, Inventory, InventoryMovement, Sneaker
from .services import register_movement

admin.site.site_header = "SporTenis - Administration"
admin.site.site_title = "SporTenis"
admin.site.index_title = "Catalog and inventory"


def thumbnail(image, height=50):
    if not image:
        return "—"
    return format_html('<img src="{}" style="height:{}px;border-radius:4px;" />',
                       image.url, height)


class SneakerInline(admin.TabularInline):
    model = Sneaker
    fields = ["sku", "name", "color", "price", "status"]
    extra = 0
    show_change_link = True


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ["name", "country", "total_models", "logo_preview"]
    search_fields = ["name", "country"]
    inlines = [SneakerInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_total=Count("sneakers"))

    @admin.display(description="Models", ordering="_total")
    def total_models(self, obj):
        return obj._total

    @admin.display(description="Logo")
    def logo_preview(self, obj):
        return thumbnail(obj.logo, 30)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "description"]
    search_fields = ["name"]


class InventoryInline(admin.TabularInline):
    model = Inventory
    fields = ["size", "quantity", "min_stock"]
    extra = 1


@admin.register(Sneaker)
class SneakerAdmin(admin.ModelAdmin):
    list_display = ["image_preview", "sku", "name", "brand", "color", "gender", "price",
                    "sale_price", "stock", "status"]
    list_display_links = ["image_preview", "sku", "name"]
    list_filter = ["status", "gender", "brand", "categories"]
    list_editable = ["price", "sale_price"]
    search_fields = ["sku", "name", "color", "brand__name"]
    filter_horizontal = ["categories"]
    readonly_fields = ["large_image_preview", "created", "updated"]
    inlines = [InventoryInline]
    actions = ["discontinue", "activate"]
    fieldsets = [
        ("Product", {"fields": ["sku", "name", "brand", "categories", "description"]}),
        ("Details", {"fields": ["color", "gender", "status"]}),
        ("Price", {"fields": ["price", "sale_price"]}),
        ("Image", {"fields": ["image", "large_image_preview"]}),
        ("Dates", {"fields": ["created", "updated"], "classes": ["collapse"]}),
    ]

    def get_queryset(self, request):
        # Subquery so the category filter does not duplicate the sum
        stock = (Inventory.objects.filter(sneaker=OuterRef("pk")).values("sneaker")
                 .annotate(total=Sum("quantity")).values("total"))
        return (super().get_queryset(request).select_related("brand")
                .annotate(_stock=Coalesce(Subquery(stock, output_field=IntegerField()), 0)))

    @admin.display(description="Stock", ordering="_stock")
    def stock(self, obj):
        return obj._stock

    @admin.display(description="Image")
    def image_preview(self, obj):
        return thumbnail(obj.image)

    @admin.display(description="Preview")
    def large_image_preview(self, obj):
        return thumbnail(obj.image, 200)

    @admin.action(description="Mark as discontinued")
    def discontinue(self, request, queryset):
        n = queryset.update(status=Sneaker.Status.DISCONTINUED)
        self.message_user(request, f"{n} model(s) discontinued.", messages.SUCCESS)

    @admin.action(description="Mark as active")
    def activate(self, request, queryset):
        n = queryset.update(status=Sneaker.Status.ACTIVE)
        self.message_user(request, f"{n} model(s) activated.", messages.SUCCESS)

    def save_formset(self, request, form, formset, change):
        """If a quantity is changed from the admin, it is recorded as a movement."""
        if formset.model is not Inventory:
            return super().save_formset(request, form, formset, change)

        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            obj.delete()
        for inv in instances:
            new = inv.quantity
            if inv.pk is None:
                inv.quantity = 0
                inv.save()
                if new:
                    register_movement(inv, InventoryMovement.Type.IN, new,
                                      user=request.user, reason="Added from the admin")
            else:
                previous = Inventory.objects.get(pk=inv.pk).quantity
                inv.quantity = previous
                inv.save()
                if new != previous:
                    register_movement(inv, InventoryMovement.Type.ADJUSTMENT, new,
                                      user=request.user, reason="Adjusted from the admin")
        formset.save_m2m()


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = ["sneaker", "size", "quantity", "min_stock", "stock_ok"]
    list_filter = ["sneaker__brand", "size"]
    search_fields = ["sneaker__name", "sneaker__sku"]
    readonly_fields = ["quantity"]  # the quantity changes through movements

    @admin.display(description="Stock OK", boolean=True)
    def stock_ok(self, obj):
        return not obj.low_stock


@admin.register(InventoryMovement)
class InventoryMovementAdmin(admin.ModelAdmin):
    """Read-only history."""
    list_display = ["date", "type", "inventory", "quantity", "previous_stock",
                    "resulting_stock", "user", "reason"]
    list_filter = ["type", "date", "inventory__sneaker__brand"]
    search_fields = ["reason", "inventory__sneaker__name", "inventory__sneaker__sku"]
    date_hierarchy = "date"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
