from django.shortcuts import render,redirect, get_object_or_404
from django.http import JsonResponse,HttpResponseRedirect,HttpResponse,Http404
from django.contrib.auth.models import User
from django.contrib. auth import authenticate, login, logout
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.contrib.auth import update_session_auth_hash
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.db import transaction
from django.db.models import Avg, Count, F, Prefetch, Q
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import logging
import json
# 

from .models import *

from django.views import View

# Create your views here.
from .models import*
from .models import Customer
from django.shortcuts import render


def _homepage_section_products(section_key, now):
	products = Product.objects.filter(
		is_active=True,
	).filter(Q(category__isnull=True) | Q(category__is_active=True)).select_related('category')
	if section_key == HomepageSection.Key.NEW_ARRIVALS:
		return products.filter(
			Q(is_new_arrival=True) | Q(date_added__gte=now - timedelta(days=30)),
		).order_by(F('date_added').desc(nulls_last=True), '-pk')
	if section_key == HomepageSection.Key.BEST_SELLERS:
		return products.filter(is_best_seller=True).order_by('-updated_at', '-pk')
	if section_key == HomepageSection.Key.SPECIAL_OFFERS:
		return products.filter(
			discount_percentage__gt=0,
		).filter(
			Q(discount_start__isnull=True) | Q(discount_start__lte=now),
			Q(discount_end__isnull=True) | Q(discount_end__gt=now),
		).order_by('-discount_percentage', '-pk')
	if section_key == HomepageSection.Key.FEATURED:
		return products.filter(is_featured=True).order_by('-updated_at', '-pk')
	if section_key == HomepageSection.Key.TRENDING:
		return products.filter(is_trending=True).order_by('-updated_at', '-pk')
	if section_key == HomepageSection.Key.LIMITED_STOCK:
		return products.filter(
			stock_quantity__gt=0,
			stock_quantity__lte=F('low_stock_threshold'),
		).order_by('stock_quantity', '-pk')
	return products.none()


def _decorate_product(product, section_key, now):
	badges = []
	percentage = product.active_discount_percentage(now)
	if percentage > 0:
		percent_label = format(percentage.normalize(), 'f')
		badges.append({'label': f'{percent_label}% OFF', 'kind': 'discount'})
	if product.stock_status == 'out_of_stock':
		badges.append({'label': 'OUT OF STOCK', 'kind': 'out-of-stock'})
	elif product.stock_status == 'low_stock':
		badges.append({'label': f'ONLY {product.stock_quantity} LEFT', 'kind': 'low-stock'})

	promotion_badges = {
		HomepageSection.Key.NEW_ARRIVALS: (
			product.is_new_arrival or bool(product.date_added and product.date_added >= now - timedelta(days=30)),
			'NEW', 'new',
		),
		HomepageSection.Key.BEST_SELLERS: (product.is_best_seller, 'BEST SELLER', 'best-seller'),
		HomepageSection.Key.FEATURED: (product.is_featured, 'FEATURED', 'featured'),
		HomepageSection.Key.TRENDING: (product.is_trending, 'TRENDING', 'trending'),
	}
	section_badge = promotion_badges.get(section_key)
	if section_badge and section_badge[0] and len(badges) < 2:
		badges.append({'label': section_badge[1], 'kind': section_badge[2]})
	if section_key is None and len(badges) < 2:
		for key in (
			HomepageSection.Key.NEW_ARRIVALS,
			HomepageSection.Key.BEST_SELLERS,
			HomepageSection.Key.FEATURED,
			HomepageSection.Key.TRENDING,
		):
			candidate = promotion_badges[key]
			if candidate[0]:
				badges.append({'label': candidate[1], 'kind': candidate[2]})
				break
	product.promotion_badges = badges[:2]
	return product


