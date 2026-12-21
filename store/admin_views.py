from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.models import Group, Permission, User
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .admin_forms import (
    CategoryAdminForm, CustomerAdminForm, ManualOrderForm,
    ManualOrderItemFormSet, OrderStatusAdminForm,
    ProductAdminForm, ProductReviewForm, PromotionSlideAdminForm, StaffAccountForm,
    StaffMemberAdminForm, StoreSettingsAdminForm,
)
from .models import (
    AdminActivityLog, Category, Customer, HomepageSection, Order, OrderItem,
    Product, ProductReview, PromotionSlide, StaffMember, StockAdjustment,
    StoreSettings,
)
from .admin_forms import ADMIN_ROLE_NAMES


def _staff_view(permission):
    def decorator(view):
        protected = permission_required(permission, login_url='admin:login')(view)

        @wraps(view)
        def checked(request, *args, **kwargs):
            if request.user.is_authenticated and not request.user.is_staff:
                raise PermissionDenied
            if request.user.is_authenticated and not request.user.has_perm(permission):
                raise PermissionDenied
            return protected(request, *args, **kwargs)
        return checked
    return decorator


def _paged(request, queryset, per_page=10):
    return Paginator(queryset, per_page).get_page(request.GET.get('page'))


def _order_total(order):
    return sum((item.get_total for item in order.orderitem_set.all()), Decimal('0.00'))


def _log(request, action, instance, summary):
    AdminActivityLog.objects.create(
        actor=request.user, action=action, object_type=instance.__class__.__name__,
        object_id=str(instance.pk), summary=summary[:240],
    )


@staff_member_required(login_url='admin:login')
def dashboard(request):
    if not (request.user.has_perm('store.view_order') or request.user.has_perm('store.view_product')):
        raise PermissionDenied
    today = timezone.localdate()
    window = request.GET.get('period', '30')
    period_days = {'today': 1, '7': 7, '30': 30, 'month': today.day, 'year': 365}.get(window, 30)
    start_date = today - timedelta(days=period_days - 1)
    orders = Order.objects.filter(complete=True, archived_at__isnull=True, date_ordered__date__gte=start_date)
    paid_orders = orders.exclude(status=Order.Status.CANCELLED).filter(
        Q(payment_status=Order.PaymentStatus.PAID)
        | Q(payment_method=Order.PaymentMethod.CASH, status=Order.Status.DELIVERED)
    ).prefetch_related('orderitem_set')
    revenue = sum((_order_total(order) for order in paid_orders), Decimal('0.00'))
    recent_orders = Order.objects.filter(complete=True, archived_at__isnull=True).select_related('customer').prefetch_related('orderitem_set').order_by('-date_ordered', '-pk')[:8]
    low_stock = Product.objects.filter(is_active=True, stock_quantity__gt=0, stock_quantity__lte=F('low_stock_threshold'))
    daily = []
    for offset in range(min(period_days, 14) - 1, -1, -1):
        day = today - timedelta(days=offset)
        day_orders = paid_orders.filter(date_ordered__date=day)
        day_total = sum((_order_total(order) for order in day_orders), Decimal('0.00'))
        daily.append({'label': day.strftime('%b %d'), 'revenue': float(day_total), 'orders': day_orders.count()})
    status_counts = [
        {'label': label, 'value': Order.objects.filter(complete=True, archived_at__isnull=True, status=value).count(), 'key': value}
        for value, label in Order.Status.choices if value != Order.Status.UNKNOWN
    ]
    context = {
        'active_nav': 'dashboard', 'period': window,
        'total_revenue': revenue,
        'total_orders': Order.objects.filter(complete=True, archived_at__isnull=True).count(),
        'pending_orders': Order.objects.filter(complete=True, archived_at__isnull=True, status=Order.Status.PENDING).count(),
        'total_products': Product.objects.count(),
        'total_customers': Customer.objects.count(),
        'low_stock_count': low_stock.count(),
        'out_of_stock_count': Product.objects.filter(is_active=True, stock_quantity=0).count(),
        'recent_orders': recent_orders, 'low_stock_products': low_stock.select_related('category')[:5],
        'recent_products': Product.objects.select_related('category').order_by('-date_added', '-pk')[:5],
        'recent_customers': Customer.objects.order_by('-pk')[:5],
        'chart_labels': [point['label'] for point in daily],
        'chart_revenue': [point['revenue'] for point in daily],
        'chart_orders': [point['orders'] for point in daily],
        'status_counts': status_counts,
        'can_view_orders': request.user.has_perm('store.view_order'),
        'can_view_products': request.user.has_perm('store.view_product'),
        'can_view_customers': request.user.has_perm('store.view_customer'),
    }
    template_name = 'store/admin/dashboard.html'
    if context['can_view_orders'] and not context['can_view_products']:
        template_name = 'store/admin/dashboard_orders.html'
    elif context['can_view_products'] and not context['can_view_orders']:
        template_name = 'store/admin/dashboard_products.html'
    elif context['can_view_orders'] and context['can_view_products'] and not (
        request.user.has_perm('store.change_order') and request.user.has_perm('store.change_product')
    ):
        template_name = 'store/admin/dashboard_readonly.html'
    return render(request, template_name, context)


