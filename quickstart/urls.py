from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r"brands", views.BrandViewSet, basename="brand")
router.register(r"categories", views.CategoryViewSet, basename="category")
router.register(r"sneakers", views.SneakerViewSet, basename="sneaker")
router.register(r"inventory", views.InventoryViewSet, basename="inventory")
router.register(r"movements", views.MovementViewSet, basename="movement")

urlpatterns = [
    path("", include(router.urls)),
    path("api-token-auth/", views.CustomAuthToken.as_view(), name="api_token_auth"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("me/", views.me, name="me"),
    path("logout/", views.logout, name="logout"),
    path("reset-token/", views.reset_token, name="reset_token"),
]