def store(request):

	if request.user.is_authenticated:
		customer = Customer.objects.filter(user=request.user).first()
		if customer is None:
			items = []
			order = {'get_cart_total': 0, 'get_cart_items': 0}
			cartItems = 0
		else:
			order, created = Order.objects.get_or_create(customer=customer, complete=False)
			items = order.orderitem_set.all()
			cartItems = order.get_cart_items
	else:
		#Create empty cart for now for non-logged in user
		items = []
		order = {'get_cart_total':0, 'get_cart_items':0}
		cartItems = order['get_cart_items']
	q = (request.GET.get('q') or '').strip()
	search_query = (request.GET.get('search') or '').strip()
	categorys = Category.objects.filter(is_active=True).order_by('display_order', 'name')
	categories = categorys.annotate(
		active_product_count=Count('product', filter=Q(product__is_active=True)),
	).filter(Q(hide_when_empty=False) | Q(active_product_count__gt=0))
	now = timezone.now()
	promotion_slides = list(PromotionSlide.objects.filter(is_active=True).filter(
		Q(starts_at__isnull=True) | Q(starts_at__lte=now),
		Q(ends_at__isnull=True) | Q(ends_at__gt=now),
	))
	for slide in promotion_slides:
		highlight = slide.heading_highlight.strip()
		if highlight and highlight in slide.heading:
			slide.heading_before, slide.heading_after = slide.heading.split(highlight, 1)
		else:
			slide.heading_before = slide.heading
			slide.heading_highlight = ''
			slide.heading_after = ''
	category_query = 'Drinks' if q.casefold() == 'beverages' else q
	selected_category = categorys.filter(name__iexact=category_query).first() if q else None
	products = Product.objects.filter(is_active=True).filter(
		Q(category__isnull=True) | Q(category__is_active=True),
	)
	if selected_category:
		products = products.filter(category=selected_category)
	elif q:
		# Keep legacy partial category searches working while exact category links stay exact.
		products = products.filter(category__name__icontains=q)
	if search_query:
		products = products.filter(
			Q(name__icontains=search_query)
			| Q(description__icontains=search_query)
			| Q(category__name__icontains=search_query)
		)
	is_all_view = request.GET.get('view') == 'all'
	section_key = (request.GET.get('section') or '').strip()
	is_collection_view = bool(q or search_query or is_all_view)
	now = timezone.now()
	collection_products = None
	collection_page = None
	page_url_prefix = ''
	homepage_sections = []
	if is_collection_view:
		if is_all_view and not q and not search_query and section_key:
			section = HomepageSection.objects.filter(key=section_key).first()
			if section:
				products = _homepage_section_products(section.key, now)
				collection_title = section.title
				collection_subtitle = section.subtitle or 'Browse this HabibMall collection.'
			else:
				collection_title = 'All Products'
				collection_subtitle = 'Browse the full HabibMall collection.'
		else:
			collection_title = (
				'Search Results' if search_query else
				(selected_category.name if selected_category else f'Products for “{q}”') if q else
				'All Products'
			)
			collection_subtitle = (
				f'Results for “{search_query}”.' if search_query else
				'Explore products in this collection.' if q else
				'Browse the full HabibMall collection.'
			)
		ordered_products = products.select_related('category').order_by(
			F('date_added').desc(nulls_last=True), '-pk',
		)
		if is_all_view:
			collection_page = Paginator(ordered_products, 12).get_page(request.GET.get('page'))
			collection_products = collection_page.object_list
			if section_key:
				page_url_prefix = f'?section={section_key}&view=all&page='
			else:
				page_url_prefix = '?view=all&page='
		else:
			collection_products = list(ordered_products)
		for product in collection_products:
			_decorate_product(product, section_key if is_all_view else None, now)
		collection_label = 'SEARCH THE STORE' if search_query else 'BROWSE A CATEGORY' if q else 'OUR COLLECTION'
	else:
		section_labels = {
			HomepageSection.Key.NEW_ARRIVALS: 'DISCOVER SOMETHING NEW',
			HomepageSection.Key.BEST_SELLERS: 'CUSTOMER FAVORITES',
			HomepageSection.Key.SPECIAL_OFFERS: 'CURRENT DEALS',
			HomepageSection.Key.FEATURED: 'HANDPICKED FOR YOU',
			HomepageSection.Key.TRENDING: 'TRENDING NOW',
			HomepageSection.Key.LIMITED_STOCK: 'LIMITED AVAILABILITY',
		}
		for section in HomepageSection.objects.filter(is_enabled=True):
			section_products = list(_homepage_section_products(section.key, now)[:section.max_products])
			if not section_products:
				continue
			for product in section_products:
				_decorate_product(product, section.key, now)
			homepage_sections.append({
				'id': f'homepage-{section.key}',
				'label': section_labels.get(section.key, section.title.upper()),
				'title': section.title,
				'subtitle': section.subtitle,
				'products': section_products,
				'view_all_url': f"{reverse('store')}?section={section.key}&view=all",
			})

		all_products_page = Paginator(
			Product.objects.filter(is_active=True)
			.filter(Q(category__isnull=True) | Q(category__is_active=True))
			.select_related('category')
			.order_by(F('date_added').desc(nulls_last=True), '-pk'),
			8,
		).get_page(request.GET.get('page'))
		for product in all_products_page:
			_decorate_product(product, None, now)
		homepage_sections.append({
			'id': 'homepage-all-products',
			'label': 'THE HABIBMALL COLLECTION',
			'title': 'All Products',
			'subtitle': 'Browse every active product in our store.',
			'products': all_products_page,
			'view_all_url': f"{reverse('store')}?view=all",
			'page_obj': all_products_page,
			'page_url_prefix': '?page=',
		})
	context = {
		'collection_products': collection_products,
		'is_collection_view': is_collection_view,
		'collection_title': collection_title if is_collection_view else '',
		'collection_subtitle': collection_subtitle if is_collection_view else '',
		'collection_label': collection_label if is_collection_view else '',
		'collection_view_all_url': f"{reverse('store')}?view=all",
		'homepage_sections': homepage_sections,
		'cartItems': cartItems,
		'categorys': categorys,
		'categories': categories,
		'promotion_slides': promotion_slides,
		'section_key': section_key,
		'collection_page': collection_page,
		'page_url_prefix': page_url_prefix,
		'search_query': search_query,
	}
	return render(request, 'store/store.html', context)


def product_detail(request, product_id):
	product = get_object_or_404(
		Product.objects.select_related('category').filter(is_active=True).filter(
			Q(category__isnull=True) | Q(category__is_active=True),
		),
		pk=product_id,
	)
	_decorate_product(product, None, timezone.now())
	categories = Category.objects.filter(is_active=True).order_by('display_order', 'name')
	cart_items = 0
	if request.user.is_authenticated:
		customer = Customer.objects.filter(user=request.user).first()
		if customer:
			order = Order.objects.filter(customer=customer, complete=False).first()
			if order:
				cart_items = order.get_cart_items

	context = {
		'product': product,
		'categorys': categories,
		'cartItems': cart_items,
		'search_query': '',
		'product_reviews': ProductReview.objects.filter(product=product, status=ProductReview.Status.APPROVED).select_related('customer'),
		'review_form': ProductReviewForm(),
		'average_rating': ProductReview.objects.filter(product=product, status=ProductReview.Status.APPROVED).aggregate(value=Avg('rating'))['value'],
		'can_review': bool(request.user.is_authenticated and Customer.objects.filter(
			user=request.user,
			order__complete=True,
			order__status=Order.Status.DELIVERED,
			order__orderitem__product=product,
		).exists()),
	}
	return render(request, 'store/product_detail.html', context)


@login_required(login_url='login')
@require_POST
def submit_product_review(request, product_id):
	product = get_object_or_404(Product, pk=product_id, is_active=True)
	customer = Customer.objects.filter(user=request.user).first()
	if customer is None:
		messages.error(request, 'Complete your customer profile before submitting a review.')
		return redirect('product_detail', product_id=product.pk)
	verified_purchase = OrderItem.objects.filter(
		product=product, order__customer=customer, order__complete=True,
		order__status=Order.Status.DELIVERED,
	).exists()
	if not verified_purchase:
		messages.error(request, 'Only customers with a delivered order for this product can review it.')
		return redirect('product_detail', product_id=product.pk)
	form = ProductReviewForm(request.POST)
	if not form.is_valid():
		for error in form.errors.values():
			for message in error:
				messages.error(request, message)
		return redirect('product_detail', product_id=product.pk)
	review = form.save(commit=False)
	review.product = product
	review.customer = customer
	review.save()
	messages.success(request, 'Thank you. Your review is awaiting administrator approval.')
	return redirect('product_detail', product_id=product.pk)