@_staff_view('store.view_product')
def products(request, promo_page=False):
    queryset = Product.objects.select_related('category').all()
    search = request.GET.get('q', '').strip()
    if search:
        queryset = queryset.filter(Q(name__icontains=search) | Q(description__icontains=search))
    category = request.GET.get('category', '')
    if category.isdigit():
        queryset = queryset.filter(category_id=int(category))
    stock = request.GET.get('stock', '')
    if stock == 'in':
        queryset = queryset.filter(stock_quantity__gt=F('low_stock_threshold'))
    elif stock == 'low':
        queryset = queryset.filter(stock_quantity__gt=0, stock_quantity__lte=F('low_stock_threshold'))
    elif stock == 'out':
        queryset = queryset.filter(stock_quantity=0)
    elif stock == 'inactive':
        queryset = queryset.filter(is_active=False)
    promotion = request.GET.get('promotion', '')
    promotion_fields = {'new': 'is_new_arrival', 'best': 'is_best_seller', 'featured': 'is_featured', 'trending': 'is_trending'}
    if promotion in promotion_fields:
        queryset = queryset.filter(**{promotion_fields[promotion]: True})
    queryset = queryset.order_by('name')
    return render(request, 'store/admin/products.html', {
        'active_nav': 'promotions' if promo_page else 'products',
        'page_title': 'Promotions' if promo_page else 'Products',
        'products': _paged(request, queryset),
        'categories': Category.objects.order_by('name'), 'search': search,
        'category_filter': category, 'stock_filter': stock, 'promotion_filter': promotion,
    })


@_staff_view('store.add_product')
def product_add(request):
    return _product_form(request)


@_staff_view('store.change_product')
def product_edit(request, pk):
    return _product_form(request, get_object_or_404(Product, pk=pk))


def _product_form(request, instance=None):
    editing = instance is not None
    form = ProductAdminForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        product = form.save()
        _log(request, 'product_saved', product, f'Saved product {product.name}')
        messages.success(request, f'{product.name} was saved successfully.')
        action = request.POST.get('save_action')
        if action == 'continue':
            return redirect('admin_product_edit', pk=product.pk)
        if action == 'add_another':
            return redirect('admin_product_add')
        return redirect('admin_products')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'products', 'form': form,
        'page_title': 'Edit product' if editing else 'Add product',
        'cancel_url': 'admin_products', 'save_actions': True,
    })


@_staff_view('store.delete_product')
@require_POST
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    product.is_active = False
    product.save(update_fields=['is_active', 'updated_at'])
    _log(request, 'product_archived', product, f'Archived product {product.name}')
    messages.success(request, f'{product.name} was archived.')
    return redirect('admin_products')


@_staff_view('store.view_product')
@require_POST
def inventory_update(request, pk):
    if not request.user.has_perm('store.change_product') and not request.user.groups.filter(name='Inventory Manager').exists():
        raise PermissionDenied
    product = get_object_or_404(Product, pk=pk)
    try:
        quantity = int(request.POST.get('stock_quantity', ''))
        threshold = int(request.POST.get('low_stock_threshold', ''))
        reason = request.POST.get('reason', '').strip()
        if quantity < 0 or threshold < 0 or not reason:
            raise ValueError
    except (TypeError, ValueError):
        messages.error(request, 'Enter a reason and use stock values of zero or greater.')
        return redirect('admin_inventory')
    with transaction.atomic():
        product = Product.objects.select_for_update().get(pk=product.pk)
        previous_quantity = product.stock_quantity
        Product.objects.filter(pk=product.pk).update(
            stock_quantity=quantity, low_stock_threshold=threshold, updated_at=timezone.now(),
        )
        if previous_quantity != quantity:
            StockAdjustment.objects.create(
                product=product, previous_quantity=previous_quantity, new_quantity=quantity,
                reason=reason or 'Admin inventory update', changed_by=request.user,
            )
        AdminActivityLog.objects.create(
            actor=request.user, action='stock_updated', object_type='Product',
            object_id=str(product.pk), summary=f'Updated {product.name} stock from {previous_quantity} to {quantity}',
        )
    messages.success(request, f'Stock for {product.name} was updated.')
    return redirect('admin_inventory')


