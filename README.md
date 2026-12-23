# Habib Mall

Habib Mall is a Django e-commerce website. Customers can browse and search products, manage a cart, check out, and track orders. Staff can manage store data through Django Admin.

## Live site

Visit the published website at [habibmall.pythonanywhere.com](https://habibmall.pythonanywhere.com/).

## Features

- Product catalog with database-backed categories and category image carousel
- Product search and category filtering
- Product detail pages with product images, descriptions, and prices
- Customer registration, login, profile updates, and password changes
- Shopping cart and checkout
- Cash and HesabPay payment options
- Order status history and customer order tracking
- About page with staff profiles
- Django Admin tools for products, categories, staff, customers, and orders

## Technology

- Python
- Django 4.2
- SQLite for local development
- Pillow for image uploads
- HTML, CSS, and JavaScript

## Run locally

Run the following commands from the project root, the directory containing `manage.py`.

### 1. Create and activate a virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

There is currently no dependency lock or requirements file. Install Django and Pillow into the virtual environment:

```bash
python -m pip install "Django>=4.2,<5.0" Pillow
```

### 3. Apply database migrations

```bash
python manage.py migrate
```

The project uses `db.sqlite3` by default. The store migrations also create the initial active categories used by the homepage carousel.

### 4. Create an administrator account

```bash
python manage.py createsuperuser
```

### 5. Start the development server

```bash
python manage.py runserver
```

Open <http://127.0.0.1:8000/> for the store or <http://127.0.0.1:8000/admin/> for Django Admin.

The settings use a development-only secret key fallback so the local setup works without extra configuration. For a deployment, set `DJANGO_SECRET_KEY` to a newly generated secret and never commit it. You can generate one with:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

## HesabPay configuration

Cash checkout works without gateway credentials. To use HesabPay, provide the API key and account number in the environment before starting Django. The configured default API URL is the HesabPay sandbox.

Windows PowerShell:

```powershell
$env:HESABPAY_API_KEY = "your-api-key"
$env:HESABPAY_ACCOUNT_NUMBER = "your-account-number"
$env:HESABPAY_API_URL = "https://api-sandbox.hesab.com"
python manage.py runserver
```

macOS or Linux:

```bash
export HESABPAY_API_KEY="your-api-key"
export HESABPAY_ACCOUNT_NUMBER="your-account-number"
export HESABPAY_API_URL="https://api-sandbox.hesab.com"
python manage.py runserver
```

Keep payment credentials out of source control. Use the production API URL and credentials supplied for your HesabPay account when configuring a deployment.

## Common pages

| Page | URL |
| --- | --- |
| Store homepage | `/` |
| Product details | `/product/` followed by a product ID, for example `/product/12/` |
| Shopping cart | `/cart/` |
| Checkout | `/checkout/` |
| Registration | `/register/` |
| Login | `/login/` |
| Customer profile and orders | `/profile/` |
| Track an order | `/orders/` followed by an order ID, for example `/orders/12/track/` |
| About Habib Mall | `/about/` |
| Django Admin | `/admin/` |

Search products with `/?search=shoes` and filter by category with `/?q=Shoes`.

## Images and static files

Site CSS and JavaScript, including the default category images, are stored under `static/`. The project currently stores uploaded product, category, and staff images under `static/images/` and serves them at `/images/` during development. Configure a proper media storage location and web server/CDN for uploaded files when deploying.

Use Django Admin to create products, assign them to active categories, and manage category and staff images. Categories and their product relationships are stored in the database.

## Tests

Run the store app's Django tests with:

```bash
python manage.py test store
```

## Deployment note

The checked-in Django settings are for local development (`DEBUG=True`, SQLite, and a development secret key). Before deployment, set a secure environment-managed `DJANGO_SECRET_KEY`, set `DEBUG=False` and configure `ALLOWED_HOSTS`, and configure production database, HTTPS, static files, and uploaded media handling.