def cart(request):

	if request.user.is_authenticated:
		customer = request.user.customer
		order, created = Order.objects.get_or_create(customer=customer, complete=False)
		items = list(order.orderitem_set.select_related('product', 'product__category').all())
		now = timezone.now()
		for item in items:
			if item.product:
				_decorate_product(item.product, None, now)
	else:
		#Create empty cart for now for non-logged in user
		items = []
		order = {'get_cart_total':0, 'get_cart_items':0}

	context = {'items':items, 'order':order}
	return render(request, 'store/cart.html', context)

logger = logging.getLogger(__name__)


class CheckoutError(Exception):
	pass


class HesabPayAPIError(Exception):
	pass


def _as_money(value):
	return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _hesabpay_api_request(method, path, payload=None):
	api_key = settings.HESABPAY_API_KEY
	base_url = settings.HESABPAY_API_URL
	parsed_base_url = urlsplit(base_url)
	if not api_key:
		raise HesabPayAPIError('HesabPay API credentials are not configured.')
	if parsed_base_url.scheme != 'https' or parsed_base_url.hostname not in {
		'api.hesab.com',
		'api-sandbox.hesab.com',
	}:
		raise HesabPayAPIError('HesabPay API URL is not an approved HTTPS endpoint.')

	body = json.dumps(payload).encode('utf-8') if payload is not None else None
	api_request = Request(
		base_url + path,
		data=body,
		headers={
			'Authorization': f'API-KEY {api_key}',
			'Accept': 'application/json',
			'Content-Type': 'application/json',
		},
		method=method,
	)
	try:
		with urlopen(api_request, timeout=15) as response:
			response_body = response.read(65536)
	except HTTPError as exc:
		raise HesabPayAPIError(f'HesabPay API returned HTTP {exc.code}.') from exc
	except (URLError, TimeoutError) as exc:
		raise HesabPayAPIError('Could not connect to HesabPay.') from exc

	try:
		response_data = json.loads(response_body)
	except (json.JSONDecodeError, UnicodeDecodeError) as exc:
		raise HesabPayAPIError('HesabPay returned an invalid response.') from exc
	if not isinstance(response_data, dict):
		raise HesabPayAPIError('HesabPay returned an invalid response.')
	return response_data


def _validate_shipping_data(order, data, customer=None):
	if not order.shipping:
		return None

	shipping = data.get('shipping')
	if not isinstance(shipping, dict):
		raise CheckoutError('Enter your delivery address before placing the order.')
	if shipping.get('address_id') not in (None, ''):
		try:
			address_id = int(shipping['address_id'])
		except (TypeError, ValueError):
			raise CheckoutError('Choose a valid saved delivery address.')
		address = CustomerAddress.objects.filter(pk=address_id, customer=customer).first()
		if address is None:
			raise CheckoutError('That saved address is unavailable. Choose one of your addresses.')
		street = ', '.join(part for part in (address.street, address.district, address.details) if part)
		return {
			'recipient_name': address.recipient_name,
			'phone': address.phone,
			'address': street[:200],
			'city': address.city,
			'state': address.province,
			'zipcode': '',
			'district': address.district,
		}

	result = {}
	for field in ('address', 'city', 'state', 'zipcode'):
		value = shipping.get(field)
		if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
			raise CheckoutError('Complete each delivery address field (maximum 200 characters).')
		result[field] = value.strip()
	result['recipient_name'] = str(shipping.get('recipient_name', '')).strip()[:120]
	result['phone'] = str(shipping.get('phone', '')).strip()[:30]
	result['district'] = str(shipping.get('district', '')).strip()[:100]
	return result


def _delivery_charge_for(items, store_settings):
	if not store_settings or not store_settings.delivery_charge:
		return Decimal('0.00')
	physical_items = [
		item for item in items
		if item.product is not None and item.product.digital is False
	]
	if not physical_items:
		return Decimal('0.00')
	subtotal = sum(
		(_as_money(item.product.selling_price * (item.quantity or 0)) for item in items if item.product),
		Decimal('0.00'),
	)
	threshold = store_settings.free_delivery_threshold
	if threshold is not None and subtotal >= threshold:
		return Decimal('0.00')
	return _as_money(store_settings.delivery_charge)


def _snapshot_items(items):
	for item in items:
		if item.product is None:
			raise CheckoutError('A product in your cart is no longer available. Remove it and try again.')
		item.product_name = item.product.name
		item.unit_price = item.product.selling_price
		item.save(update_fields=['product_name', 'unit_price'])


def _validate_cart_inventory(items):
	for item in items:
		product = item.product
		if product is None or not product.is_active:
			raise CheckoutError('A product in your cart is no longer available. Remove it and try again.')
		quantity = item.quantity or 0
		if quantity <= 0:
			raise CheckoutError(f'Enter a valid quantity for {product.name}.')
		if quantity > product.stock_quantity:
			raise CheckoutError(
				f'Only {product.stock_quantity} of {product.name} are currently in stock. Update your cart to continue.'
			)