@_staff_view('store.view_product')
def inventory(request):
    queryset = Product.objects.select_related('category').all().order_by('stock_quantity', 'name')
    search = request.GET.get('q', '').strip()
    if search:
        queryset = queryset.filter(Q(name__icontains=search) | Q(category__name__icontains=search))
    stock = request.GET.get('stock', '')
    if stock == 'low':
        queryset = queryset.filter(stock_quantity__gt=0, stock_quantity__lte=F('low_stock_threshold'))
    elif stock == 'out':
        queryset = queryset.filter(stock_quantity=0)
    return render(request, 'store/admin/inventory.html', {
        'active_nav': 'inventory', 'products': _paged(request, queryset, 15),
        'search': search, 'stock_filter': stock,
    })


@_staff_view('store.view_stockadjustment')
def stock_history(request):
    adjustments = StockAdjustment.objects.select_related('product', 'changed_by')
    return render(request, 'store/admin/stock_history.html', {
        'active_nav': 'inventory', 'adjustments': _paged(request, adjustments, 25),
    })


@_staff_view('store.view_product')
def promotions(request):
    fields = {
        'new': 'is_new_arrival', 'best': 'is_best_seller',
        'featured': 'is_featured', 'trending': 'is_trending',
    }
    if request.method == 'POST':
        if not request.user.has_perm('store.change_product'):
            raise PermissionDenied
        key = request.POST.get('promotion', '')
        action = request.POST.get('action', '')
        ids = request.POST.getlist('products')
        field = fields.get(key)
        if not field or action not in ('add', 'remove') or not ids:
            messages.error(request, 'Select a promotion, action, and at least one product.')
        else:
            updated = Product.objects.filter(pk__in=ids).update(**{field: action == 'add'})
            messages.success(request, f'Updated {updated} product(s) in the promotion.')
            AdminActivityLog.objects.create(actor=request.user, action='promotion_updated', object_type='Product', object_id=','.join(ids)[:80], summary=f'{action.title()}ed {updated} products for promotion {key}')
        return redirect('admin_promotions')
    promotion_cards = [
        {'key': 'new', 'title': 'New Arrivals', 'summary': 'Recently added products.', 'count': Product.objects.filter(is_new_arrival=True).count(), 'field': 'is_new_arrival'},
        {'key': 'best', 'title': 'Best Sellers', 'summary': 'Products marked as popular.', 'count': Product.objects.filter(is_best_seller=True).count(), 'field': 'is_best_seller'},
        {'key': 'featured', 'title': 'Featured Products', 'summary': 'Handpicked products for the storefront.', 'count': Product.objects.filter(is_featured=True).count(), 'field': 'is_featured'},
        {'key': 'trending', 'title': 'Trending Products', 'summary': 'Products currently highlighted as trending.', 'count': Product.objects.filter(is_trending=True).count(), 'field': 'is_trending'},
        {'key': 'offers', 'title': 'Special Offers', 'summary': 'Products with an active scheduled discount.', 'count': Product.objects.filter(is_active=True, discount_percentage__gt=0).filter(Q(discount_start__isnull=True) | Q(discount_start__lte=timezone.now()), Q(discount_end__isnull=True) | Q(discount_end__gt=timezone.now())).count(), 'field': ''},
    ]
    selected = request.GET.get('promotion', '')
    queryset = Product.objects.select_related('category').all().order_by('name')
    if selected in fields:
        queryset = queryset.filter(**{fields[selected]: True})
    elif selected == 'offers':
        now = timezone.now()
        queryset = queryset.filter(is_active=True, discount_percentage__gt=0).filter(
            Q(discount_start__isnull=True) | Q(discount_start__lte=now),
            Q(discount_end__isnull=True) | Q(discount_end__gt=now),
        )
    return render(request, 'store/admin/promotions.html', {
        'active_nav': 'promotions', 'promotion_cards': promotion_cards,
        'products': _paged(request, queryset, 15), 'selected_promotion': selected,
    })


@_staff_view('store.view_category')
def categories(request):
    queryset = Category.objects.annotate(active_product_count=Count('product', filter=Q(product__is_active=True))).order_by('display_order', 'name')
    search = request.GET.get('q', '').strip()
    if search:
        queryset = queryset.filter(name__icontains=search)
    return render(request, 'store/admin/categories.html', {
        'active_nav': 'categories', 'categories': _paged(request, queryset, 15), 'search': search,
    })


@_staff_view('store.add_category')
def category_add(request):
    return _category_form(request)


@_staff_view('store.change_category')
def category_edit(request, pk):
    return _category_form(request, get_object_or_404(Category, pk=pk))


