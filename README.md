# SporTenis: REST API with inventory

Final Project for Advanced Topics in Web Development. A REST API built with Django REST Framework that exposes a sneaker catalog (brands, categories and models) and manages stock per size, with a history of stock in, stock out and adjustments.

## Installation

Requires Python 3.13 or newer (tested with 3.14). From the project root folder (where `manage.py` is):

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py load_data        # sample data: 6 brands, 14 sneakers, sizes, sales and images
python manage.py runserver
```

`load_data` creates two test users:

| User | Password | Role |
|---|---|---|
| `admin` | `Admin12345` | staff (full access and the `/admin/` site) |
| `customer` | `Customer12345` | regular user (reads the catalog and manages their favorites) |

- Browsable API: http://127.0.0.1:8000/api/
- Admin site: http://127.0.0.1:8000/admin/
- Automated tests: `python manage.py test quickstart` (49 tests)

### Environment variables (optional)

Nothing needs to be set in development. In production:

| Variable | Purpose | Default |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django secret key | an insecure key for development only |
| `DJANGO_DEBUG` | `true` / `false` | `true` |
| `DJANGO_ALLOWED_HOSTS` | Allowed domains, comma-separated | empty (with `DEBUG` on, `localhost` works) |

## Testing with Postman

Import `SporTenis.postman_collection.json`. Run the whole **1. Authentication** folder (or just **Admin login**, the last login): it stores the token in the `{{token}}` variable and every other request uses it automatically. The collection has 54 requests grouped by topic, including a folder of validations that must fail with 400.

To upload images the body goes in **form-data**. On the `image` key, change the type from *Text* to *File* and pick the photo.

## Data model

```
Brand 1 ──< N Sneaker N >──< N Category
                │ N >──< N User        (favorites)
                │
                1
                └──< N Inventory (one row per size)
                          1
                          └──< N InventoryMovement (IN / OUT / ADJUSTMENT) >── User