def _finalize_checkout_order(
	order,
	customer,
	payment_method,
	shipping_data,
	gateway_session_id='',
	expected_total=None,
	delivery_charge=Decimal('0.00'),
):
	with transaction.atomic():
		locked_order = (
			Order.objects.select_for_update()
			.filter(pk=order.pk, customer=customer, complete=False)
			.first()
		)
		if locked_order is None:
			raise CheckoutError('This cart has already been submitted. Refresh the page to see its status.')

		items = list(locked_order.orderitem_set.select_related('product'))
		if not items:
			raise CheckoutError('Your cart is empty.')
		_validate_cart_inventory(items)
		_snapshot_items(items)
		locked_order.delivery_charge = _as_money(delivery_charge)
		if expected_total is not None and _as_money(locked_order.get_cart_total) != expected_total:
			raise CheckoutError('Cart prices changed while payment was starting. Review your cart and try again.')

		locked_order.complete = True
		locked_order.payment_method = payment_method
		locked_order.payment_status = Order.PaymentStatus.PENDING
		locked_order.gateway_session_id = gateway_session_id
		locked_order.save(update_fields=[
			'complete',
			'payment_method',
			'payment_status',
			'gateway_session_id',
			'delivery_charge',
		])
		locked_order.transition_to(
			Order.Status.PENDING,
			note='Order placed at checkout.',
		)

		if shipping_data:
			ShippingAddress.objects.create(
				customer=customer,
				order=locked_order,
				**shipping_data,
			)

	return locked_order, items


def _checkout_summary(order, items):
	return {
		'order_id': order.pk,
		'status': order.get_status_display(),
		'payment_method': order.get_payment_method_display(),
		'payment_status': order.get_payment_status_display(),
		'total': str(_as_money(order.get_cart_total)),
		'subtotal': str(_as_money(order.get_cart_subtotal)),
		'delivery_charge': str(_as_money(order.delivery_charge)),
		'items': [
			{
				'name': item.product_name or 'Product unavailable',
				'quantity': item.quantity or 0,
				'unit_price': str(item.unit_price) if item.unit_price is not None else None,
				'total': str(_as_money(item.get_total)),
			}
			for item in items
		],
	}


def _hesabpay_session_payload(request, order, customer, items, delivery_charge=Decimal('0.00')):
	if any(item.product is None for item in items):
		raise CheckoutError('A product in your cart is no longer available. Remove it and try again.')
	gateway_items = [
		{
			'id': str(item.product_id or item.pk)[:50],
			'name': f'{item.product_name or item.product.name} × {item.quantity}',
			'price': float(_as_money(item.get_total)),
		}
		for item in items
	]
	if delivery_charge > 0:
		gateway_items.append({
			'id': f'habib-delivery-{order.pk}', 'name': 'Delivery charge',
			'price': float(_as_money(delivery_charge)),
		})
	if len(gateway_items) > 20:
		gateway_items = [{
			'id': f'habib-order-{order.pk}',
			'name': f'Order #{order.pk}',
			'price': float(_as_money(sum((item.get_total for item in items), Decimal('0.00')) + delivery_charge)),
		}]

	result_url = request.build_absolute_uri(reverse('hesabpay_result'))
	return {
		'email': customer.email,
		'user_id': f'habib-order-{order.pk}',
		'items': gateway_items,
		'redirect_success_url': result_url,
		'redirect_failure_url': result_url,
	}


@login_required(login_url='login')
def checkout(request):
	customer = Customer.objects.filter(user=request.user).first()
	if customer is None:
		messages.error(request, 'Complete your customer profile before checkout.')
		return redirect('profile')
	order, _ = Order.objects.get_or_create(customer=customer, complete=False)
	items = order.orderitem_set.select_related('product').all()
	if not items.exists():
		messages.info(request, 'Your cart is empty.')
		return redirect('cart')
	store_settings = StoreSettings.current()
	delivery_charge = _delivery_charge_for(items, store_settings)

	context = {
		'items': items,
		'order': order,
		'cartItems': order.get_cart_items,
		'cash_on_delivery_enabled': store_settings is None or store_settings.cash_on_delivery_enabled,
		'delivery_charge': delivery_charge,
		'checkout_subtotal': order.get_cart_subtotal,
		'checkout_total': order.get_cart_subtotal + delivery_charge,
		'saved_addresses': customer.saved_addresses.all(),
		'hesabpay_enabled': bool(
			settings.HESABPAY_API_KEY and settings.HESABPAY_ACCOUNT_NUMBER
		),
	}
	return render(request, 'store/checkout.html', context)


@login_required(login_url='login')
@require_POST
def updateItem(request):
	try:
		data = json.loads(request.body)
		product_id = int(data.get('productId'))
		action = data.get('action')
	except (json.JSONDecodeError, UnicodeDecodeError, AttributeError, TypeError, ValueError):
		return JsonResponse({'error': 'Invalid cart request.'}, status=400)
	if action not in ('add', 'remove'):
		return JsonResponse({'error': 'Choose a valid cart action.'}, status=400)
	customer = Customer.objects.filter(user=request.user).first()
	if customer is None:
		return JsonResponse({'error': 'Complete your customer profile before shopping.'}, status=400)

	try:
		with transaction.atomic():
			order, _ = Order.objects.get_or_create(customer=customer, complete=False)
			order = Order.objects.select_for_update().get(pk=order.pk)
			product = Product.objects.select_for_update().get(pk=product_id)
			item = OrderItem.objects.select_for_update().filter(order=order, product=product).first()
			if action == 'add':
				if not product.is_active:
					return JsonResponse({'error': 'This product is no longer available.'}, status=409)
				quantity = item.quantity or 0 if item else 0
				if quantity >= product.stock_quantity:
					return JsonResponse({
						'error': f'Only {product.stock_quantity} of {product.name} are currently in stock.'
					}, status=409)
				if item:
					item.quantity = quantity + 1
					item.save(update_fields=['quantity'])
				else:
					OrderItem.objects.create(order=order, product=product, quantity=1)
			else:
				if item is None:
					return JsonResponse({'error': 'This item is no longer in your cart.'}, status=404)
				item.quantity = (item.quantity or 0) - 1
				if item.quantity <= 0:
					item.delete()
				else:
					item.save(update_fields=['quantity'])
	except Product.DoesNotExist:
		return JsonResponse({'error': 'This product is no longer available.'}, status=404)
	return JsonResponse({'message': 'Cart updated.'})

