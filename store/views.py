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
from django.db.models import Prefetch, Q
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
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

def store(request):

	if request.user.is_authenticated:
		customer = request.user.customer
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
	category_query = 'Drinks' if q.casefold() == 'beverages' else q
	selected_category = categorys.filter(name__iexact=category_query).first() if q else None
	products = Product.objects.filter(category__is_active=True)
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
	context = {
		'products': products,
		'cartItems': cartItems,
		'categorys': categorys,
		'categories': categorys,
		'search_query': search_query,
	}
	return render(request, 'store/store.html', context)


def product_detail(request, product_id):
	product = get_object_or_404(
		Product.objects.select_related('category').filter(category__is_active=True),
		pk=product_id,
	)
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
	}
	return render(request, 'store/product_detail.html', context)

def cart(request):

	if request.user.is_authenticated:
		customer = request.user.customer
		order, created = Order.objects.get_or_create(customer=customer, complete=False)
		items = order.orderitem_set.all()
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


def _validate_shipping_data(order, data):
	if not order.shipping:
		return None

	shipping = data.get('shipping')
	if not isinstance(shipping, dict):
		raise CheckoutError('Enter your delivery address before placing the order.')

	result = {}
	for field in ('address', 'city', 'state', 'zipcode'):
		value = shipping.get(field)
		if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
			raise CheckoutError('Complete each delivery address field (maximum 200 characters).')
		result[field] = value.strip()
	return result


def _snapshot_items(items):
	for item in items:
		if item.product is None:
			raise CheckoutError('A product in your cart is no longer available. Remove it and try again.')
		item.product_name = item.product.name
		item.unit_price = _as_money(item.product.price)
		item.save(update_fields=['product_name', 'unit_price'])


