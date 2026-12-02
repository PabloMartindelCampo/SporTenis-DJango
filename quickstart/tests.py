import io
import os
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from .models import Brand, Category, Inventory, InventoryMovement, Sneaker
from .services import register_movement

MEDIA_TMP = tempfile.mkdtemp()


def png(name="photo.png", size=(10, 10)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA_TMP,
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BaseTest(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TMP, ignore_errors=True)

    def setUp(self):
        # Throttling stores its counters in the cache; it is cleared to isolate each test
        cache.clear()
        self.admin = User.objects.create_user("admin", "a@a.com", "Admin12345", is_staff=True)
        self.customer = User.objects.create_user("customer", "c@c.com", "Customer12345")
        self.nike = Brand.objects.create(name="Nike")
        self.running = Category.objects.create(name="Running")
        self.casual = Category.objects.create(name="Casual")
        self.sneaker = Sneaker.objects.create(brand=self.nike, sku="NK-001", name="Pegasus",
                                              color="Black", price=Decimal("2500"))
        self.sneaker.categories.add(self.running)
        self.inv26 = Inventory.objects.create(sneaker=self.sneaker, size=Decimal("26"), quantity=5)
        self.inv27 = Inventory.objects.create(sneaker=self.sneaker, size=Decimal("27"), quantity=0)

    def login_as(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class AuthenticationTests(BaseTest):
    def test_register_login_me_logout(self):
        r = self.client.post("/api/register/", {"username": "newuser", "email": "n@n.com",
                                                "password": "Secure12345"})
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        self.assertIn("message", r.data)

        r = self.client.post("/api/api-token-auth/", {"username": "newuser",
                                                      "password": "Secure12345"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["email"], "n@n.com")
        self.assertFalse(r.data["is_staff"])
        token = r.data["token"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(self.client.get("/api/me/").data["username"], "newuser")
        self.assertEqual(self.client.post("/api/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/me/").status_code, 401)

    def test_register_rejects_weak_password_and_repeated_email(self):
        r = self.client.post("/api/register/", {"username": "x", "email": "C@C.com",
                                                "password": "123"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("email", r.data)
        self.assertIn("password", r.data)

    def test_register_repeated_username_case_insensitive(self):
        r = self.client.post("/api/register/", {"username": "CUSTOMER", "email": "other@c.com",
                                                "password": "Secure12345"})
        self.assertIn("username", r.data)

    def test_me_patch_rejects_another_users_email(self):
        self.login_as(self.customer)
        r = self.client.patch("/api/me/", {"email": "A@A.com"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("email", r.data)
        r = self.client.patch("/api/me/", {"email": "new@c.com"}, format="json")
        self.assertEqual(r.data["email"], "new@c.com")

    def test_reset_token(self):
        self.login_as(self.customer)
        old = self.customer.auth_token.key
        r = self.client.post("/api/reset-token/")
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(r.data["token"], old)
        self.assertEqual(self.client.get("/api/me/").status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {r.data['token']}")
        self.assertEqual(self.client.get("/api/me/").status_code, 200)

    def test_public_catalog_but_private_inventory(self):
        self.assertEqual(self.client.get("/api/sneakers/").status_code, 200)
        self.assertEqual(self.client.get("/api/brands/").status_code, 200)
        self.assertEqual(self.client.get("/api/inventory/").status_code, 401)
        self.assertEqual(self.client.get("/api/movements/").status_code, 401)
        self.login_as(self.customer)
        self.assertEqual(self.client.get("/api/inventory/").status_code, 403)
        self.assertEqual(self.client.get("/api/movements/").status_code, 403)

    def test_customer_cannot_create_sneakers(self):
        self.login_as(self.customer)
        r = self.client.post("/api/sneakers/", {"sku": "X-1234", "name": "Test", "color": "Red",
                                                "price": "100", "brand_id": self.nike.id},
                             format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.post("/api/brands/", {"name": "Fila"}).status_code, 403)


class ThrottlingTests(BaseTest):
    def test_login_is_limited(self):
        for _ in range(10):
            r = self.client.post("/api/api-token-auth/", {"username": "admin", "password": "bad"})
            self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/api-token-auth/", {"username": "admin",
                                                      "password": "Admin12345"})
        self.assertEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_register_is_limited(self):
        for i in range(5):
            r = self.client.post("/api/register/", {"username": f"u{i}", "email": f"u{i}@x.com",
                                                    "password": "Secure12345"})
            self.assertEqual(r.status_code, 201)
        r = self.client.post("/api/register/", {"username": "u9", "email": "u9@x.com",
                                                "password": "Secure12345"})
        self.assertEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class NestedSerializerTests(BaseTest):
    def test_sneaker_includes_brand_categories_and_inventory(self):
        r = self.client.get(f"/api/sneakers/{self.sneaker.id}/")
        self.assertEqual(r.data["brand"]["name"], "Nike")
        self.assertEqual(r.data["categories"][0]["name"], "Running")
        self.assertEqual(len(r.data["inventory"]), 2)
        self.assertEqual(r.data["total_stock"], 5)
        self.assertEqual(r.data["gender_display"], "Unisex")
        self.assertTrue(r.data["available"])
        self.assertFalse(r.data["is_favorite"])

    def test_brand_detail_includes_its_sneakers(self):
        r = self.client.get(f"/api/brands/{self.nike.id}/")
        self.assertEqual(r.data["sneakers"][0]["sku"], "NK-001")
        self.assertEqual(r.data["total_models"], 1)

    def test_create_sneaker_with_nested_inventory(self):
        self.login_as(self.admin)
        r = self.client.post("/api/sneakers/", {
            "sku": "nk-002", "name": "Air Max", "color": "White", "price": "3000",
            "brand_id": self.nike.id, "category_ids": [self.running.id, self.casual.id],
            "inventory": [{"size": "25", "quantity": 4}, {"size": "25.5", "quantity": 2}],
        }, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["sku"], "NK-002")
        self.assertEqual(r.data["total_stock"], 6)
        self.assertEqual(len(r.data["categories"]), 2)
        movements = InventoryMovement.objects.filter(inventory__sneaker__sku="NK-002")
        self.assertEqual(movements.filter(type="IN", reason="Initial stock").count(), 2)


class ValidationTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.login_as(self.admin)
        self.base = {"sku": "AD-100", "name": "Samba", "color": "Black", "price": "2000",
                     "brand_id": self.nike.id}

    def post(self, **changes):
        return self.client.post("/api/sneakers/", {**self.base, **changes}, format="json")

    def test_sale_price_higher_than_price(self):
        r = self.post(sale_price="2500")
        self.assertIn("sale_price", r.data)

    def test_sale_price_on_patch_uses_saved_price(self):
        url = f"/api/sneakers/{self.sneaker.id}/"
        self.assertIn("sale_price",
                      self.client.patch(url, {"sale_price": "3000"}, format="json").data)
        r = self.client.patch(url, {"sale_price": "2000"}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_invalid_sku(self):
        self.assertIn("sku", self.post(sku="a b").data)
        self.assertIn("sku", self.post(sku="AB").data)

    def test_short_name(self):
        self.assertIn("name", self.post(name="ab").data)

    def test_excessive_price(self):
        self.assertIn("price", self.post(price="99999").data)

    def test_repeated_sizes_and_half_sizes(self):
        r = self.post(inventory=[{"size": "26", "quantity": 1}, {"size": "26", "quantity": 2}])
        self.assertIn("inventory", r.data)
        r = self.post(inventory=[{"size": "26.3", "quantity": 1}])
        self.assertIn("inventory", r.data)
        r = self.post(inventory=[{"size": "26.5", "quantity": 1}])
        self.assertEqual(r.status_code, 201, r.data)

    def test_inventory_cannot_be_edited_from_sneaker(self):
        r = self.client.patch(f"/api/sneakers/{self.sneaker.id}/",
                              {"inventory": [{"size": "28", "quantity": 1}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("/api/movements/", str(r.data["inventory"]))

    def test_brand_and_category_unique_case_insensitive(self):
        self.assertIn("name", self.client.post("/api/brands/", {"name": "NIKE"}).data)
        self.assertIn("name", self.client.post("/api/categories/", {"name": "running"}).data)

    def test_brand_with_sneakers_cannot_be_deleted(self):
        r = self.client.delete(f"/api/brands/{self.nike.id}/")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Brand.objects.filter(pk=self.nike.id).exists())

    def test_inventory_repeated_size(self):
        r = self.client.post("/api/inventory/", {"sneaker": self.sneaker.id, "size": "26"},
                             format="json")
        self.assertIn("size", r.data)

    def test_stock_in_with_zero_quantity(self):
        r = self.client.post("/api/movements/", {"inventory": self.inv26.id, "type": "IN",
                                                 "quantity": 0}, format="json")
        self.assertIn("quantity", r.data)

    def test_stock_out_greater_than_stock(self):
        r = self.client.post("/api/movements/", {"inventory": self.inv26.id, "type": "OUT",
                                                 "quantity": 10}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Insufficient stock", str(r.data["quantity"]))
        self.inv26.refresh_from_db()
        self.assertEqual(self.inv26.quantity, 5)

    def test_adjustment_without_reason(self):
        r = self.client.post("/api/movements/", {"inventory": self.inv26.id,
                                                 "type": "ADJUSTMENT", "quantity": 3},
                             format="json")
        self.assertIn("reason", r.data)


class InventoryTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.login_as(self.admin)

    def test_stock_in_out_adjustment(self):
        url = "/api/movements/"
        r = self.client.post(url, {"inventory": self.inv26.id, "type": "IN", "quantity": 3},
                             format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["resulting_stock"], 8)
        r = self.client.post(url, {"inventory": self.inv26.id, "type": "OUT", "quantity": 2,
                                   "reason": "Sale"}, format="json")
        self.assertEqual(r.data["previous_stock"], 8)
        self.assertEqual(r.data["resulting_stock"], 6)
        r = self.client.post(url, {"inventory": self.inv26.id, "type": "ADJUSTMENT",
                                   "quantity": 4, "reason": "Physical count"}, format="json")
        self.assertEqual(r.data["resulting_stock"], 4)
        self.assertEqual(r.data["user"], "admin")
        self.inv26.refresh_from_db()
        self.assertEqual(self.inv26.quantity, 4)

    def test_movements_cannot_be_edited_or_deleted(self):
        self.client.post("/api/movements/", {"inventory": self.inv26.id, "type": "IN",
                                             "quantity": 1}, format="json")
        movement = InventoryMovement.objects.first()
        url = f"/api/movements/{movement.id}/"
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(self.client.patch(url, {"quantity": 9}).status_code, 405)

    def test_quantity_is_not_edited_directly(self):
        r = self.client.patch(f"/api/inventory/{self.inv26.id}/", {"quantity": 99},
                              format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["quantity"], 5)

    def test_create_size_with_initial_quantity(self):
        r = self.client.post("/api/inventory/", {"sneaker": self.sneaker.id, "size": "28",
                                                 "initial_quantity": 7}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["quantity"], 7)
        movement = InventoryMovement.objects.get(inventory_id=r.data["id"])
        self.assertEqual((movement.type, movement.previous_stock, movement.resulting_stock),
                         ("IN", 0, 7))

    def test_inventory_and_movement_filters(self):
        def ids(url):
            return [i["id"] for i in self.client.get(url).data["results"]]

        self.assertEqual(ids("/api/inventory/?out_of_stock=true"), [self.inv27.id])
        self.assertEqual(ids("/api/inventory/?size=26"), [self.inv26.id])
        self.assertEqual(len(ids(f"/api/inventory/?brand={self.nike.id}")), 2)
        self.assertEqual(len(ids(f"/api/inventory/?sneaker={self.sneaker.id}")), 2)
        self.client.post("/api/movements/", {"inventory": self.inv26.id, "type": "OUT",
                                             "quantity": 1}, format="json")
        self.assertEqual(len(ids("/api/movements/?type=OUT")), 1)
        self.assertEqual(len(ids("/api/movements/?type=IN")), 0)
        self.assertEqual(len(ids(f"/api/movements/?inventory__sneaker={self.sneaker.id}")), 1)

    def test_low_stock_and_summary(self):
        r = self.client.get("/api/inventory/low-stock/")
        self.assertEqual([i["id"] for i in r.data["results"]], [self.inv27.id])
        r = self.client.get("/api/inventory/summary/")
        self.assertEqual(r.data["models"], 1)
        self.assertEqual(r.data["registered_sizes"], 2)
        self.assertEqual(r.data["pairs_in_stock"], 5)
        self.assertEqual(r.data["low_stock_sizes"], 1)
        self.assertEqual(r.data["out_of_stock_sizes"], 1)

    def test_sneaker_with_sales_cannot_be_deleted(self):
        self.client.post("/api/movements/", {"inventory": self.inv26.id, "type": "OUT",
                                             "quantity": 1}, format="json")
        r = self.client.delete(f"/api/sneakers/{self.sneaker.id}/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("discontinue", r.data["detail"])


class SearchFilterTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.adidas = Brand.objects.create(name="Adidas")
        self.samba = Sneaker.objects.create(brand=self.adidas, sku="AD-001", name="Samba",
                                            color="White", price=Decimal("1800"),
                                            sale_price=Decimal("1500"), gender="W",
                                            status=Sneaker.Status.DISCONTINUED)
        self.samba.categories.add(self.casual)

    def skus(self, query):
        return sorted(s["sku"] for s in self.client.get(f"/api/sneakers/{query}").data["results"])

    def test_search(self):
        self.assertEqual(self.skus("?search=samba"), ["AD-001"])
        self.assertEqual(self.skus("?search=nike"), ["NK-001"])
        self.assertEqual(self.skus("?search=ad-0"), ["AD-001"])

    def test_filters(self):
        self.assertEqual(self.skus(f"?brand={self.adidas.id}"), ["AD-001"])
        self.assertEqual(self.skus(f"?category={self.casual.id}"), ["AD-001"])
        self.assertEqual(self.skus("?gender=W"), ["AD-001"])
        self.assertEqual(self.skus("?status=ACTIVE"), ["NK-001"])
        self.assertEqual(self.skus("?color=Black"), ["NK-001"])
        self.assertEqual(self.skus("?min_price=2000"), ["NK-001"])
        self.assertEqual(self.skus("?max_price=2000"), ["AD-001"])
        self.assertEqual(self.skus("?size=26"), ["NK-001"])
        self.assertEqual(self.skus("?size=27"), [])
        self.assertEqual(self.skus("?available=true"), ["NK-001"])
        self.assertEqual(self.skus("?available=false"), ["AD-001"])
        self.assertEqual(self.skus("?on_sale=true"), ["AD-001"])
        self.assertEqual(self.skus("?on_sale=false"), ["NK-001"])

    def test_stock_not_duplicated_when_filtering_by_category(self):
        self.sneaker.categories.add(self.casual)
        r = self.client.get(f"/api/sneakers/?category={self.running.id}&category={self.casual.id}"
                            "&ordering=-stock")
        self.assertEqual(r.data["count"], 2)
        self.assertEqual(r.data["results"][0]["total_stock"], 5)

    def test_ordering(self):
        r = self.client.get("/api/sneakers/?ordering=price")
        self.assertEqual([s["sku"] for s in r.data["results"]], ["AD-001", "NK-001"])
        r = self.client.get("/api/sneakers/?ordering=-name")
        self.assertEqual([s["sku"] for s in r.data["results"]], ["AD-001", "NK-001"])
        r = self.client.get("/api/sneakers/?ordering=-stock")
        self.assertEqual(r.data["results"][0]["sku"], "NK-001")


class CustomActionTests(BaseTest):
    def test_favorites(self):
        url = f"/api/sneakers/{self.sneaker.id}/favorite/"
        self.assertEqual(self.client.post(url).status_code, 401)
        self.login_as(self.customer)
        self.assertEqual(self.client.post(url).status_code, 201)
        self.assertEqual(self.client.post(url).status_code, 200)
        r = self.client.get("/api/sneakers/favorites/")
        self.assertEqual(r.data["count"], 1)
        self.assertTrue(r.data["results"][0]["is_favorite"])
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get("/api/sneakers/favorites/").data["count"], 0)

    def test_change_status(self):
        url = f"/api/sneakers/{self.sneaker.id}/status/"
        self.login_as(self.customer)
        self.assertEqual(self.client.patch(url, {"status": "DISCONTINUED"}).status_code, 403)
        self.login_as(self.admin)
        self.assertEqual(self.client.patch(url, {"status": "OTHER"}).status_code, 400)
        r = self.client.patch(url, {"status": "DISCONTINUED"})
        self.assertEqual(r.data["status"], "DISCONTINUED")
        self.assertFalse(self.client.get(f"/api/sneakers/{self.sneaker.id}/").data["available"])

    def test_status_is_not_changed_with_regular_patch(self):
        self.login_as(self.admin)
        self.client.patch(f"/api/sneakers/{self.sneaker.id}/", {"status": "DISCONTINUED"},
                          format="json")
        self.sneaker.refresh_from_db()
        self.assertEqual(self.sneaker.status, Sneaker.Status.ACTIVE)

    def test_is_favorite_does_not_query_once_per_sneaker(self):
        def list_queries():
            with CaptureQueriesContext(connection) as ctx:
                r = self.client.get("/api/sneakers/")
            return len(ctx.captured_queries), r

        self.login_as(self.customer)
        self.sneaker.favorites.add(self.customer)
        few, _ = list_queries()
        for i in range(5):
            Sneaker.objects.create(brand=self.nike, sku=f"NK-10{i}", name=f"Model {i}",
                                   color="Red", price=Decimal("1000"))
        many, r = list_queries()
        self.assertEqual(few, many)
        favorites = {s["sku"]: s["is_favorite"] for s in r.data["results"]}
        self.assertTrue(favorites["NK-001"])
        self.assertFalse(favorites["NK-100"])

        self.client.credentials()
        r = self.client.get("/api/sneakers/")
        self.assertFalse(any(s["is_favorite"] for s in r.data["results"]))

    def test_best_sellers(self):
        adidas = Brand.objects.create(name="Adidas")
        samba = Sneaker.objects.create(brand=adidas, sku="AD-001", name="Samba", color="White",
                                       price=Decimal("1800"))
        inv = Inventory.objects.create(sneaker=samba, size=Decimal("26"), quantity=10)
        Sneaker.objects.create(brand=adidas, sku="AD-002", name="Gazelle", color="Blue",
                               price=Decimal("1900"))
        out = InventoryMovement.Type.OUT
        register_movement(self.inv26, out, 2, reason="Sale")
        register_movement(inv, out, 3, reason="Sale")
        register_movement(inv, out, 1, reason="Sale")
        register_movement(inv, InventoryMovement.Type.IN, 20, reason="Purchase")

        r = self.client.get("/api/sneakers/best-sellers/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(s["sku"], s["pairs_sold"]) for s in r.data["results"]],
                         [("AD-001", 4), ("NK-001", 2)])

        r = self.client.get(f"/api/sneakers/best-sellers/?brand={self.nike.id}&ordering=price")
        self.assertEqual([s["sku"] for s in r.data["results"]], ["NK-001"])

    def test_availability(self):
        r = self.client.get(f"/api/sneakers/{self.sneaker.id}/availability/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([s["size"] for s in r.data["sizes"]], ["26.0"])


class ImageTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.login_as(self.admin)

    def test_upload_image(self):
        url = f"/api/sneakers/{self.sneaker.id}/image/"
        r = self.client.post(url, {"image": png()}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["image"].startswith("http://testserver/media/sneakers/"))
        self.sneaker.refresh_from_db()
        previous = self.sneaker.image.path
        self.client.post(url, {"image": png("other.png")}, format="multipart")
        self.assertFalse(os.path.exists(previous))

    def test_customer_cannot_upload_image(self):
        self.login_as(self.customer)
        r = self.client.post(f"/api/sneakers/{self.sneaker.id}/image/", {"image": png()},
                             format="multipart")
        self.assertEqual(r.status_code, 403)

    def test_create_brand_with_logo(self):
        r = self.client.post("/api/brands/", {"name": "Puma", "logo": png("logo.png")},
                             format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertIn("/media/brands/", r.data["logo"])

    def test_extension_not_allowed(self):
        r = self.client.post(f"/api/sneakers/{self.sneaker.id}/image/",
                             {"image": png("photo.gif")}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertIn("image", r.data)

    @override_settings(MAX_IMAGE_MB=0)
    def test_image_too_large(self):
        r = self.client.post(f"/api/sneakers/{self.sneaker.id}/image/", {"image": png()},
                             format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertIn("MB", str(r.data["image"]))


class AdminTests(BaseTest):
    def test_inventory_inline_records_movements(self):
        self.admin.is_superuser = True
        self.admin.save()
        self.client.force_login(self.admin)
        data = {
            "sku": "NK-001", "name": "Pegasus", "brand": self.nike.id,
            "categories": [self.running.id], "description": "", "color": "Black",
            "gender": "U", "status": "ACTIVE", "price": "2500", "sale_price": "",
            "inventory-TOTAL_FORMS": "3", "inventory-INITIAL_FORMS": "2",
            "inventory-MIN_NUM_FORMS": "0", "inventory-MAX_NUM_FORMS": "1000",
            "inventory-0-id": self.inv26.id, "inventory-0-sneaker": self.sneaker.id,
            "inventory-0-size": "26.0", "inventory-0-quantity": "8",
            "inventory-0-min_stock": "2",
            "inventory-1-id": self.inv27.id, "inventory-1-sneaker": self.sneaker.id,
            "inventory-1-size": "27.0", "inventory-1-quantity": "0",
            "inventory-1-min_stock": "2",
            "inventory-2-sneaker": self.sneaker.id, "inventory-2-size": "28",
            "inventory-2-quantity": "4", "inventory-2-min_stock": "2",
        }
        r = self.client.post(f"/admin/quickstart/sneaker/{self.sneaker.id}/change/", data)
        self.assertEqual(r.status_code, 302)
        adjustment = InventoryMovement.objects.get(inventory=self.inv26)
        self.assertEqual((adjustment.type, adjustment.previous_stock, adjustment.resulting_stock,
                          adjustment.reason), ("ADJUSTMENT", 5, 8, "Adjusted from the admin"))
        added = InventoryMovement.objects.get(inventory__size=Decimal("28"))
        self.assertEqual((added.type, added.quantity, added.reason),
                         ("IN", 4, "Added from the admin"))
        self.assertFalse(InventoryMovement.objects.filter(inventory=self.inv27).exists())

    def test_movements_read_only_in_admin(self):
        self.client.force_login(self.admin)
        self.admin.is_superuser = True
        self.admin.save()
        self.assertEqual(
            self.client.get("/admin/quickstart/inventorymovement/add/").status_code, 403)