@login_required(login_url='login')
@require_POST
def processOrder(request):
	try:
		data = json.loads(request.body)
	except (json.JSONDecodeError, UnicodeDecodeError):
		return JsonResponse({'error': 'Invalid checkout request.'}, status=400)
	if not isinstance(data, dict):
		return JsonResponse({'error': 'Invalid checkout request.'}, status=400)

	payment_method = data.get('payment_method')
	if payment_method not in (Order.PaymentMethod.CASH, Order.PaymentMethod.HESABPAY):
		return JsonResponse({'error': 'Choose a supported payment method.'}, status=400)
	store_settings = StoreSettings.current()
	if payment_method == Order.PaymentMethod.CASH:
		if store_settings and not store_settings.cash_on_delivery_enabled:
			return JsonResponse({'error': 'Cash on delivery is currently unavailable.'}, status=400)

	customer = Customer.objects.filter(user=request.user).first()
	if customer is None:
		return JsonResponse({'error': 'Complete your customer profile before checkout.'}, status=400)
	order = (
		Order.objects.filter(customer=customer, complete=False)
		.prefetch_related('orderitem_set__product')
		.first()
	)
	if order is None or not order.orderitem_set.exists():
		return JsonResponse({'error': 'Your cart is empty.'}, status=400)

	try:
		shipping_data = _validate_shipping_data(order, data, customer=customer)
	except CheckoutError as exc:
		return JsonResponse({'error': str(exc)}, status=400)

	checkout_items = list(order.orderitem_set.select_related('product'))
	delivery_charge = _delivery_charge_for(checkout_items, store_settings)
	if payment_method == Order.PaymentMethod.CASH:
		try:
			order, items = _finalize_checkout_order(
				order,
				customer,
				payment_method,
				shipping_data,
				delivery_charge=delivery_charge,
			)
		except CheckoutError as exc:
			return JsonResponse({'error': str(exc)}, status=409)
		return JsonResponse(_checkout_summary(order, items), status=201)

	if not settings.HESABPAY_API_KEY or not settings.HESABPAY_ACCOUNT_NUMBER:
		return JsonResponse({
			'error': 'HesabPay is not configured. Contact the store administrator or choose cash on delivery.',
		}, status=503)

	items = list(order.orderitem_set.select_related('product'))
	try:
		expected_total = _as_money(order.get_cart_subtotal + delivery_charge)
		session = _hesabpay_api_request(
			'POST',
			'/api/v1/payment/create-session',
			_hesabpay_session_payload(request, order, customer, items, delivery_charge),
		)
	except (CheckoutError, HesabPayAPIError) as exc:
		logger.warning('HesabPay session creation failed: %s', exc)
		return JsonResponse({'error': 'HesabPay could not start payment. Your cart is unchanged; try again.'}, status=502)

	checkout_url = session.get('url')
	session_id = session.get('session_id')
	url_parts = urlsplit(checkout_url) if isinstance(checkout_url, str) else None
	if (
		session.get('success') is not True
		or session.get('status_code') != 10
		or not isinstance(session_id, str)
		or not session_id
		or url_parts is None
		or url_parts.scheme != 'https'
		or not url_parts.hostname
		or url_parts.username
		or url_parts.password
	):
		return JsonResponse({'error': 'HesabPay returned an invalid payment session. Your cart is unchanged.'}, status=502)

	try:
		order, _ = _finalize_checkout_order(
			order,
			customer,
			payment_method,
			shipping_data,
			gateway_session_id=session_id,
			expected_total=expected_total,
			delivery_charge=delivery_charge,
		)
	except CheckoutError as exc:
		return JsonResponse({'error': str(exc)}, status=409)
	return JsonResponse({'checkout_url': checkout_url})


def hesabpay_result(request):
	return render(request, 'store/payment_result.html')


