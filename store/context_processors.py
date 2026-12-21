from django.db.models import F

from .models import Order, Product, StoreSettings


def admin_notifications(request):
    settings = StoreSettings.current()
    if not getattr(request, 'user', None) or not request.user.is_authenticated or not request.user.is_staff:
        return {'store_settings': settings}
    can_view_orders = request.user.has_perm('store.view_order')
    can_view_products = request.user.has_perm('store.view_product')
    new_orders = Order.objects.filter(complete=True, status=Order.Status.PENDING).count() if can_view_orders else 0
    low_stock = Product.objects.filter(
        is_active=True, stock_quantity__gt=0, stock_quantity__lte=F('low_stock_threshold'),
    ).count() if can_view_products else 0
    out_of_stock = Product.objects.filter(is_active=True, stock_quantity=0).count() if can_view_products else 0
    return {
        'admin_notification_count': new_orders + low_stock + out_of_stock,
        'admin_new_order_count': new_orders,
        'admin_low_stock_count': low_stock,
        'store_settings': settings,
    }
