from django import forms
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.forms import formset_factory

from .models import Category, Customer, Order, Product, ProductReview, PromotionSlide, StaffMember, StoreSettings


class ProductAdminForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = (
            'name', 'category', 'description', 'image', 'price',
            'discount_percentage', 'discount_start', 'discount_end',
            'stock_quantity', 'low_stock_threshold', 'is_new_arrival',
            'is_best_seller', 'is_featured', 'is_trending', 'is_active', 'digital',
        )
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'discount_start': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'discount_end': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }


class CategoryAdminForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ('name', 'image', 'is_active', 'display_order', 'hide_when_empty')


class PromotionSlideAdminForm(forms.ModelForm):
    class Meta:
        model = PromotionSlide
        fields = (
            'eyebrow', 'slug', 'heading', 'heading_highlight', 'description',
            'button_label', 'button_url', 'image', 'image_alt', 'display_order',
            'starts_at', 'ends_at', 'is_active',
        )
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
            'starts_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'ends_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }


class StaffMemberAdminForm(forms.ModelForm):
    class Meta:
        model = StaffMember
        fields = ('full_name', 'photo', 'position', 'display_order', 'is_active')


class CustomerAdminForm(forms.ModelForm):
    email = forms.EmailField()
    username = forms.CharField(max_length=150, required=False, help_text='Optional login account username.')
    password = forms.CharField(widget=forms.PasswordInput, required=False, help_text='Set a password only when creating a login account.')

    class Meta:
        model = Customer
        fields = ('name', 'email', 'phone')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.user_id:
            self.fields['username'].initial = self.instance.user.username

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if username and User.objects.exclude(customer__pk=self.instance.pk).filter(username=username).exists():
            raise forms.ValidationError('That username is already in use.')
        return username

    def save(self, commit=True):
        customer = super().save(commit=False)
        username = self.cleaned_data.get('username', '').strip()
        password = self.cleaned_data.get('password')
        if username:
            if customer.user_id:
                user = customer.user
                user.username = username
                user.email = customer.email
                if password:
                    user.set_password(password)
                user.save()
            else:
                if not password:
                    self.add_error('password', 'Enter a password to create a login account.')
                    raise ValueError('A password is required for a new login account.')
                user = User.objects.create_user(username=username, email=customer.email, password=password)
            customer.user = user
        if commit:
            customer.save()
        return customer

    def clean_password(self):
        password = self.cleaned_data.get('password')
        username = self.cleaned_data.get('username')
        if password and not self.instance.user_id:
            candidate = User(username=username, email=self.cleaned_data.get('email', ''))
            validate_password(password, candidate)
        return password


class OrderStatusAdminForm(forms.Form):
    status = forms.ChoiceField(choices=())
    estimated_delivery_at = forms.DateTimeField(
        required=False,
        label='Estimated delivery date',
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'}),
    )
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}), label='Internal note')
    customer_message = forms.CharField(
        required=False, widget=forms.Textarea(attrs={'rows': 2}),
        label='Customer-visible update',
        help_text='Shown on the customer tracking page. Internal notes stay private.',
    )

    def __init__(self, *args, order, **kwargs):
        self.order = order
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            (value, label) for value, label in Order.Status.choices
            if value != Order.Status.UNKNOWN
        ]
        if not self.is_bound:
            self.initial.setdefault('status', order.status)
            self.initial.setdefault('estimated_delivery_at', order.estimated_delivery_at)

    def clean_status(self):
        status = self.cleaned_data['status']
        try:
            self.order.validate_status_transition(status)
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)
        return status


class StoreSettingsAdminForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = (
            'store_name', 'store_description', 'store_logo', 'favicon',
            'contact_email', 'contact_phone', 'whatsapp_number', 'store_address',
            'facebook_url', 'instagram_url', 'whatsapp_url',
            'delivery_charge', 'free_delivery_threshold', 'cash_on_delivery_enabled',
        )
        widgets = {'store_description': forms.Textarea(attrs={'rows': 3})}


class ProductReviewForm(forms.ModelForm):
    class Meta:
        model = ProductReview
        fields = ('rating', 'content')
        widgets = {'content': forms.Textarea(attrs={'rows': 4, 'maxlength': 2000})}


class ManualOrderForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['customer'].queryset = Customer.objects.order_by('name', 'pk')


class ManualOrderItemForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none(), required=False)
    quantity = forms.IntegerField(min_value=1, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product'].queryset = Product.objects.filter(is_active=True).order_by('name')

    def clean(self):
        cleaned = super().clean()
        product, quantity = cleaned.get('product'), cleaned.get('quantity')
        if bool(product) != bool(quantity):
            raise forms.ValidationError('Choose both a product and quantity, or leave this row empty.')
        if product and quantity and product.stock_quantity < quantity:
            raise forms.ValidationError(f'Only {product.stock_quantity} {product.name} available in stock.')
        return cleaned


ManualOrderItemFormSet = formset_factory(ManualOrderItemForm, extra=4, max_num=20, validate_max=True)


ADMIN_ROLE_NAMES = (
    'Store Manager', 'Product Manager', 'Inventory Manager',
    'Order Manager', 'Customer Support', 'Reports Viewer',
)


class StaffAccountForm(forms.Form):
    username = forms.CharField(max_length=150)
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(required=False)
    role = forms.ChoiceField(choices=[(name, name) for name in ADMIN_ROLE_NAMES])
    is_active = forms.BooleanField(required=False, initial=True)
    password = forms.CharField(widget=forms.PasswordInput, required=False, help_text='Required for a new account. Leave blank when editing to keep the current password.')

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        initial = kwargs.setdefault('initial', {})
        if user:
            group_name = user.groups.first().name if user.groups.exists() else ADMIN_ROLE_NAMES[-1]
            initial.update({
                'username': user.username, 'first_name': user.first_name,
                'last_name': user.last_name, 'email': user.email,
                'role': group_name if group_name in ADMIN_ROLE_NAMES else ADMIN_ROLE_NAMES[-1],
                'is_active': user.is_active,
            })
        super().__init__(*args, **kwargs)

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        users = User.objects.exclude(pk=self.user.pk) if self.user else User.objects.all()
        if users.filter(username=username).exists():
            raise forms.ValidationError('This username is already in use.')
        return username

    def clean(self):
        cleaned = super().clean()
        if not self.user and not cleaned.get('password'):
            self.add_error('password', 'Enter a password for the new staff account.')
        elif cleaned.get('password'):
            candidate = self.user or User(username=cleaned.get('username', ''), email=cleaned.get('email', ''))
            try:
                validate_password(cleaned['password'], candidate)
            except forms.ValidationError as error:
                self.add_error('password', error)
        return cleaned