@csrf_exempt
@require_POST
def hesabpay_webhook(request):
	if not settings.HESABPAY_API_KEY or not settings.HESABPAY_ACCOUNT_NUMBER:
		return JsonResponse({'error': 'HesabPay webhook is not configured.'}, status=503)
	try:
		payload = json.loads(request.body)
	except (json.JSONDecodeError, UnicodeDecodeError):
		return JsonResponse({'error': 'Invalid webhook payload.'}, status=400)
	if not isinstance(payload, dict):
		return JsonResponse({'error': 'Invalid webhook payload.'}, status=400)

	signature = payload.get('signature')
	timestamp = payload.get('timestamp')
	if not isinstance(signature, str) or not isinstance(timestamp, str):
		return JsonResponse({'error': 'Webhook signature is missing.'}, status=400)
	try:
		verification = _hesabpay_api_request(
			'POST',
			'/api/v1/hesab/webhooks/verify-signature',
			{'signature': signature, 'timestamp': timestamp},
		)
	except HesabPayAPIError as exc:
		logger.warning('HesabPay signature verification failed: %s', exc)
		return JsonResponse({'error': 'Unable to verify the payment notification.'}, status=503)
	if verification.get('success') is not True:
		return JsonResponse({'error': 'Invalid webhook signature.'}, status=403)

	if payload.get('type') == 'webhook.validation' and payload.get('test') is True:
		return JsonResponse({'success': True})

	user_id = payload.get('user_id')
	prefix = 'habib-order-'
	if not isinstance(user_id, str) or not user_id.startswith(prefix):
		return JsonResponse({'error': 'Unknown merchant order reference.'}, status=400)
	try:
		order_id = int(user_id[len(prefix):])
	except ValueError:
		return JsonResponse({'error': 'Invalid merchant order reference.'}, status=400)

	with transaction.atomic():
		order = Order.objects.select_for_update().filter(
			pk=order_id,
			complete=True,
			payment_method=Order.PaymentMethod.HESABPAY,
		).first()
		if order is None:
			return JsonResponse({'error': 'Order not found.'}, status=404)
		if payload.get('session_id') and payload['session_id'] != order.gateway_session_id:
			return JsonResponse({'error': 'Payment session does not match the order.'}, status=409)

		if payload.get('success') is False:
			if order.payment_status != Order.PaymentStatus.PAID:
				order.payment_status = Order.PaymentStatus.FAILED
				order.save(update_fields=['payment_status'])
			return JsonResponse({'success': True})

		transaction_id = payload.get('transaction_id')
		if payload.get('success') is not True or payload.get('status_code') != 10:
			return JsonResponse({'error': 'Payment notification is not a successful transaction.'}, status=400)
		if not isinstance(transaction_id, str) or not transaction_id:
			return JsonResponse({'error': 'Payment transaction ID is missing.'}, status=400)
		if order.payment_status == Order.PaymentStatus.PAID:
			if order.transaction_id == transaction_id:
				return JsonResponse({'success': True})
			return JsonResponse({'error': 'A different transaction is already recorded.'}, status=409)

		try:
			webhook_amount = _as_money(payload.get('amount'))
			expected_amount = _as_money(order.get_cart_total)
		except (InvalidOperation, TypeError, ValueError):
			return JsonResponse({'error': 'Payment amount is invalid.'}, status=400)
		if webhook_amount != expected_amount:
			return JsonResponse({'error': 'Payment amount does not match the order.'}, status=409)

		try:
			transaction_record = _hesabpay_api_request(
				'GET',
				f'/api/v1/hesab/get/transaction-detail/{quote(transaction_id, safe="")}',
			)
		except HesabPayAPIError as exc:
			logger.warning('HesabPay transaction lookup failed for order %s: %s', order.pk, exc)
			return JsonResponse({'error': 'Payment verification is unavailable; the order remains pending.'}, status=503)

		record = transaction_record.get('data')
		if (
			transaction_record.get('success') is not True
			or not isinstance(record, dict)
			or str(record.get('hesab_transaction_id')) != transaction_id
			or record.get('status') is None
			or str(record.get('to_account_number')).strip() != str(settings.HESABPAY_ACCOUNT_NUMBER).strip()
		):
			return JsonResponse({'error': 'HesabPay transaction details could not be verified.'}, status=409)
		try:
			record_amount = _as_money(record.get('amount'))
		except (InvalidOperation, TypeError, ValueError):
			return JsonResponse({'error': 'HesabPay transaction amount is invalid.'}, status=409)
		if record_amount != expected_amount:
			return JsonResponse({'error': 'HesabPay transaction amount does not match the order.'}, status=409)

		if order.status == Order.Status.UNKNOWN:
			order.transition_to(Order.Status.PENDING, note='HesabPay order submitted.')
		if order.status == Order.Status.PENDING:
			try:
				order.transition_to(Order.Status.CONFIRMED, note='HesabPay payment verified.')
			except ValidationError as exc:
				# Payment is real, but stock may have changed since checkout. Keep the
				# order pending and paid for staff resolution instead of losing the event.
				order.transaction_id = transaction_id
				order.payment_status = Order.PaymentStatus.PAID
				order.save(update_fields=['transaction_id', 'payment_status'])
				logger.error('Paid order %s could not reserve inventory: %s', order.pk, exc)
				return JsonResponse({'success': True, 'inventory_review_required': True})
		order.transaction_id = transaction_id
		order.payment_status = Order.PaymentStatus.PAID
		order.save(update_fields=['transaction_id', 'payment_status'])
	return JsonResponse({'success': True})

