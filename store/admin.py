from django.contrib import admin
from django.contrib import messages
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import F, Q
from django.db.models import Count
from django.utils import timezone

# Register your models here.
from .models import *


class PromotionSlideAdmin(admin.ModelAdmin):
    list_display = ['eyebrow', 'heading', 'button_label', 'display_order', 'is_active', 'image']
    list_editable = ['display_order', 'is_active']
    list_filter = ['is_active']
    search_fields = ['eyebrow', 'heading', 'button_label']
    prepopulated_fields = {'slug': ('eyebrow',)}
    ordering = ['display_order', 'pk']
    fields = ['eyebrow', 'slug', 'heading', 'heading_highlight', 'description', 'button_label', 'button_url', 'image', 'image_alt', 'display_order', 'starts_at', 'ends_at', 'is_active']


class CategoryAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'active_product_count', 'display_order', 'hide_when_empty', 'image', 'is_active']
    list_editable = ['display_order', 'hide_when_empty', 'is_active']
    list_filter = ['is_active']
    search_fields = ['name']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            active_product_total=Count('product', filter=Q(product__is_active=True)),
        )

    @admin.display(description='Active products', ordering='active_product_total')
    def active_product_count(self, obj):
        return obj.active_product_total
class CustomerAdmin(admin.ModelAdmin):
    list_display = ['id','name','email','phone']
    search_fields = Customer.SearchableField


class ProductPromotionFilter(admin.SimpleListFilter):
    title = 'promotion status'
    parameter_name = 'promotion_status'

    def lookups(self, request, model_admin):
        return (
            ('new', 'New arrival'),
            ('best', 'Best seller'),
            ('featured', 'Featured'),
            ('trending', 'Trending'),
        )

    def queryset(self, request, queryset):
        fields = {
            'new': 'is_new_arrival',
            'best': 'is_best_seller',
            'featured': 'is_featured',
            'trending': 'is_trending',
        }
        field = fields.get(self.value())
        return queryset.filter(**{field: True}) if field else queryset


class ProductDiscountFilter(admin.SimpleListFilter):
    title = 'discount status'
    parameter_name = 'discount_status'

    def lookups(self, request, model_admin):
        return (
            ('active', 'Active'),
            ('upcoming', 'Upcoming'),
            ('expired', 'Expired'),
            ('none', 'No discount'),
        )

    def queryset(self, request, queryset):
        now = timezone.now()
        percent_set = Q(discount_percentage__gt=0)
        if self.value() == 'active':
            return queryset.filter(
                percent_set,
                Q(discount_start__isnull=True) | Q(discount_start__lte=now),
                Q(discount_end__isnull=True) | Q(discount_end__gt=now),
                is_active=True,
            )
        if self.value() == 'upcoming':
            return queryset.filter(percent_set, discount_start__gt=now)
        if self.value() == 'expired':
            return queryset.filter(percent_set, discount_end__lte=now)
        if self.value() == 'none':
            return queryset.filter(discount_percentage=0)
        return queryset