def _finalize_checkout_order(
	order,
	customer,
	payment_method,
	shipping_data,
	gateway_session_id='',
	expected_total=None,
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
		_snapshot_items(items)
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


def _hesabpay_session_payload(request, order, customer, items):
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
	if len(gateway_items) > 20:
		gateway_items = [{
			'id': f'habib-order-{order.pk}',
			'name': f'Order #{order.pk}',
			'price': float(_as_money(order.get_cart_total)),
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

	context = {
		'items': items,
		'order': order,
		'cartItems': order.get_cart_items,
		'hesabpay_enabled': bool(
			settings.HESABPAY_API_KEY and settings.HESABPAY_ACCOUNT_NUMBER
		),
	}
	return render(request, 'store/checkout.html', context)


def updateItem(request):
	data = json.loads(request.body)
	productId = data['productId']
	action = data['action']
	print('Action:', action)
	print('Product:', productId)

	customer = request.user.customer
	product = Product.objects.get(id=productId)
	order, created = Order.objects.get_or_create(customer=customer, complete=False)

	orderItem, created = OrderItem.objects.get_or_create(order=order, product=product)

	if action == 'add':
		orderItem.quantity = (orderItem.quantity + 1)
	elif action == 'remove':
		orderItem.quantity = (orderItem.quantity - 1)

	orderItem.save()

	if orderItem.quantity <= 0:
		orderItem.delete()

	return JsonResponse('Item was added', safe=False)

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
		shipping_data = _validate_shipping_data(order, data)
	except CheckoutError as exc:
		return JsonResponse({'error': str(exc)}, status=400)

	if payment_method == Order.PaymentMethod.CASH:
		try:
			order, items = _finalize_checkout_order(
				order,
				customer,
				payment_method,
				shipping_data,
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
		expected_total = _as_money(order.get_cart_total)
		session = _hesabpay_api_request(
			'POST',
			'/api/v1/payment/create-session',
			_hesabpay_session_payload(request, order, customer, items),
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
			order.transition_to(Order.Status.CONFIRMED, note='HesabPay payment verified.')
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


# logot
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
from django.urls import reverse_lazy, reverse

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
from .forms import ProfileForm

@login_required(login_url='login')
def profile(request):
	users = request.user
	customer = getattr(users, 'customer', None)

	if customer is None:
		order_user = Order.objects.none()
	else:
		order_user = (
			Order.objects.filter(customer=customer, complete=True)
			.order_by('-date_ordered')
			.prefetch_related('orderitem_set__product')
		)

	form = ProfileForm(
		request.POST if request.method == 'POST' and request.POST.get('form_type') == 'profile' else None,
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

	context = {
		'users': users,
		'form': form,
		'password_form': password_form,
		'order_user': order_user,
	}

	return render(request, 'store/profile.html', context)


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
					'id', 'order_id', 'previous_status', 'new_status', 'changed_at'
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
	cancellation_event = None
	for event in order.tracking_events:
		if event.new_status in step_index:
			event_dates.setdefault(event.new_status, event.changed_at)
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
		})
	if order.status == Order.Status.CANCELLED:
		timeline.append({
			'status': Order.Status.CANCELLED,
			'label': 'Cancelled',
			'done': True,
			'current': True,
			'changed_at': cancellation_event.changed_at if cancellation_event else None,
		})

	context = {
		'order': order,
		'items': order.orderitem_set.all(),
		'shipping_address': order.shippingaddress_set.all().first(),
		'timeline': timeline,
		'cancellation_date': cancellation_event.changed_at if cancellation_event else None,
	}
	return render(request, 'store/order_tracking.html', context)

def view(request):
	
	
	context = {}
	
	return render(request , 'store/view.html',context)

def adminPanal(request):
	totalCustomer = Customer.objects.all()
	totalCustomer = totalCustomer.count()
	orders = Order.objects.all()
	totalOrders = Order.objects.all()
	totalOrders = totalOrders.count()

	customers = Customer.objects.all()

	context = {"totalCustomer":totalCustomer,'customers': customers, 'totalOrders':totalOrders ,'orders':orders}
	
	return render(request , 'store/admin.html',context)

def customer(request):
	totalCustomer = Customer.objects.all()
	totalCustomer = totalCustomer.count()
	orders = Order.objects.all()
	totalOrders = Order.objects.all()
	totalOrders = totalOrders.count()

	customers = Customer.objects.all()

	context = {"totalCustomer":totalCustomer,'customers': customers, 'totalOrders':totalOrders ,'orders':orders}
	
	return render(request , 'store/customerAdmin.html',context)

@staff_member_required(login_url='login')
def orderAdmin(request):
	orders = Order.objects.all()

	totalOrders = Order.objects.all()
	totalOrders = totalOrders.count()
	context = {'orders': orders, 'totalOrders':totalOrders}
	
	return render(request , 'store/orderAdmin.html',context)

def productAdmin(request):
	products = Product.objects.all()
	totalProduct = Product.objects.all()
	totalProduct = totalProduct.count()
	context = {'products':products, 'totalProduct':totalProduct}
	
	return render(request , 'store/productAdmin.html',context)

def createCustomer(request):
	form = CustomerForm
	if request.method == 'POST':
		form = CustomerForm(request.POST)
		if form.is_valid():
			form.save()
			return redirect('customerAdmin')
	context = {'form':form}
	
	return render(request , 'store/createCustomer.html',context)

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


@staff_member_required(login_url='login')
def createOrder(request):
	form = OrderForm
	if request.method == "POST":
		form = OrderForm(request.POST)
		if form.is_valid():
			form.save()
			return redirect('orderAdmin')

	context = {'form':form}
	return render(request , 'store/createOrder.html',context)

@staff_member_required(login_url='login')
def upgradeOrder(request,pk):
	order = Order.objects.get(id = pk)
	orderItems = OrderItem.objects.filter(id = pk)
	form = OrderForm(instance=order)
	if request.method =='POST':
		form = OrderForm(request.POST,instance= order)
		if form.is_valid():
			form.save()
			return redirect('orderAdmin')
	context = {'form':form, 'orderItems':orderItems}
	return render(request , 'store/createOrder.html',context)