def _category_form(request, instance=None):
    form = CategoryAdminForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        category = form.save()
        _log(request, 'category_saved', category, f'Saved category {category.name}')
        messages.success(request, f'Category “{category.name}” was saved.')
        return redirect('admin_categories')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'categories', 'form': form,
        'page_title': 'Edit category' if instance else 'Add category',
        'cancel_url': 'admin_categories',
    })


@_staff_view('store.delete_category')
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if category.product_set.exists():
        messages.error(request, 'This category still has products. Reassign them before deleting the category.')
    else:
        _log(request, 'category_deleted', category, f'Deleted category {category.name}')
        category.delete()
        messages.success(request, 'Category deleted.')
    return redirect('admin_categories')


@_staff_view('store.view_order')
def orders(request):
    archived_filter = request.GET.get('archived') == '1'
    all_orders = Order.objects.filter(complete=True, archived_at__isnull=not archived_filter)
    counts = {key: all_orders.filter(status=key).count() for key, _ in Order.Status.choices}
    queryset = all_orders.select_related('customer').prefetch_related('orderitem_set').order_by('-date_ordered')
    search = request.GET.get('q', '').strip()
    if search:
        queryset = queryset.filter(Q(customer__name__icontains=search) | Q(customer__phone__icontains=search) | Q(pk__icontains=search))
    status = request.GET.get('status', '')
    if status:
        queryset = queryset.filter(status=status)
    payment_status = request.GET.get('payment', '')
    if payment_status:
        queryset = queryset.filter(payment_status=payment_status)
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    if date_from:
        if parse_date(date_from):
            queryset = queryset.filter(date_ordered__date__gte=date_from)
        else:
            messages.error(request, 'Enter a valid start date.')
    if date_to:
        if parse_date(date_to):
            queryset = queryset.filter(date_ordered__date__lte=date_to)
        else:
            messages.error(request, 'Enter a valid end date.')
    return render(request, 'store/admin/orders.html', {
        'active_nav': 'orders', 'orders': _paged(request, queryset, 15), 'search': search,
        'status_filter': status, 'status_choices': Order.Status.choices, 'status_counts': counts,
        'payment_filter': payment_status, 'payment_choices': Order.PaymentStatus.choices,
        'date_from': date_from, 'date_to': date_to,
        'total_order_count': all_orders.count(),
        'archived_filter': archived_filter,
        'archived_order_count': Order.objects.filter(complete=True, archived_at__isnull=False).count(),
        'status_cards': [{'label': label, 'value': counts[key]} for key, label in Order.Status.choices if key != Order.Status.UNKNOWN],
    })


@_staff_view('store.view_order')
def order_view(request, pk):
    return _order_detail(request, pk, allow_update=False)


@_staff_view('store.view_order')
def order_detail(request, pk):
    return _order_detail(request, pk, allow_update=True)


def _order_detail(request, pk, allow_update):
    if request.method == 'POST' and not request.user.has_perm('store.change_order'):
        raise PermissionDenied
    order = get_object_or_404(Order.objects.select_related('customer').prefetch_related('orderitem_set__product', 'status_history'), pk=pk, complete=True)
    if request.method == 'POST' and (not allow_update or order.archived_at):
        raise PermissionDenied
    form = OrderStatusAdminForm(request.POST or None, order=order)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                order.estimated_delivery_at = form.cleaned_data['estimated_delivery_at']
                order.save(update_fields=['estimated_delivery_at'])
                order.transition_to(
                    form.cleaned_data['status'], changed_by=request.user,
                    note=form.cleaned_data['note'],
                    customer_message=form.cleaned_data['customer_message'],
                )
        except ValidationError as exc:
            form.add_error('status', exc)
        else:
            order.refresh_from_db()
            _log(request, 'order_status_updated', order, f'Updated order #{order.pk}; status is {order.get_status_display()}')
            messages.success(request, f'Order #{order.pk} was updated.')
            return redirect('admin_order_detail', pk=order.pk)
    return render(request, 'store/admin/order_detail_management.html', {
        'active_nav': 'orders', 'order': order, 'items': order.orderitem_set.all(),
        'total': _order_total(order), 'form': form,
        'shipping_address': order.shippingaddress_set.first(),
        'allow_update': allow_update and not order.archived_at,
    })


@_staff_view('store.delete_order')
@require_POST
def order_archive(request, pk):
    order = get_object_or_404(Order, pk=pk, complete=True)
    if order.archived_at is None:
        order.archived_at = timezone.now()
        order.archived_by = request.user
        order.save(update_fields=['archived_at', 'archived_by'])
        _log(request, 'order_archived', order, f'Archived order #{order.pk}')
        messages.success(request, f'Order #{order.pk} was archived. Financial and tracking records were kept.')
    return redirect('admin_orders')


