from django import forms
from .models import CustomerAddress, Order, Customer, Product, ProductReview
from django.contrib.auth.models import User


class CheckoutForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["customer", "complete",
                  ]


class CustomerRegistrationForm(forms.ModelForm):
    username = forms.CharField(widget=forms.TextInput())
    password = forms.CharField(widget=forms.PasswordInput())
    confirm_Password = forms.CharField(widget=forms.PasswordInput())
    email = forms.CharField(widget=forms.EmailInput())

    class Meta:
        model = Customer
        fields = ['name','email','phone','password']

    def clean_username(self):
        uname = self.cleaned_data.get("username")
        if User.objects.filter(username=uname).exists():
            raise forms.ValidationError(
                "Customer with this username already exists.")

        return uname
    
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