# login
def loginUser(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        try:
            user = User.objects.get(username = username)
        except: 
            return HttpResponse('userName or password is incorect')
        user = authenticate(request, username = username, password = password)
        if user is not None:
            login(request, user)
            return redirect('store')
            
        else:
            return HttpResponse("an error")
            
    context = {}
    return render(request,'store/login_register.html', context)


@require_POST
def logoutUser(request):
    logout(request)
    return redirect('login')



from django.contrib.auth import login, authenticate
from django.shortcuts import render, redirect
# from .forms import CustomUserCreationForm  # Import your custom form

# def signup(request):
#     if request.method == 'POST':
#         form = CustomUserCreationForm(request.POST)
		
#         if form.is_valid():
#             user = form.save()
#             username = form.cleaned_data.get('username')
#             password = form.cleaned_data.get('password1')
			
			
#             user = authenticate(username=username, password=password)
			
#             login(request, user)
			
#             return redirect('store')  # Replace 'home' with the URL name of your home page
#     else:
#         form = CustomUserCreationForm()
#     return render(request, 'store/signup.html', {'form': form})
from django.views.generic import View, TemplateView, CreateView, FormView, DetailView, ListView
from .forms import *
from django.urls import reverse_lazy

class CustomerRegistrationView(CreateView):
    template_name = "store/signUP.html"
    form_class = CustomerRegistrationForm
    success_url = reverse_lazy("store")

    def form_valid(self, form):
        
        username = form.cleaned_data.get("username")
        password = form.cleaned_data.get("password")
        confirm_Password = form.cleaned_data.get("confirm_Password")
        email = form.cleaned_data.get("email")
        phone = form.cleaned_data.get("phone")
        if password == confirm_Password:
            user = User.objects.create_user(username, email, password)
            form.instance.user = user
            login(self.request, user)
            return super().form_valid(form)
        else:
            return HttpResponse("password does not match")
			

def customerUpdate(request):
	
	context = {}
	return render(request,'store/customerUpdate.html', context)
def erors(request):
	return 0

# about
def about(request):
	context = {
		'staff_members': StaffMember.objects.filter(is_active=True).order_by('display_order', 'full_name'),
	}
	return render(request , 'store/about.html',context)
from .forms import CustomerAddressForm, ProfileForm

@login_required(login_url='login')
def profile(request):
	users = request.user
	customer = getattr(users, 'customer', None)
	orders = Order.objects.filter(customer=customer, complete=True) if customer else Order.objects.none()
	orders = orders.order_by('-date_ordered').prefetch_related('orderitem_set__product')
	active_tab = request.GET.get('tab', 'overview')
	if request.method == 'POST':
		active_tab = 'security' if request.POST.get('form_type') == 'password' else 'details'
	if active_tab not in {'overview', 'orders', 'details', 'addresses', 'wishlist', 'security'}:
		active_tab = 'overview'

	form = ProfileForm(
		request.POST if request.method == 'POST' and request.POST.get('form_type') == 'profile' else None,
		request.FILES if request.method == 'POST' and request.POST.get('form_type') == 'profile' else None,
		user=users,
		customer=customer,
	)
	password_form = PasswordChangeForm(
		users,
		request.POST if request.method == 'POST' and request.POST.get('form_type') == 'password' else None,
	)
	for field in password_form.fields.values():
		field.widget.attrs['class'] = 'form-control'

	if request.method == 'POST':
		if request.POST.get('form_type') == 'profile' and form.is_valid():
			form.save()
			messages.success(request, 'Your profile has been updated.')
			return redirect('profile')
		if request.POST.get('form_type') == 'password' and password_form.is_valid():
			password_form.save()
			update_session_auth_hash(request, users)
			messages.success(request, 'Your password has been changed.')
			return redirect('profile')

	search = request.GET.get('q', '').strip()
	status_filter = request.GET.get('status', '').strip()
	if search:
		orders = orders.filter(Q(pk__icontains=search) | Q(orderitem__product_name__icontains=search)).distinct()
	if status_filter in dict(Order.Status.choices):
		orders = orders.filter(status=status_filter)
	orders_page = Paginator(orders, 8).get_page(request.GET.get('page'))
	addresses = customer.saved_addresses.all() if customer else CustomerAddress.objects.none()
	edit_address = None
	if active_tab == 'addresses' and customer and request.GET.get('edit'):
		edit_address = get_object_or_404(CustomerAddress, pk=request.GET['edit'], customer=customer)
	wishlist = customer.wishlist_items.select_related('product', 'product__category') if customer else WishlistItem.objects.none()
	recent_orders = (Order.objects.filter(customer=customer, complete=True).order_by('-date_ordered')
		.prefetch_related('orderitem_set__product')[:3]) if customer else Order.objects.none()
	full_name = (customer.name or users.username) if customer else users.get_full_name() or users.username
	initials = ''.join(word[:1] for word in full_name.split()[:2]).upper() or users.username[:2].upper()

	context = {
		'users': users,
		'form': form,
		'address_form': CustomerAddressForm(instance=edit_address),
		'edit_address': edit_address,
		'password_form': password_form,
		'order_user': orders_page,
		'orders_page': orders_page,
		'recent_orders': recent_orders,
		'addresses': addresses,
		'wishlist': wishlist,
		'active_tab': active_tab,
		'search': search,
		'status_filter': status_filter,
		'full_name': full_name,
		'greeting_name': full_name.split()[0] if full_name.split() else users.username,
		'initials': initials,
		'status_choices': Order.Status.choices,
		'total_orders': customer.order_set.filter(complete=True).count() if customer else 0,
		'pending_orders': customer.order_set.filter(complete=True, status=Order.Status.PENDING).count() if customer else 0,
		'delivered_orders': customer.order_set.filter(complete=True, status=Order.Status.DELIVERED).count() if customer else 0,
		'wishlist_count': customer.wishlist_items.count() if customer else 0,
	}

	return render(request, 'store/profile.html', context)


@login_required(login_url='login')
@require_POST
def profile_address_save(request, address_id=None):
	customer = get_object_or_404(Customer, user=request.user)
	address = get_object_or_404(CustomerAddress, pk=address_id, customer=customer) if address_id else None
	form = CustomerAddressForm(request.POST, instance=address)
	if form.is_valid():
		instance = form.save(commit=False)
		instance.customer = customer
		instance.save()
		messages.success(request, 'Saved address updated.' if address else 'Address saved to your account.')
	else:
		messages.error(request, 'Check the address fields and try again.')
	return redirect('/profile/?tab=addresses')


@login_required(login_url='login')
@require_POST
def profile_address_delete(request, address_id):
	customer = get_object_or_404(Customer, user=request.user)
	address = get_object_or_404(CustomerAddress, pk=address_id, customer=customer)
	was_default = address.is_default
	with transaction.atomic():
		address.delete()
		if was_default:
			next_address = customer.saved_addresses.order_by('-created_at', '-pk').first()
			if next_address:
				next_address.is_default = True
				next_address.save(update_fields=['is_default'])
	messages.success(request, 'Saved address removed.')
	return redirect('/profile/?tab=addresses')


@login_required(login_url='login')
@require_POST
def profile_wishlist_add(request, product_id):
	customer = get_object_or_404(Customer, user=request.user)
	product = get_object_or_404(Product, pk=product_id, is_active=True)
	WishlistItem.objects.get_or_create(customer=customer, product=product)
	messages.success(request, f'{product.name} was added to your wishlist.')
	next_url = request.POST.get('next', '')
	if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
		next_url = '/profile/?tab=wishlist'
	return redirect(next_url)


@login_required(login_url='login')
@require_POST
def profile_wishlist_remove(request, item_id):
	customer = get_object_or_404(Customer, user=request.user)
	item = get_object_or_404(WishlistItem, pk=item_id, customer=customer)
	item.delete()
	messages.success(request, 'Item removed from your wishlist.')
	return redirect('/profile/?tab=wishlist')


@login_required(login_url='login')
def track_order(request, order_id):
	customer = getattr(request.user, 'customer', None)
	if customer is None:
		raise Http404

	order = get_object_or_404(
		Order.objects.filter(customer=customer, complete=True)
		.select_related('customer')
		.prefetch_related(
			'orderitem_set__product',
			'shippingaddress_set',
			Prefetch(
				'status_history',
				queryset=OrderStatusHistory.objects.only(
					'id', 'order_id', 'previous_status', 'new_status', 'changed_at', 'customer_message'
				).order_by('changed_at', 'pk'),
				to_attr='tracking_events',
			),
		),
		pk=order_id,
	)

	steps = [
		(Order.Status.PENDING, 'Order placed'),
		(Order.Status.CONFIRMED, 'Confirmed'),
		(Order.Status.PROCESSING, 'Processing'),
		(Order.Status.SHIPPED, 'Shipped'),
		(Order.Status.OUT_FOR_DELIVERY, 'Out for delivery'),
		(Order.Status.DELIVERED, 'Delivered'),
	]
	step_index = {status: index for index, (status, _) in enumerate(steps)}
	event_dates = {}
	event_messages = {}
	cancellation_event = None
	for event in order.tracking_events:
		if event.new_status in step_index:
			event_dates.setdefault(event.new_status, event.changed_at)
			if event.customer_message:
				event_messages[event.new_status] = event.customer_message
		if event.new_status == Order.Status.CANCELLED:
			cancellation_event = event

	if order.status == Order.Status.CANCELLED:
		last_completed = step_index.get(cancellation_event.previous_status, 0) if cancellation_event else 0
		current_step = None
	else:
		last_completed = step_index.get(order.status, -1)
		current_step = order.status if order.status in step_index else None

	timeline = []
	for index, (status, label) in enumerate(steps):
		actual_date = event_dates.get(status)
		if status == Order.Status.PENDING and actual_date is None:
			actual_date = order.date_ordered
		timeline.append({
			'status': status,
			'label': label,
			'done': index <= last_completed,
			'current': status == current_step,
			'changed_at': actual_date if index <= last_completed else None,
			'customer_message': event_messages.get(status, ''),
		})
	if order.status == Order.Status.CANCELLED:
		timeline.append({
			'status': Order.Status.CANCELLED,
			'label': 'Cancelled',
			'done': True,
			'current': True,
			'changed_at': cancellation_event.changed_at if cancellation_event else None,
			'customer_message': cancellation_event.customer_message if cancellation_event else '',
		})

	context = {
		'order': order,
		'items': order.orderitem_set.all(),
		'shipping_address': order.shippingaddress_set.all().first(),
		'timeline': timeline,
		'cancellation_date': cancellation_event.changed_at if cancellation_event else None,
		'estimated_delivery_at': order.estimated_delivery_at,
	}
	return render(request, 'store/order_tracking.html', context)

def view(request):
	
	
	context = {}
	
	return render(request , 'store/view.html',context)

@staff_member_required(login_url='admin:login')
def adminPanal(request):
	context = {
		'total_products': Product.objects.count(),
		'active_products': Product.objects.filter(is_active=True).count(),
		'out_of_stock_products': Product.objects.filter(is_active=True, stock_quantity=0).count(),
		'low_stock_products': Product.objects.filter(
			is_active=True,
			stock_quantity__gt=0,
			stock_quantity__lte=F('low_stock_threshold'),
		).count(),
		'total_categories': Category.objects.filter(is_active=True).count(),
		'total_customers': Customer.objects.count(),
		'total_orders': Order.objects.count(),
		'pending_orders': Order.objects.filter(status=Order.Status.PENDING).count(),
		'products': Product.objects.select_related('category').order_by('-date_added', '-pk')[:25],
		'recent_orders': Order.objects.select_related('customer').prefetch_related('orderitem_set').order_by('-date_ordered', '-pk')[:20],
		'customers': Customer.objects.select_related('user').order_by('-pk')[:20],
		'categories': Category.objects.annotate(
			active_product_count=Count('product', filter=Q(product__is_active=True)),
		).order_by('display_order', 'name'),
		'homepage_sections': HomepageSection.objects.all(),
		'promotion_slides': PromotionSlide.objects.all(),
		'staff_members': StaffMember.objects.order_by('display_order', 'full_name'),
	}
	return render(request, 'store/admin_control_panel.html', context)

@staff_member_required(login_url='admin:login')
def customer(request):
	totalCustomer = Customer.objects.all()
	totalCustomer = totalCustomer.count()
	orders = Order.objects.all()
	totalOrders = Order.objects.all()
	totalOrders = totalOrders.count()

	customers = Customer.objects.all()

	context = {"totalCustomer":totalCustomer,'customers': customers, 'totalOrders':totalOrders ,'orders':orders}
	
	return render(request , 'store/customerAdmin.html',context)

@staff_member_required(login_url='admin:login')
def orderAdmin(request):
	orders = Order.objects.all()

	totalOrders = Order.objects.all()
	totalOrders = totalOrders.count()
	context = {'orders': orders, 'totalOrders':totalOrders}
	
	return render(request , 'store/orderAdmin.html',context)

@staff_member_required(login_url='admin:login')
def productAdmin(request):
	products = Product.objects.all()
	totalProduct = Product.objects.all()
	totalProduct = totalProduct.count()
	context = {'products':products, 'totalProduct':totalProduct}
	
	return render(request , 'store/productAdmin.html',context)

@staff_member_required(login_url='admin:login')
def createCustomer(request):
	form = CustomerForm
	if request.method == 'POST':
		form = CustomerForm(request.POST)
		if form.is_valid():
			form.save()
			return redirect('customerAdmin')
	context = {'form':form}
	
	return render(request , 'store/createCustomer.html',context)

@staff_member_required(login_url='admin:login')
def UpdateCustomer(request,pk):
	customer = Customer.objects.get(id = pk)
	form = CustomerForm(instance=customer)
	if request.method =='POST':
		form = CustomerForm(request.POST,instance=customer)
		if form.is_valid():
			form.save()
			return redirect('customerAdmin')
	context = {'form':form}
	return render(request , 'store/updateCustomer.html',context)


@staff_member_required(login_url='admin:login')
def createOrder(request):
	form = OrderForm
	if request.method == "POST":
		form = OrderForm(request.POST)
		if form.is_valid():
			form.save()
			return redirect('orderAdmin')

	context = {'form':form}
	return render(request , 'store/createOrder.html',context)

@staff_member_required(login_url='admin:login')
def upgradeOrder(request,pk):
	# Keep older callers on the authoritative status transition workflow.
	from .admin_views import order_detail
	return order_detail(request, pk)