@_staff_view('store.delete_order')
@require_POST
def order_restore(request, pk):
    order = get_object_or_404(Order, pk=pk, complete=True, archived_at__isnull=False)
    order.archived_at = None
    order.archived_by = None
    order.save(update_fields=['archived_at', 'archived_by'])
    _log(request, 'order_restored', order, f'Restored archived order #{order.pk}')
    messages.success(request, f'Order #{order.pk} was restored.')
    return redirect('/admindash/orders/?archived=1')


@_staff_view('store.add_order')
def manual_order(request):
    order_form = ManualOrderForm(request.POST or None)
    item_formset = ManualOrderItemFormSet(request.POST or None, prefix='items')
    if request.method == 'POST' and order_form.is_valid() and item_formset.is_valid():
        quantities = {}
        for item_form in item_formset:
            product = item_form.cleaned_data.get('product')
            quantity = item_form.cleaned_data.get('quantity')
            if product and quantity:
                quantities[product.pk] = quantities.get(product.pk, 0) + quantity
        if not quantities:
            messages.error(request, 'Add at least one product to the manual order.')
        else:
            try:
                with transaction.atomic():
                    order = Order.objects.create(
                        customer=order_form.cleaned_data['customer'], complete=True,
                        status=Order.Status.UNKNOWN, payment_method=Order.PaymentMethod.CASH,
                        payment_status=Order.PaymentStatus.PENDING,
                    )
                    order.transition_to(Order.Status.PENDING, changed_by=request.user, note='Manual order created by staff.')
                    for product_id, quantity in quantities.items():
                        product = Product.objects.select_for_update().get(pk=product_id, is_active=True)
                        if product.stock_quantity < quantity:
                            raise ValidationError(f'Only {product.stock_quantity} {product.name} available in stock.')
                        OrderItem.objects.create(
                            order=order, product=product, product_name=product.name,
                            quantity=quantity, unit_price=product.selling_price,
                        )
            except (ValidationError, Product.DoesNotExist) as exc:
                messages.error(request, '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'A selected product is no longer available.')
            else:
                _log(request, 'manual_order_created', order, f'Created manual order #{order.pk}')
                messages.success(request, f'Manual order #{order.pk} was created.')
                return redirect('admin_order_detail', pk=order.pk)
    return render(request, 'store/admin/manual_order.html', {
        'active_nav': 'orders', 'order_form': order_form,
        'item_formset': item_formset,
    })


@_staff_view('store.view_customer')
def customers(request):
    now = timezone.now()
    queryset = Customer.objects.select_related('user').annotate(
        complete_order_count=Count('order', filter=Q(order__complete=True)),
    ).order_by('name', 'pk')
    search = request.GET.get('q', '').strip()
    if search:
        queryset = queryset.filter(Q(name__icontains=search) | Q(email__icontains=search) | Q(phone__icontains=search))
    status_filter = request.GET.get('status', '')
    if status_filter == 'active':
        queryset = queryset.filter(Q(user__isnull=True) | Q(user__is_active=True))
    elif status_filter == 'inactive':
        queryset = queryset.filter(user__is_active=False)
    customer_page = _paged(request, queryset, 15)
    for customer in customer_page:
        collected_items = OrderItem.objects.filter(
            order__customer=customer, order__complete=True,
        ).filter(
            Q(order__payment_status=Order.PaymentStatus.PAID)
            | Q(order__payment_method=Order.PaymentMethod.CASH, order__status=Order.Status.DELIVERED)
        ).select_related('product')
        customer.total_spent = sum((item.get_total for item in collected_items), Decimal('0.00'))
    return render(request, 'store/admin/customers.html', {
        'active_nav': 'customers', 'customers': customer_page, 'search': search,
        'status_filter': status_filter,
        'customer_total': Customer.objects.count(),
        'customer_active': Customer.objects.filter(Q(user__isnull=True) | Q(user__is_active=True)).count(),
        'customer_inactive': Customer.objects.filter(user__is_active=False).count(),
        'customer_new': Customer.objects.filter(user__date_joined__year=now.year, user__date_joined__month=now.month).count(),
    })


@_staff_view('store.add_customer')
def customer_add(request):
    return _customer_form(request)


@_staff_view('store.change_customer')
def customer_edit(request, pk):
    return _customer_form(request, get_object_or_404(Customer, pk=pk))


@_staff_view('store.change_customer')
@require_POST
def customer_toggle(request, pk):
    customer = get_object_or_404(Customer.objects.select_related('user'), pk=pk)
    if not customer.user:
        messages.error(request, 'This customer has no login account to deactivate.')
        return redirect('admin_customers')
    customer.user.is_active = not customer.user.is_active
    customer.user.save(update_fields=['is_active'])
    action = 'activated' if customer.user.is_active else 'deactivated'
    _log(request, f'customer_{action}', customer, f'{action.title()} customer account {customer.email}')
    messages.success(request, f'Customer account {action}.')
    return redirect('admin_customers')


def _customer_form(request, instance=None):
    form = CustomerAdminForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                customer = form.save()
        except ValueError:
            pass
        else:
            _log(request, 'customer_saved', customer, f'Saved customer {customer.name or customer.email}')
            messages.success(request, f'Customer {customer.name or customer.email} was saved.')
            return redirect('admin_customers')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'customers', 'form': form,
        'page_title': 'Edit customer' if instance else 'Add customer',
        'cancel_url': 'admin_customers',
    })


