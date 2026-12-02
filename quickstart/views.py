from django.contrib.auth.models import User
from django.db.models import (BooleanField, Count, Exists, F, IntegerField, OuterRef, Subquery,
                              Sum, Value)
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Coalesce
from rest_framework import generics, mixins, permissions, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .filters import InventoryFilter, SneakerFilter
from .models import Brand, Category, Inventory, InventoryMovement, Sneaker
from .permissions import IsAdminOrReadOnly
from .serializers import (BestSellerSerializer, BrandDetailSerializer, BrandSerializer,
                          CategorySerializer, ImageSerializer, InventorySerializer,
                          InventorySizeSerializer, MovementSerializer, RegisterSerializer,
                          SneakerSerializer, StatusSerializer, UserSerializer)


# ====================================================================== Catalog

class BrandViewSet(viewsets.ModelViewSet):
    """Brand CRUD. The detail view (/brands/<id>/) includes its sneakers nested."""
    permission_classes = [IsAdminOrReadOnly]
    search_fields = ["name", "country"]
    ordering_fields = ["name", "total_models"]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        qs = Brand.objects.annotate(total_models=Count("sneakers")).order_by("name")
        if self.action == "retrieve":
            qs = qs.prefetch_related("sneakers__inventory")
        return qs

    def get_serializer_class(self):
        if self.action == "retrieve":
            return BrandDetailSerializer
        return BrandSerializer

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "A brand that has registered sneakers cannot be deleted."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrReadOnly]
    search_fields = ["name"]


class SneakerViewSet(viewsets.ModelViewSet):
    """Sneaker catalog.

    Besides the CRUD it has these custom actions:
      POST/DELETE  /sneakers/<id>/favorite/      add to / remove from my favorites
      GET          /sneakers/favorites/          my favorites
      PATCH        /sneakers/<id>/status/        activate / discontinue (admin)
      POST         /sneakers/<id>/image/         upload image (admin)
      GET          /sneakers/<id>/availability/  sizes in stock
      GET          /sneakers/best-sellers/       sneakers ordered by pairs sold
    """
    serializer_class = SneakerSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = SneakerFilter
    search_fields = ["name", "sku", "color", "brand__name", "description"]
    ordering_fields = ["price", "name", "created", "stock"]
    ordering = ["-created"]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        stock = (Inventory.objects.filter(sneaker=OuterRef("pk"))
                 .values("sneaker").annotate(total=Sum("quantity")).values("total"))
        # is_favorite is computed in the same query with Exists, instead of one query per sneaker
        user = self.request.user
        if user.is_authenticated:
            favorite = Exists(Sneaker.favorites.through.objects.filter(sneaker=OuterRef("pk"),
                                                                       user=user))
        else:
            favorite = Value(False, output_field=BooleanField())
        return (Sneaker.objects
                .select_related("brand")
                .prefetch_related("categories", "inventory")
                .annotate(stock=Coalesce(Subquery(stock, output_field=IntegerField()), 0),
                          annotated_favorite=favorite))

    def destroy(self, request, *args, **kwargs):
        sneaker = self.get_object()
        sold = InventoryMovement.objects.filter(
            inventory__sneaker=sneaker, type=InventoryMovement.Type.OUT).exists()
        if sold:
            return Response(
                {"detail": "This model already has registered sales; discontinue it with "
                           "PATCH /api/sneakers/<id>/status/ instead of deleting it."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    # ------------------------------------------------------------ custom actions

    @action(detail=True, methods=["post", "delete"],
            permission_classes=[permissions.IsAuthenticated])
    def favorite(self, request, pk=None):
        sneaker = self.get_object()
        if request.method == "POST":
            if sneaker.favorites.filter(pk=request.user.pk).exists():
                return Response({"detail": "It was already in your favorites."},
                                status=status.HTTP_200_OK)
            sneaker.favorites.add(request.user)
            return Response({"detail": f"{sneaker} added to favorites."},
                            status=status.HTTP_201_CREATED)
        sneaker.favorites.remove(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated])
    def favorites(self, request):
        qs = self.filter_queryset(self.get_queryset().filter(favorites=request.user))
        page = self.paginate_queryset(qs)
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @action(detail=True, methods=["patch"], url_path="status",
            permission_classes=[permissions.IsAdminUser])
    def change_status(self, request, pk=None):
        sneaker = self.get_object()
        serializer = StatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sneaker.status = serializer.validated_data["status"]
        sneaker.save(update_fields=["status", "updated"])
        return Response({"id": sneaker.id, "status": sneaker.status,
                         "detail": f"Status changed to {sneaker.get_status_display()}."})

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAdminUser],
            parser_classes=[MultiPartParser, FormParser])
    def image(self, request, pk=None):
        sneaker = self.get_object()
        serializer = ImageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if sneaker.image:
            sneaker.image.delete(save=False)  # deletes the previous file
        sneaker.image = serializer.validated_data["image"]
        sneaker.save(update_fields=["image", "updated"])
        return Response({"image": request.build_absolute_uri(sneaker.image.url)},
                        status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="best-sellers",
            permission_classes=[permissions.AllowAny])
    def best_sellers(self, request):
        sold = (InventoryMovement.objects
                .filter(inventory__sneaker=OuterRef("pk"), type=InventoryMovement.Type.OUT)
                .values("inventory__sneaker").annotate(total=Sum("quantity")).values("total"))
        # Ordered after filter_queryset so the default ordering does not override it
        qs = (self.filter_queryset(self.get_queryset())
              .annotate(pairs_sold=Coalesce(Subquery(sold, output_field=IntegerField()), 0))
              .filter(pairs_sold__gt=0)
              .order_by("-pairs_sold", "name"))
        page = self.paginate_queryset(qs)
        serializer = BestSellerSerializer(page, many=True, context=self.get_serializer_context())
        return self.get_paginated_response(serializer.data)

    @action(detail=True, methods=["get"], permission_classes=[permissions.AllowAny])
    def availability(self, request, pk=None):
        sneaker = self.get_object()
        sizes = sneaker.inventory.filter(quantity__gt=0)
        return Response({
            "sneaker": str(sneaker),
            "available": sneaker.status == Sneaker.Status.ACTIVE and sizes.exists(),
            "sizes": InventorySizeSerializer(sizes, many=True).data,
        })


