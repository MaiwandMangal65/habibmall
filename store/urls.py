
from django.urls import path

from . import views
from .views import *

urlpatterns = [
        #Leave as empty string for base url
	path('', views.store, name="store"),
	path('product/<int:product_id>/', views.product_detail, name='product_detail'),
	path('cart/', views.cart, name="cart"),
	path('checkout/', views.checkout, name="checkout"),
	path('checkout/payment-result/', views.hesabpay_result, name="hesabpay_result"),
	path('webhooks/hesabpay/', views.hesabpay_webhook, name="hesabpay_webhook"),
    path('update_item/', views.updateItem, name="update_item"),
    path('process_order/', views.processOrder, name="process_order"),
    path('login/',views.loginUser, name = 'login'),
    path('logout/',views.logoutUser, name='logout'),
    
    path('admindash/',views.adminPanal,name='admindash'),
    path('about/',views.about,name='about'),
    path('view/',views.view,name='view'),
    path('profile/',views.profile,name='profile'),
	path('orders/<int:order_id>/track/', views.track_order, name='track_order'),
    path('customerAdmin/',views.customer,name='customerAdmin'),
    path('orderAdmin/',views.orderAdmin,name='orderAdmin'),
    path('productAdmin/',views.productAdmin,name='productAdmin'),
    path('createCustomer/',views.createCustomer,name='createCustomer'),
    path('updateCustomer/<str:pk>/', views.UpdateCustomer, name='updateCustomer'),

    path('createOrder/',views.createOrder,name='createOrder'),
    path('updateOrder/<str:pk>/', views.upgradeOrder, name='updateOrder'),
    path("register/",
         CustomerRegistrationView.as_view(), name="customerregistration"),
    
    
    


]