@_staff_view('store.view_promotionslide')
def banners(request):
    slides = PromotionSlide.objects.order_by('display_order', 'pk')
    return render(request, 'store/admin/banners.html', {'active_nav': 'banners', 'slides': slides})


@_staff_view('store.add_promotionslide')
def banner_add(request):
    return _banner_form(request)


@_staff_view('store.change_promotionslide')
def banner_edit(request, pk):
    return _banner_form(request, get_object_or_404(PromotionSlide, pk=pk))


def _banner_form(request, instance=None):
    form = PromotionSlideAdminForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        slide = form.save()
        _log(request, 'banner_saved', slide, f'Saved homepage banner {slide.eyebrow}')
        messages.success(request, 'Homepage banner was saved.')
        return redirect('admin_banners')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'banners', 'form': form,
        'page_title': 'Edit banner' if instance else 'Add banner', 'cancel_url': 'admin_banners',
    })


@_staff_view('store.delete_promotionslide')
@require_POST
def banner_delete(request, pk):
    slide = get_object_or_404(PromotionSlide, pk=pk)
    _log(request, 'banner_deleted', slide, f'Deleted homepage banner {slide.eyebrow}')
    slide.delete()
    messages.success(request, 'Banner deleted.')
    return redirect('admin_banners')


@_staff_view('store.change_homepagesection')
def homepage_sections(request):
    sections = HomepageSection.objects.all()
    if request.method == 'POST':
        if not request.user.has_perm('store.change_homepagesection'):
            raise PermissionDenied
        for section in sections:
            section.is_enabled = request.POST.get(f'enabled_{section.pk}') == 'on'
            try:
                section.display_order = max(0, int(request.POST.get(f'order_{section.pk}', section.display_order)))
                section.max_products = min(24, max(1, int(request.POST.get(f'limit_{section.pk}', section.max_products))))
            except (TypeError, ValueError):
                messages.error(request, f'Invalid values for {section.title}. No section changes were saved.')
                return redirect('admin_homepage_sections')
        with transaction.atomic():
            for section in sections:
                section.save(update_fields=['is_enabled', 'display_order', 'max_products'])
        AdminActivityLog.objects.create(actor=request.user, action='homepage_sections_updated', object_type='HomepageSection', summary='Updated homepage section visibility, order, or product limits')
        messages.success(request, 'Homepage sections were saved.')
        return redirect('admin_homepage_sections')
    return render(request, 'store/admin/sections.html', {'active_nav': 'sections', 'sections': sections})


@_staff_view('store.view_staffmember')
def staff_members(request):
    return render(request, 'store/admin/staff.html', {
        'active_nav': 'staff', 'staff_members': StaffMember.objects.order_by('display_order', 'full_name'),
    })


@_staff_view('store.add_staffmember')
def staff_add(request):
    return _staff_form(request)


@_staff_view('store.change_staffmember')
def staff_edit(request, pk):
    return _staff_form(request, get_object_or_404(StaffMember, pk=pk))


def _staff_form(request, instance=None):
    form = StaffMemberAdminForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        member = form.save()
        _log(request, 'staff_profile_saved', member, f'Saved public staff profile {member.full_name}')
        messages.success(request, 'Staff profile was saved.')
        return redirect('admin_staff')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'staff', 'form': form,
        'page_title': 'Edit staff member' if instance else 'Add staff member', 'cancel_url': 'admin_staff',
    })


@_staff_view('store.view_order')
def reports(request):
    orders = Order.objects.filter(complete=True).exclude(status=Order.Status.CANCELLED).prefetch_related('orderitem_set__product')
    paid = orders.filter(Q(payment_status=Order.PaymentStatus.PAID) | Q(status=Order.Status.DELIVERED, payment_method=Order.PaymentMethod.CASH))
    revenue = sum((_order_total(order) for order in paid), Decimal('0.00'))
    item_counts = {}
    category_sales = {}
    for item in OrderItem.objects.filter(order__in=paid).select_related('product', 'product__category', 'order'):
        name = item.product_name or (item.product.name if item.product else 'Removed product')
        item_counts[name] = item_counts.get(name, 0) + (item.quantity or 0)
        category_name = item.product.category.name if item.product and item.product.category else 'Uncategorized'
        category_sales[category_name] = category_sales.get(category_name, 0) + item.get_total
    best_sellers = sorted(item_counts.items(), key=lambda pair: (-pair[1], pair[0]))[:10]
    return render(request, 'store/admin/reports.html', {
        'active_nav': 'reports', 'revenue': revenue, 'paid_order_count': paid.count(),
        'best_sellers': best_sellers, 'orders': Order.objects.filter(complete=True).order_by('-date_ordered')[:20],
        'category_sales': sorted(category_sales.items(), key=lambda pair: (-pair[1], pair[0])),
    })