# ====================================================================== Inventory

class InventoryViewSet(viewsets.ModelViewSet):
    """Stock per size. Admins only. The quantity is not edited directly: it changes by
    registering movements."""
    queryset = Inventory.objects.select_related("sneaker", "sneaker__brand")
    serializer_class = InventorySerializer
    permission_classes = [permissions.IsAdminUser]
    filterset_class = InventoryFilter
    search_fields = ["sneaker__name", "sneaker__sku"]
    ordering_fields = ["quantity", "size", "sneaker__name"]

    @action(detail=False, methods=["get"], url_path="low-stock")
    def low_stock(self, request):
        qs = self.filter_queryset(self.get_queryset().filter(quantity__lte=F("min_stock")))
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    @action(detail=False, methods=["get"])
    def summary(self, request):
        data = Inventory.objects.aggregate(pairs=Sum("quantity"), records=Count("id"))
        return Response({
            "models": Sneaker.objects.count(),
            "registered_sizes": data["records"],
            "pairs_in_stock": data["pairs"] or 0,
            "low_stock_sizes": Inventory.objects.filter(quantity__lte=F("min_stock")).count(),
            "out_of_stock_sizes": Inventory.objects.filter(quantity=0).count(),
        })


class MovementViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                      mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Stock in, stock out and adjustments. They can be created and read, but never edited
    or deleted: this is the inventory history."""
    queryset = InventoryMovement.objects.select_related("inventory__sneaker__brand", "user")
    serializer_class = MovementSerializer
    permission_classes = [permissions.IsAdminUser]
    filterset_fields = ["type", "inventory", "inventory__sneaker", "user"]
    search_fields = ["reason", "inventory__sneaker__name", "inventory__sneaker__sku"]
    ordering_fields = ["date", "quantity"]


# ====================================================================== Users

class CustomAuthToken(ObtainAuthToken):
    """POST username + password -> token."""
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            "token": token.key,
            "user_id": user.pk,
            "username": user.username,
            "email": user.email,
            "is_staff": user.is_staff,
        })


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response({
            "message": f"User {user.username} registered successfully. "
                       "Log in at /api/api-token-auth/ to get your token.",
        }, status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH"])
@permission_classes([permissions.IsAuthenticated])
def me(request):
    if request.method == "GET":
        return Response(UserSerializer(request.user).data)
    serializer = UserSerializer(request.user, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def reset_token(request):
    Token.objects.filter(user=request.user).delete()
    token = Token.objects.create(user=request.user)
    return Response({"token": token.key})
