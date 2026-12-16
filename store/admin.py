from django.contrib import admin
from django import forms
from django.core.exceptions import ValidationError

# Register your models here.
from .models import *
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'display_order', 'image', 'is_active']
    list_editable = ['display_order', 'is_active']
    list_filter = ['is_active']
    search_fields = ['name']
class CustomerAdmin(admin.ModelAdmin):
    list_display = ['id','name','email','phone']
    search_fields = Customer.SearchableField
class ProductAdmin(admin.ModelAdmin):
    list_display = ['id','name','price','digital','category']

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
    fields = ('previous_status', 'new_status', 'changed_at', 'changed_by', 'note')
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
        'customer', 'complete', 'status', 'status_note', 'payment_method',
        'payment_status', 'transaction_id', 'gateway_session_id', 'date_ordered',
    )

    def save_model(self, request, obj, form, change):
        target_status = obj.status
        note = form.cleaned_data.get('status_note', '').strip()
        if change:
            current_status = Order.objects.get(pk=obj.pk).status
            obj.status = current_status
            super().save_model(request, obj, form, change)
            if target_status != current_status or note:
                obj.transition_to(target_status, changed_by=request.user, note=note)
            return

        super().save_model(request, obj, form, change)
        if target_status != Order.Status.UNKNOWN or note:
            OrderStatusHistory.objects.create(
                order=obj,
                previous_status=Order.Status.UNKNOWN,
                new_status=target_status,
                changed_by=request.user,
                note=note,
            )
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ['id','product','order','quantity','date_added']
class ShippingAddressAdmin(admin.ModelAdmin):
    list_display = ['customer','order','address','city','state']


admin.site.register(Customer,CustomerAdmin)
admin.site.register(Product,ProductAdmin)
admin.site.register(Order,OrderAdmin)
admin.site.register(OrderItem,OrderItemAdmin)
admin.site.register(ShippingAddress,ShippingAddressAdmin)
admin.site.register(Category,CategoryAdmin)
admin.site.register(StaffMember,StaffMemberAdmin)