@_staff_view('store.view_adminactivitylog')
def activity_log(request):
    logs = AdminActivityLog.objects.select_related('actor')
    return render(request, 'store/admin/activity.html', {
        'active_nav': 'reports', 'logs': _paged(request, logs, 30),
    })


ADMIN_ROLE_MODELS = {
    'Store Manager': {'*': ('view', 'add', 'change', 'delete')},
    'Product Manager': {
        'product': ('view', 'add', 'change', 'delete'),
        'category': ('view', 'add', 'change', 'delete'),
        'homepagesection': ('view', 'change'), 'promotionslide': ('view', 'add', 'change', 'delete'),
        'productreview': ('view', 'change'),
    },
    'Inventory Manager': {'product': ('view',), 'stockadjustment': ('view',)},
    'Order Manager': {
        'order': ('view', 'add', 'change'), 'orderitem': ('view',),
        'shippingaddress': ('view',), 'customer': ('view',), 'orderstatushistory': ('view',),
    },
    'Customer Support': {
        'customer': ('view', 'change'), 'order': ('view', 'change'),
        'orderitem': ('view',), 'shippingaddress': ('view',), 'orderstatushistory': ('view',),
    },
    'Reports Viewer': {
        'product': ('view',), 'category': ('view',), 'customer': ('view',),
        'order': ('view',), 'orderitem': ('view',), 'stockadjustment': ('view',),
    },
}


def _group_for_role(role):
    group, _ = Group.objects.get_or_create(name=role)
    permissions = []
    model_permissions = ADMIN_ROLE_MODELS[role]
    if '*' in model_permissions:
        permissions = list(Permission.objects.filter(content_type__app_label='store'))
    else:
        for model, actions in model_permissions.items():
            permissions.extend(Permission.objects.filter(
                content_type__app_label='store', content_type__model=model,
                codename__in=[f'{action}_{model}' for action in actions],
            ))
    group.permissions.set(permissions)
    return group


@_staff_view('auth.view_user')
def staff_accounts(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    accounts = User.objects.filter(is_staff=True).prefetch_related('groups').order_by('username')
    return render(request, 'store/admin/accounts.html', {
        'active_nav': 'accounts', 'accounts': accounts,
    })


@_staff_view('auth.add_user')
def staff_account_add(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    form = StaffAccountForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            account = User.objects.create_user(
                username=form.cleaned_data['username'], password=form.cleaned_data['password'],
                first_name=form.cleaned_data['first_name'], last_name=form.cleaned_data['last_name'],
                email=form.cleaned_data['email'], is_staff=True, is_active=form.cleaned_data['is_active'],
            )
            account.groups.set([_group_for_role(form.cleaned_data['role'])])
        _log(request, 'staff_account_created', account, f'Created staff account {account.username} with role {form.cleaned_data["role"]}')
        messages.success(request, f'Staff account {account.username} was created.')
        return redirect('admin_staff_accounts')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'accounts', 'form': form, 'page_title': 'Add Administrator Account',
        'cancel_url': 'admin_staff_accounts',
    })