class ProductStockFilter(admin.SimpleListFilter):
    title = 'stock availability'
    parameter_name = 'stock_availability'

    def lookups(self, request, model_admin):
        return (
            ('in_stock', 'In stock'),
            ('low_stock', 'Low stock'),
            ('out_of_stock', 'Out of stock'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'in_stock':
            return queryset.filter(stock_quantity__gt=F('low_stock_threshold'))
        if self.value() == 'low_stock':
            return queryset.filter(stock_quantity__gt=0, stock_quantity__lte=F('low_stock_threshold'))
        if self.value() == 'out_of_stock':
            return queryset.filter(stock_quantity=0)
        return queryset


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'category', 'original_price_display', 'discount_percentage',
        'selling_price_display', 'stock_quantity', 'low_stock_threshold', 'promotion_status_display',
        'availability_display', 'is_active',
    ]
    list_editable = ['stock_quantity', 'low_stock_threshold']
    list_filter = [
        'category', ProductPromotionFilter, ProductDiscountFilter,
        ProductStockFilter, 'is_active',
    ]
    search_fields = ['name', 'description', 'category__name']
    readonly_fields = ['date_added', 'updated_at']
    fieldsets = (
        ('Basic Information', {'fields': ('name', 'category', 'description', 'digital')}),
        ('Product Images', {'fields': ('image',)}),
        ('Pricing and Discounts', {'fields': ('price', 'discount_percentage', 'discount_start', 'discount_end')}),
        ('Inventory Management', {'fields': ('stock_quantity', 'low_stock_threshold')}),
        ('Product Promotions', {'fields': ('is_new_arrival', 'is_best_seller', 'is_featured', 'is_trending')}),
        ('Product Visibility', {'fields': ('is_active', 'date_added', 'updated_at')}),
    )
    actions = [
        'mark_new_arrivals', 'clear_new_arrivals',
        'mark_best_sellers', 'clear_best_sellers',
        'mark_featured_products', 'clear_featured_products',
        'mark_trending_products', 'clear_trending_products',
    ]

    @admin.display(description='Original price', ordering='price')
    def original_price_display(self, obj):
        return f'AFN {obj.original_price:.2f}'

    @admin.display(description='Selling price')
    def selling_price_display(self, obj):
        return f'AFN {obj.selling_price:.2f}'

    @admin.display(description='Promotions')
    def promotion_status_display(self, obj):
        labels = []
        for field, label in (
            ('is_new_arrival', 'New'),
            ('is_best_seller', 'Best seller'),
            ('is_featured', 'Featured'),
            ('is_trending', 'Trending'),
        ):
            if getattr(obj, field):
                labels.append(label)
        return ', '.join(labels) or '—'

    @admin.display(description='Availability')
    def availability_display(self, obj):
        return obj.stock_label

    @admin.action(description='Assign New Arrival status')
    def mark_new_arrivals(self, request, queryset):
        queryset.update(is_new_arrival=True)

    @admin.action(description='Remove New Arrival status')
    def clear_new_arrivals(self, request, queryset):
        queryset.update(is_new_arrival=False)

    @admin.action(description='Assign Best Seller status')
    def mark_best_sellers(self, request, queryset):
        queryset.update(is_best_seller=True)

    @admin.action(description='Remove Best Seller status')
    def clear_best_sellers(self, request, queryset):
        queryset.update(is_best_seller=False)

    @admin.action(description='Assign Featured Product status')
    def mark_featured_products(self, request, queryset):
        queryset.update(is_featured=True)

    @admin.action(description='Remove Featured Product status')
    def clear_featured_products(self, request, queryset):
        queryset.update(is_featured=False)

    @admin.action(description='Assign Trending Product status')
    def mark_trending_products(self, request, queryset):
        queryset.update(is_trending=True)

    @admin.action(description='Remove Trending Product status')
    def clear_trending_products(self, request, queryset):
        queryset.update(is_trending=False)


@admin.register(HomepageSection)
class HomepageSectionAdmin(admin.ModelAdmin):
    list_display = ['title', 'key', 'is_enabled', 'display_order', 'max_products']
    list_editable = ['is_enabled', 'display_order', 'max_products']
    list_filter = ['is_enabled']
    search_fields = ['title', 'subtitle']
    ordering = ['display_order', 'pk']

class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ['full_name','position','display_order','is_active']
    list_editable = ['display_order','is_active']
    list_filter = ['is_active']
    search_fields = ['full_name','position']
    ordering = ['display_order','full_name']


class OrderAdminForm(forms.ModelForm):
    status_note = forms.CharField(
        label='Internal note',
        required=False,
        widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Visible to staff only.',
    )
    customer_message = forms.CharField(
        label='Customer-visible update', required=False,
        widget=forms.Textarea(attrs={'rows': 2}),
        help_text='Shown on the customer order tracking page.',
    )

    class Meta:
        model = Order
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['transaction_id'].required = False

    def clean(self):
        cleaned_data = super().clean()
        target = cleaned_data.get('status')
        if target is None:
            return cleaned_data

        if self.instance.pk:
            current = Order.objects.get(pk=self.instance.pk).status
        else:
            current = Order.Status.UNKNOWN
        candidate = Order(status=current)
        try:
            candidate.validate_status_transition(target)
        except ValidationError as exc:
            self.add_error('status', exc)
        return cleaned_data


class OrderStatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    fields = ('previous_status', 'new_status', 'changed_at', 'changed_by', 'note', 'customer_message')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    list_display = ['id','customer','complete','status','payment_method','payment_status','date_ordered','transaction_id']
    list_editable = ['payment_status']
    list_filter = ['status','payment_method','payment_status','complete']
    search_fields = ['id', 'customer__name', 'customer__email', 'customer__user__username', 'transaction_id']
    date_hierarchy = 'date_ordered'
    readonly_fields = ['date_ordered']
    inlines = [OrderStatusHistoryInline]
    fields = (
        'customer', 'complete', 'status', 'status_note', 'customer_message', 'estimated_delivery_at', 'payment_method',
        'payment_status', 'transaction_id', 'gateway_session_id', 'date_ordered',
    )

    def save_model(self, request, obj, form, change):
        target_status = obj.status
        note = form.cleaned_data.get('status_note', '').strip()
        customer_message = form.cleaned_data.get('customer_message', '').strip()
        if change:
            current_status = Order.objects.get(pk=obj.pk).status
            obj.status = current_status
            super().save_model(request, obj, form, change)
            if target_status != current_status or note or customer_message:
                try:
                    obj.transition_to(
                        target_status, changed_by=request.user, note=note,
                        customer_message=customer_message,
                    )
                except ValidationError as exc:
                    messages.error(request, '; '.join(exc.messages))
            return

        super().save_model(request, obj, form, change)
        if target_status != Order.Status.UNKNOWN or note or customer_message:
            OrderStatusHistory.objects.create(
                order=obj,
                previous_status=Order.Status.UNKNOWN,
                new_status=target_status,
                changed_by=request.user,
                note=note,
                customer_message=customer_message,
            )
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ['id','product','order','quantity','date_added']
class ShippingAddressAdmin(admin.ModelAdmin):
    list_display = ['customer','order','address','city','state']


admin.site.register(Customer,CustomerAdmin)
admin.site.register(Order,OrderAdmin)
admin.site.register(OrderItem,OrderItemAdmin)
admin.site.register(ShippingAddress,ShippingAddressAdmin)
admin.site.register(Category,CategoryAdmin)
admin.site.register(StaffMember,StaffMemberAdmin)
admin.site.register(PromotionSlide, PromotionSlideAdmin)
admin.site.register(StockAdjustment)
admin.site.register(ProductReview)
admin.site.register(StoreSettings)
admin.site.register(AdminActivityLog)
admin.site.site_header = 'HabibMall administration'
admin.site.site_title = 'HabibMall admin'
admin.site.index_title = 'Store management'
admin.site.site_url = '/admindash/'
