from django import forms
from .models import CustomerAddress, Order, Customer, Product, ProductReview
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
import re


class CheckoutForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["customer", "complete",
                  ]


class CustomerRegistrationForm(forms.ModelForm):
    username = forms.CharField(widget=forms.TextInput(), label='Username')
    password = forms.CharField(widget=forms.PasswordInput(), label='Password')
    confirm_Password = forms.CharField(widget=forms.PasswordInput(), label='Confirm Password')
    email = forms.EmailField(widget=forms.EmailInput(), label='Email Address')

    class Meta:
        model = Customer
        fields = ['name','email','phone','password']

    def clean_username(self):
        uname = self.cleaned_data.get("username")
        if User.objects.filter(username=uname).exists():
            raise forms.ValidationError(
                "Customer with this username already exists.")

        return uname

    def clean_password(self):
        password = self.cleaned_data.get('password', '')
        requirements = (
            (len(password) >= 8, 'Use at least 8 characters.'),
            (bool(re.search(r'[A-Z]', password)), 'Add at least one uppercase letter (A–Z).'),
            (bool(re.search(r'[a-z]', password)), 'Add at least one lowercase letter (a–z).'),
            (bool(re.search(r'\d', password)), 'Add at least one number (0–9).'),
            (bool(re.search(r'[^A-Za-z0-9]', password)), 'Add at least one special character.'),
        )
        for satisfied, message in requirements:
            if not satisfied:
                raise forms.ValidationError(message)

        candidate = User(
            username=self.data.get('username', ''),
            email=self.data.get('email', ''),
            first_name=self.data.get('name', ''),
        )
        try:
            validate_password(password, candidate)
        except forms.ValidationError:
            raise
        return password

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirmation = cleaned.get('confirm_Password')
        if password and confirmation and password != confirmation:
            self.add_error('confirm_Password', 'The passwords do not match. Please try again.')
        return cleaned
    
class ProfileForm(forms.Form):
    username = forms.CharField(max_length=150)
    name = forms.CharField(max_length=200, required=False)
    email = forms.EmailField()
    phone = forms.CharField(max_length=10, required=False)
    profile_image = forms.ImageField(required=False, label='Profile photo')
    remove_profile_image = forms.BooleanField(required=False, label='Remove current photo')

    def __init__(self, *args, user, customer=None, **kwargs):
        self.user = user
        self.customer = customer
        kwargs.setdefault('initial', {
            'username': user.username,
            'name': customer.name if customer else '',
            'email': customer.email if customer else user.email,
            'phone': customer.phone if customer else '',
            'profile_image': customer.profile_image if customer and customer.profile_image else None,
        })
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.exclude(pk=self.user.pk).filter(username=username).exists():
            raise forms.ValidationError('This username is already in use.')
        return username

    def save(self):
        self.user.username = self.cleaned_data['username']
        self.user.email = self.cleaned_data['email']
        self.user.save(update_fields=['username', 'email'])

        customer, _ = Customer.objects.update_or_create(
            user=self.user,
            defaults={
                'name': self.cleaned_data['name'],
                'email': self.cleaned_data['email'],
                'phone': self.cleaned_data['phone'],
            },
        )
        uploaded_image = self.cleaned_data.get('profile_image')
        remove_image = self.cleaned_data.get('remove_profile_image')
        if uploaded_image:
            customer.profile_image = uploaded_image
            customer.save(update_fields=['profile_image'])
        elif remove_image and customer.profile_image:
            customer.profile_image.delete(save=False)
            customer.profile_image = ''
            customer.save(update_fields=['profile_image'])
        self.customer = customer
        return self.user


class CustomerAddressForm(forms.ModelForm):
    class Meta:
        model = CustomerAddress
        exclude = ('customer', 'created_at')
        widgets = {'details': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = "__all__"

class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        exclude = ['status']


class ProductReviewForm(forms.ModelForm):
    class Meta:
        model = ProductReview
        fields = ('rating', 'content')
        widgets = {'content': forms.Textarea(attrs={'rows': 4, 'maxlength': 2000})}