@_staff_view('auth.change_user')
def staff_account_edit(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    account = get_object_or_404(User, pk=pk, is_staff=True)
    if account.is_superuser:
        raise PermissionDenied
    form = StaffAccountForm(request.POST or None, user=account)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            account.username = form.cleaned_data['username']
            account.first_name = form.cleaned_data['first_name']
            account.last_name = form.cleaned_data['last_name']
            account.email = form.cleaned_data['email']
            account.is_active = form.cleaned_data['is_active']
            account.is_staff = True
            if form.cleaned_data['password']:
                account.set_password(form.cleaned_data['password'])
            account.save()
            account.groups.set([_group_for_role(form.cleaned_data['role'])])
        _log(request, 'staff_account_updated', account, f'Updated staff account {account.username} role to {form.cleaned_data["role"]}')
        messages.success(request, f'Staff account {account.username} was updated.')
        return redirect('admin_staff_accounts')
    return render(request, 'store/admin/form.html', {
        'active_nav': 'accounts', 'form': form, 'page_title': f'Edit Administrator: {account.username}',
        'cancel_url': 'admin_staff_accounts',
    })


@staff_member_required(login_url='admin:login')
def global_search(request):
    if not any(request.user.has_perm(permission) for permission in ('store.view_product', 'store.view_order', 'store.view_customer')):
        raise PermissionDenied
    query = request.GET.get('q', '').strip()
    products_found = Product.objects.none()
    customers_found = Customer.objects.none()
    orders_found = Order.objects.none()
    if query:
        if request.user.has_perm('store.view_product'):
            products_found = Product.objects.filter(Q(name__icontains=query) | Q(description__icontains=query)).select_related('category')[:8]
        if request.user.has_perm('store.view_customer'):
            customers_found = Customer.objects.filter(Q(name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query))[:8]
        if request.user.has_perm('store.view_order'):
            if query.isdigit():
                orders_found = Order.objects.filter(pk=int(query), complete=True).select_related('customer')[:8]
            else:
                orders_found = Order.objects.filter(
                    Q(customer__name__icontains=query) | Q(customer__phone__icontains=query), complete=True,
                ).select_related('customer')[:8]
    return render(request, 'store/admin/search.html', {
        'active_nav': '', 'query': query, 'products': products_found,
        'customers': customers_found, 'orders': orders_found,
    })


@_staff_view('store.view_order')
def export_orders(request):
    import csv
    from django.http import HttpResponse

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="habibmall-orders.csv"'
    writer = csv.writer(response)
    writer.writerow(['Order', 'Customer', 'Phone', 'Date', 'Items', 'Total AFN', 'Payment Method', 'Payment Status', 'Order Status'])
    queryset = Order.objects.filter(complete=True).select_related('customer').prefetch_related('orderitem_set').order_by('-date_ordered')
    for order in queryset:
        writer.writerow([
            order.pk, order.customer.name if order.customer else '', order.customer.phone if order.customer else '',
            timezone.localtime(order.date_ordered).isoformat(), order.get_cart_items,
            f'{_order_total(order):.2f}', order.get_payment_method_display(),
            order.get_payment_status_display(), order.get_status_display(),
        ])
    return response


@_staff_view('store.view_customer')
def export_customers(request):
    import csv
    from django.http import HttpResponse

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="habibmall-customers.csv"'
    writer = csv.writer(response)
    writer.writerow(['Name', 'Email', 'Phone', 'Username', 'Active', 'Registered'])
    for customer in Customer.objects.select_related('user').order_by('name'):
        writer.writerow([
            customer.name, customer.email, customer.phone,
            customer.user.username if customer.user else '',
            customer.user.is_active if customer.user else True,
            customer.user.date_joined.isoformat() if customer.user else '',
        ])
    return response


@_staff_view('store.view_product')
def store_settings(request):
    if not request.user.has_perm('store.change_storesettings'):
        raise PermissionDenied
    instance = StoreSettings.current() or StoreSettings()
    form = StoreSettingsAdminForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        _log(request, 'store_settings_updated', saved, 'Updated store and delivery settings')
        messages.success(request, 'Store settings were saved.')
        return redirect('admin_settings')
    return render(request, 'store/admin/settings.html', {
        'active_nav': 'settings', 'form': form, 'page_title': 'Store Settings',
        'cancel_url': 'admindash',
    })


@_staff_view('store.view_productreview')
def reviews(request):
    queryset = ProductReview.objects.select_related('product', 'customer').order_by('-created_at')
    status = request.GET.get('status', '')
    search = request.GET.get('q', '').strip()
    if status:
        queryset = queryset.filter(status=status)
    if search:
        queryset = queryset.filter(Q(product__name__icontains=search) | Q(customer__name__icontains=search) | Q(content__icontains=search))
    return render(request, 'store/admin/reviews.html', {
        'active_nav': 'reviews', 'reviews': _paged(request, queryset, 15),
        'status_filter': status, 'search': search, 'status_choices': ProductReview.Status.choices,
    })


@_staff_view('store.change_productreview')
@require_POST
def review_update(request, pk):
    review = get_object_or_404(ProductReview, pk=pk)
    action = request.POST.get('action')
    if action == 'delete':
        summary = f'Deleted review #{review.pk} for {review.product.name}'
        _log(request, 'review_deleted', review, summary)
        review.delete()
        messages.success(request, 'Review deleted.')
    elif action in ProductReview.Status.values:
        review.status = action
        review.save(update_fields=['status'])
        _log(request, 'review_moderated', review, f'Set review #{review.pk} to {review.get_status_display()}')
        messages.success(request, f'Review marked {review.get_status_display().lower()}.')
    else:
        messages.error(request, 'Choose a valid review action.')
    return redirect('admin_reviews')

