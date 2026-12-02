import django_filters
from django.db.models import Exists, OuterRef

from .models import Brand, Category, Inventory, Sneaker


class SneakerFilter(django_filters.FilterSet):
    """Filters for /api/sneakers/.

    Examples:
        ?brand=1
        ?category=2
        ?gender=W
        ?min_price=1000&max_price=2500
        ?size=26.5          -> only models with stock in that size
        ?available=true     -> active and in stock
        ?on_sale=true
    """
    brand = django_filters.ModelMultipleChoiceFilter(queryset=Brand.objects.all())
    category = django_filters.ModelMultipleChoiceFilter(field_name="categories",
                                                        queryset=Category.objects.all())
    min_price = django_filters.NumberFilter(field_name="price", lookup_expr="gte")
    max_price = django_filters.NumberFilter(field_name="price", lookup_expr="lte")
    size = django_filters.NumberFilter(method="filter_size")
    available = django_filters.BooleanFilter(method="filter_available")
    on_sale = django_filters.BooleanFilter(field_name="sale_price", lookup_expr="isnull",
                                           exclude=True)

    class Meta:
        model = Sneaker
        fields = ["brand", "category", "gender", "status", "color"]

    def filter_size(self, queryset, name, value):
        in_stock = Inventory.objects.filter(sneaker=OuterRef("pk"), size=value, quantity__gt=0)
        return queryset.filter(Exists(in_stock))

    def filter_available(self, queryset, name, value):
        in_stock = Inventory.objects.filter(sneaker=OuterRef("pk"), quantity__gt=0)
        available = queryset.filter(Exists(in_stock), status=Sneaker.Status.ACTIVE)
        if value:
            return available
        return queryset.exclude(pk__in=available.values("pk"))


class InventoryFilter(django_filters.FilterSet):
    """?sneaker=3  ?size=27  ?brand=1  ?out_of_stock=true"""
    brand = django_filters.NumberFilter(field_name="sneaker__brand")
    out_of_stock = django_filters.BooleanFilter(method="filter_out_of_stock")

    class Meta:
        model = Inventory
        fields = ["sneaker", "size"]

    def filter_out_of_stock(self, queryset, name, value):
        return queryset.filter(quantity=0) if value else queryset.filter(quantity__gt=0)