```

- **Sneaker.total_stock** = sum of the stock of all its sizes.
- **Inventory.quantity** is never edited directly: it only changes when a movement is registered, so every stock change is recorded with who made it and why.
- **InventoryMovement** stores the previous and resulting stock. It can be created and read, but not edited or deleted.

## Endpoints

All of them live under `/api/`. Authentication header: `Authorization: Token <token>`.

| Method | Path | Who | What it does |
|---|---|---|---|
| POST | `register/` | public | Create an account |
| POST | `api-token-auth/` | public | Login: returns `token`, `user_id`, `username`, `email`, `is_staff` |
| GET / PATCH | `me/` | authenticated | View or edit my profile (email and username cannot belong to another user) |
| POST | `logout/` | authenticated | Delete the token (204) |
| POST | `reset-token/` | authenticated | Delete the current token and get a new one |
| GET | `sneakers/`, `brands/`, `categories/` | public | Browse the catalog |
| POST / PUT / PATCH / DELETE | `sneakers/`, `brands/`, `categories/` | admin | Manage the catalog |
| POST / DELETE | `sneakers/<id>/favorite/` | authenticated | Add to / remove from my favorites |
| GET | `sneakers/favorites/` | authenticated | My favorites |
| PATCH | `sneakers/<id>/status/` | admin | `{"status": "DISCONTINUED"}` or `"ACTIVE"` |
| POST | `sneakers/<id>/image/` | admin | Upload or replace the image (form-data) |
| GET | `sneakers/<id>/availability/` | public | Sizes in stock |
| GET | `sneakers/best-sellers/` | public | Ranking by pairs sold (sum of stock-out movements); accepts the same filters as `sneakers/` |
| CRUD | `inventory/` | admin | Sizes registered per model |
| GET | `inventory/low-stock/` | admin | Sizes with quantity ≤ minimum stock |
| GET | `inventory/summary/` | admin | Inventory totals |
| GET / POST | `movements/` | admin | History and registration of stock in, stock out and adjustments |

### Search, filters and ordering on `sneakers/`

| Parameter | Example |
|---|---|
| `search` | `?search=air` (searches name, SKU, color, brand and description) |
| `brand`, `category` | `?brand=1&category=3` |
| `color` | `?color=Black` |
| `gender` | `?gender=W` (M = Men, W = Women, U = Unisex, K = Kids) |
| `status` | `?status=DISCONTINUED` |
| `min_price`, `max_price` | `?min_price=1500&max_price=3000` |
| `size` | `?size=26.5` (only models with stock in that size) |
| `available` | `?available=true` (active and in stock) |
| `on_sale` | `?on_sale=true` |
| `ordering` | `?ordering=price`, `-price`, `name`, `-created`, `-stock` |
| `page` | `?page=2` (10 results per page) |

On `inventory/`: `?sneaker=`, `?size=`, `?brand=`, `?out_of_stock=true`. On `movements/`: `?type=OUT`, `?inventory=`, `?inventory__sneaker=`, `?user=`.

## Where each project requirement is

| # | Requirement | File | What was implemented |
|---|---|---|---|
| 1 | Authentication (token) | `views.py` → `CustomAuthToken`, `RegisterView`, `me`, `logout`, `reset_token` | Registration with `validate_password` and unique email/username, login that returns the token with the user data, editable profile, logout that deletes the token and token renewal. |
| 2 | Models and relationships | `models.py` | `ForeignKey` (Brand→Sneaker, Sneaker→Inventory, Inventory→Movement), `ManyToMany` (Sneaker↔Category, Sneaker↔User for favorites), `UniqueConstraint` (one row per sneaker and size), `TextChoices`. |
| 3 | Admin site | `admin.py` | `list_display`, `list_filter`, `search_fields`, `list_editable`, `fieldsets`, image thumbnails, sizes inline inside the sneaker, bulk actions (discontinue/activate) and a read-only history. Editing a quantity from the admin is recorded as a movement. |
| 4 | Nested serializers | `serializers.py` → `SneakerSerializer`, `BrandDetailSerializer` | A sneaker includes its brand, categories and inventory nested, and it can be **created together with its sizes in a single request** (writable nested). A brand's detail includes all its sneakers. |
| 5 | Search and filters | `filters.py`, `views.py` | `SearchFilter`, `OrderingFilter` and custom `FilterSet`s with custom filters (size in stock, available, price range, on sale). |
| 6 | Views | `views.py` | `ModelViewSet`s registered with `DefaultRouter`, `GenericViewSet` with mixins (movements cannot be edited or deleted), `CreateAPIView` for registration and `@api_view` for `me`, `logout` and `reset-token`. |
| 7 | Validations | `serializers.py`, `services.py` | Per field (`validate_sku`, `validate_price`, `validate_size`, image), across fields (`validate`: sale price < price) and business rules (cannot sell more than in stock, adjustments need a reason, sneakers with sales and brands with sneakers cannot be deleted). |
| 8 | File uploads (images) | `models.py`, `views.py` → `image` action | `ImageField` on Sneaker and Brand, extension and size validation (max 2 MB) and deletion of the previous image when it is replaced. |
| 9 | Custom actions | `views.py` → `@action` | `favorite`, `favorites`, `status`, `image`, `availability`, `best-sellers`, `low-stock` and `summary`, with their own permissions and proper HTTP codes (201, 204, 400, 403). |
| 10 | Settings | `sportenis/settings.py` | `REST_FRAMEWORK` block (token, permissions, filters and default pagination), `MEDIA_URL`/`MEDIA_ROOT`, English language and Mexico City time zone, request limits (`DEFAULT_THROTTLE_RATES`) and `SECRET_KEY`/`DEBUG`/`ALLOWED_HOSTS` from environment variables. |

### Extra improvements

- **No repeated queries for `is_favorite`:** the sneaker list computes whether each one is a favorite of the user with an `Exists` annotation in the same query. The test `test_is_favorite_does_not_query_once_per_sneaker` checks it.
- **Best sellers:** `GET sneakers/best-sellers/` sums each model's `OUT` movements with `Subquery` + `Coalesce` and orders them from highest to lowest.
- **Request limits:** login allows 10 attempts per minute and registration 5 per minute per IP (`ScopedRateThrottle`). Going over returns 429, which stops brute-force password attacks.
- **Secrets outside the code:** `SECRET_KEY`, `DEBUG` and `ALLOWED_HOSTS` can be set with environment variables.

### Permissions

- `IsAdminOrReadOnly` (`permissions.py`): anyone can read the catalog and only staff can modify it. It defines both `has_permission` and `has_object_permission`, so a regular user cannot create records with POST either.
- Inventory and movements use `IsAdminUser`.
- Favorites use `IsAuthenticated`: each user only sees and changes their own.

## Structure

```
SporTenis-DJango/
├── .venv/                 virtual environment (not pushed to git)
├── media/                 uploaded images: sneakers/ and brands/ (created by load_data)
├── sportenis/             project: settings.py, urls.py, wsgi.py, asgi.py
├── quickstart/            API app
│   ├── models.py          Brand, Category, Sneaker, Inventory, InventoryMovement
│   ├── serializers.py     nested serializers and validations
│   ├── views.py           viewsets, custom actions, authentication
│   ├── filters.py         custom filters
│   ├── permissions.py     IsAdminOrReadOnly
│   ├── services.py        inventory movement logic
│   ├── admin.py           customized admin
│   ├── urls.py            router
│   ├── tests.py           49 tests
│   ├── migrations/
│   └── management/commands/load_data.py
├── db.sqlite3             database (created by migrate)
├── manage.py
├── SporTenis.postman_collection.json
├── requirements.txt
└── README.md
```
