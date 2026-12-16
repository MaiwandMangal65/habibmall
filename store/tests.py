import json
import tempfile
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test import override_settings
from django.contrib.auth.models import User
from django.urls import reverse

from .models import Category, Customer, Order, OrderItem, OrderStatusHistory, Product, ShippingAddress, StaffMember


def make_staff_image(filename='staff-photo.png'):
    image = Image.new('RGB', (8, 8), color=(72, 136, 150))
    image_data = BytesIO()
    image.save(image_data, format='PNG')
    return SimpleUploadedFile(filename, image_data.getvalue(), content_type='image/png')


class ProfileViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='customer',
            email='old@example.com',
            password='secure-pass',
        )
        self.customer = Customer.objects.create(
            user=self.user,
            name='Old Name',
            email='old@example.com',
            phone='1234567890',
        )
        self.client.force_login(self.user)

    def test_profile_shows_order_history_without_exposing_password_hash(self):
        category = Category.objects.create(name='Books')
        product = Product.objects.create(
            name='Project Source Code',
            price=25,
            category=category,
        )
        completed_orders = [
            Order.objects.create(
                customer=self.customer,
                complete=True,
                status=Order.Status.PENDING,
                payment_method=Order.PaymentMethod.CASH,
                payment_status=Order.PaymentStatus.PENDING,
            ),
            Order.objects.create(
                customer=self.customer,
                complete=True,
                status=Order.Status.DELIVERED,
                payment_method=Order.PaymentMethod.HESABPAY,
                payment_status=Order.PaymentStatus.PAID,
            ),
        ]
        OrderItem.objects.create(
            order=completed_orders[0],
            product=product,
            quantity=2,
        )
        Order.objects.create(customer=self.customer, complete=False)

        response = self.client.get('/profile/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'Order #{completed_orders[0].id}')
        self.assertContains(response, f'Order #{completed_orders[1].id}')
        self.assertContains(response, 'Project Source Code')
        self.assertContains(response, 'Cash on delivery')
        self.assertContains(response, 'HesabPay')
        self.assertContains(response, 'Delivered')
        self.assertContains(response, reverse('track_order', args=[completed_orders[0].pk]))
        self.assertContains(response, 'Payment status:')
        self.assertNotContains(response, self.user.password)
        self.assertNotContains(response, 'No completed orders yet')

    def test_profile_post_updates_user_and_customer_details(self):
        response = self.client.post('/profile/', {
            'form_type': 'profile',
            'username': 'new-customer',
            'name': 'New Name',
            'email': 'new@example.com',
            'phone': '0987654321',
        })

        self.assertRedirects(response, '/profile/')
        self.user.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(self.user.username, 'new-customer')
        self.assertEqual(self.user.email, 'new@example.com')
        self.assertEqual(self.customer.name, 'New Name')
        self.assertEqual(self.customer.email, 'new@example.com')
        self.assertEqual(self.customer.phone, '0987654321')

    def test_password_change_updates_password_and_keeps_user_logged_in(self):
        response = self.client.post('/profile/', {
            'form_type': 'password',
            'old_password': 'secure-pass',
            'new_password1': 'a-different-secure-password-2026',
            'new_password2': 'a-different-secure-password-2026',
        })

        self.assertRedirects(response, '/profile/')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('a-different-secure-password-2026'))
        self.assertEqual(self.client.get('/profile/').status_code, 200)

    def test_password_change_rejects_incorrect_current_password(self):
        response = self.client.post('/profile/', {
            'form_type': 'password',
            'old_password': 'incorrect-password',
            'new_password1': 'a-different-secure-password-2026',
            'new_password2': 'a-different-secure-password-2026',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your old password was entered incorrectly.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('secure-pass'))


class OrderTrackingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='tracking-user', password='secure-pass')
        self.customer = Customer.objects.create(
            user=self.user,
            name='Tracking Customer',
            email='tracking@example.com',
            phone='1234567890',
        )
        category = Category.objects.create(name='Tracking')
        product = Product.objects.create(name='Travel Mug', price=120, category=category)
        self.order = Order.objects.create(
            customer=self.customer,
            complete=True,
            status=Order.Status.PENDING,
            payment_method=Order.PaymentMethod.CASH,
            payment_status=Order.PaymentStatus.PENDING,
        )
        OrderItem.objects.create(order=self.order, product=product, quantity=2, unit_price='120.00')
        ShippingAddress.objects.create(
            customer=self.customer,
            order=self.order,
            address='House 24',
            city='Kabul',
            state='Kabul',
            zipcode='1001',
        )
        self.client.force_login(self.user)

    def test_customer_tracking_page_shows_order_details_without_staff_notes(self):
        staff_user = User.objects.create_user(username='tracking-staff', is_staff=True)
        event = self.order.transition_to(
            Order.Status.CONFIRMED,
            changed_by=staff_user,
            note='Internal packing note; never show to the customer.',
        )

        response = self.client.get(reverse('track_order', args=[self.order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Order #{}'.format(self.order.pk))
        self.assertContains(response, 'Confirmed')
        self.assertContains(response, 'Travel Mug')
        self.assertContains(response, 'AFN 240.00')
        self.assertContains(response, 'Cash on delivery')
        self.assertContains(response, 'House 24')
        self.assertContains(response, event.changed_at.strftime('%Y'))
        self.assertNotContains(response, 'Internal packing note')
        self.assertNotContains(response, 'Delivery estimate:')

    def test_customer_cannot_view_another_customers_order(self):
        other_user = User.objects.create_user(username='other-customer', password='secure-pass')
        other_customer = Customer.objects.create(
            user=other_user,
            name='Other Customer',
            email='other@example.com',
            phone='9876543210',
        )
        other_order = Order.objects.create(customer=other_customer, complete=True)

        response = self.client.get(reverse('track_order', args=[other_order.pk]))

        self.assertEqual(response.status_code, 404)

    def test_cancelled_order_shows_cancelled_state_and_last_completed_step(self):
        event = self.order.transition_to(Order.Status.CANCELLED, note='Customer requested cancellation.')

        response = self.client.get(reverse('track_order', args=[self.order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This order was cancelled.')
        self.assertContains(response, event.changed_at.strftime('%Y'))
        self.assertTrue(response.context['timeline'][0]['done'])
        self.assertNotContains(response, 'Customer requested cancellation.')

    def test_invalid_and_direct_status_changes_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.order.transition_to(Order.Status.PROCESSING)

        self.order.status = Order.Status.PROCESSING
        with self.assertRaises(ValidationError):
            self.order.save()

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)
        self.assertFalse(OrderStatusHistory.objects.filter(order=self.order).exists())


class OrderStaffManagementTests(TestCase):
    def setUp(self):
        self.customer_user = User.objects.create_user(username='order-owner', password='secure-pass')
        self.customer = Customer.objects.create(
            user=self.customer_user,
            name='Order Owner',
            email='owner@example.com',
            phone='1234567890',
        )
        self.order = Order.objects.create(
            customer=self.customer,
            complete=True,
            status=Order.Status.PENDING,
            payment_method=Order.PaymentMethod.CASH,
            payment_status=Order.PaymentStatus.PENDING,
        )

    def test_custom_order_management_endpoints_require_staff(self):
        self.client.force_login(self.customer_user)
        urls = [
            reverse('orderAdmin'),
            reverse('createOrder'),
            reverse('updateOrder', args=[self.order.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_admin_status_change_records_staff_actor_and_internal_note(self):
        staff_user = User.objects.create_superuser(
            username='order-admin',
            email='admin@example.com',
            password='secure-pass',
        )
        self.client.force_login(staff_user)

        response = self.client.post(
            reverse('admin:store_order_change', args=[self.order.pk]),
            {
                'customer': self.customer.pk,
                'complete': 'on',
                'status': Order.Status.CONFIRMED,
                'status_note': 'Order checked and ready.',
                'payment_method': Order.PaymentMethod.CASH,
                'payment_status': Order.PaymentStatus.PENDING,
                'transaction_id': '',
                'gateway_session_id': '',
                'status_history-TOTAL_FORMS': '0',
                'status_history-INITIAL_FORMS': '0',
                'status_history-MIN_NUM_FORMS': '0',
                'status_history-MAX_NUM_FORMS': '1000',
                '_save': 'Save',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        history = OrderStatusHistory.objects.get(order=self.order)
        self.assertEqual(self.order.status, Order.Status.CONFIRMED)
        self.assertEqual(history.changed_by, staff_user)
        self.assertEqual(history.note, 'Order checked and ready.')


class AboutPageTests(TestCase):
    def test_about_page_shows_services_and_an_empty_team_state(self):
        response = self.client.get(reverse('about'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Browse products')
        self.assertContains(response, 'Cash payment')
        self.assertContains(response, 'Delivery service')
        self.assertContains(response, 'Staff profiles will appear here once they are added.')
        self.assertNotContains(response, 'Amina Rahimi')
        self.assertNotContains(response, 'Illustrative avatar')
        self.assertNotContains(response, 'bxl-facebook')
        self.assertNotContains(response, 'bxl-twitter')
        self.assertNotContains(response, 'bxl-whatsapp')

    def test_about_page_lists_active_staff_in_admin_display_order(self):
        later_staff = StaffMember.objects.create(
            full_name='Test Staff Later',
            position='Store Associate',
            display_order=20,
        )
        first_staff = StaffMember.objects.create(
            full_name='Test Staff First',
            position='Customer Support',
            display_order=10,
        )
        StaffMember.objects.create(
            full_name='Inactive Test Staff',
            position='Former Associate',
            is_active=False,
        )

        response = self.client.get(reverse('about'))
        response_text = response.content.decode()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, first_staff.full_name)
        self.assertContains(response, first_staff.position)
        self.assertContains(response, later_staff.full_name)
        self.assertContains(response, 'No photo available')
        self.assertNotContains(response, 'Inactive Test Staff')
        self.assertLess(response_text.index(first_staff.full_name), response_text.index(later_staff.full_name))


class StaffAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username='staff-admin',
            email='admin@example.com',
            password='secure-admin-pass',
        )
        self.client.force_login(self.admin_user)
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

    def test_admin_can_add_edit_activate_deactivate_and_delete_staff(self):
        add_url = reverse('admin:store_staffmember_add')
        response = self.client.post(add_url, {
            'full_name': 'Test Staff Member',
            'position': 'Store Associate',
            'display_order': '10',
            'is_active': 'on',
            'photo': make_staff_image(),
            '_save': 'Save',
        })

        self.assertEqual(response.status_code, 302)
        staff_member = StaffMember.objects.get(full_name='Test Staff Member')
        self.assertTrue(staff_member.is_active)
        self.assertTrue(staff_member.photo.storage.exists(staff_member.photo.name))

        about_response = self.client.get(reverse('about'))
        self.assertContains(about_response, staff_member.full_name)
        self.assertContains(about_response, staff_member.position)
        self.assertContains(about_response, staff_member.photo.url)

        change_url = reverse('admin:store_staffmember_change', args=[staff_member.pk])
        response = self.client.post(change_url, {
            'full_name': 'Updated Test Staff',
            'position': 'Customer Care Lead',
            'display_order': '2',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)

        staff_member.refresh_from_db()
        self.assertEqual(staff_member.full_name, 'Updated Test Staff')
        self.assertEqual(staff_member.position, 'Customer Care Lead')
        self.assertEqual(staff_member.display_order, 2)
        self.assertFalse(staff_member.is_active)
        self.assertTrue(staff_member.photo.storage.exists(staff_member.photo.name))
        self.assertNotContains(self.client.get(reverse('about')), 'Updated Test Staff')

        response = self.client.post(change_url, {
            'full_name': 'Updated Test Staff',
            'position': 'Customer Care Lead',
            'display_order': '2',
            'is_active': 'on',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        staff_member.refresh_from_db()
        self.assertTrue(staff_member.is_active)
        self.assertContains(self.client.get(reverse('about')), 'Updated Test Staff')

        delete_url = reverse('admin:store_staffmember_delete', args=[staff_member.pk])
        response = self.client.post(delete_url, {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(StaffMember.objects.filter(pk=staff_member.pk).exists())

    def test_admin_rejects_non_image_and_disallowed_file_extensions(self):
        add_url = reverse('admin:store_staffmember_add')
        invalid_uploads = [
            SimpleUploadedFile('not-an-image.png', b'not an image', content_type='image/png'),
            make_staff_image('staff-photo.txt'),
        ]

        for upload in invalid_uploads:
            response = self.client.post(add_url, {
                'full_name': 'Invalid Test Staff',
                'position': 'Test Position',
                'display_order': '0',
                'is_active': 'on',
                'photo': upload,
                '_save': 'Save',
            })
            self.assertEqual(response.status_code, 200)
            self.assertFalse(StaffMember.objects.exists())


class StoreFooterTests(TestCase):
    def test_store_footer_has_updated_contact_and_no_social_links(self):
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'habibmall@gmail.com')
        self.assertContains(response, '24 House, 2nd Square, Arzan Qemat, Kabul, Afghanistan')
        self.assertContains(response, 'Create an account')
        self.assertNotContains(response, 'email@gmail.com')
        self.assertNotContains(response, 'Facebook')
        self.assertNotContains(response, 'Twitter')
        self.assertNotContains(response, 'Whatsapp')


class CategoryCarouselTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

    def test_homepage_renders_active_database_categories_images_and_controls(self):
        uploaded_category = Category.objects.create(
            name='Test Upload',
            image=make_staff_image('shoes.png'),
        )
        Category.objects.create(name='No image')
        Category.objects.create(name='Hidden category', is_active=False)

        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Browse product categories')
        self.assertContains(response, 'Shoes')
        self.assertContains(response, 'Drinks')
        self.assertContains(response, uploaded_category.image.url)
        self.assertContains(response, 'category-carousel-placeholder')
        self.assertNotContains(response, 'Hidden category')
        self.assertContains(response, 'data-category-previous')
        self.assertContains(response, 'data-category-next')
        self.assertContains(response, 'category_carousel.js')
        self.assertContains(response, '/?q=Shoes')

    def test_category_link_filters_to_exact_active_category(self):
        shoes = Category.objects.get(name='Shoes')
        womens_shoes = Category.objects.get(name="Women's Shoes")
        inactive = Category.objects.create(name='Hidden', is_active=False)
        Product.objects.create(name='Everyday Shoes', price=100, category=shoes)
        Product.objects.create(name='Women Sneakers', price=150, category=womens_shoes)
        Product.objects.create(name='Hidden Product', price=20, category=inactive)

        response = self.client.get('/', {'q': shoes.name})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Everyday Shoes')
        self.assertNotContains(response, 'Women Sneakers')
        self.assertNotContains(response, 'Hidden Product')

    def test_previous_beverages_query_still_filters_the_renamed_category(self):
        drinks = Category.objects.get(name='Drinks')
        Product.objects.create(name='Orange Juice', price=50, category=drinks)

        response = self.client.get('/', {'q': 'beverages'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Orange Juice')

    def test_admin_can_upload_and_replace_a_category_image(self):
        admin_user = User.objects.create_superuser(
            username='category-admin',
            email='category-admin@example.com',
            password='secure-admin-pass',
        )
        self.client.force_login(admin_user)
        add_url = reverse('admin:store_category_add')
        response = self.client.post(add_url, {
            'name': 'Admin Upload',
            'display_order': '0',
            'image': make_staff_image('toys.png'),
            'is_active': 'on',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get(name='Admin Upload')
        self.assertEqual(category.image.name, 'categories/toys.png')

        response = self.client.post(
            reverse('admin:store_category_change', args=[category.pk]),
            {
                'name': 'Admin Upload',
                'display_order': '0',
                'image': make_staff_image('toys-updated.png'),
                'is_active': 'on',
                '_save': 'Save',
            },
        )

        self.assertEqual(response.status_code, 302)
        category.refresh_from_db()
        self.assertEqual(category.image.name, 'categories/toys-updated.png')


class StoreProductPriceTests(TestCase):
    def test_product_price_uses_clear_afn_label_and_two_decimals(self):
        category = Category.objects.create(name='Audio')
        Product.objects.create(
            name='Headphones',
            price=400,
            category=category,
        )

        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'AFN')
        self.assertContains(response, '400.00')
        self.assertNotContains(response, 'Af-400.0')

    def test_cart_prices_show_afn_label_without_hyphen(self):
        user = User.objects.create_user(username='cart-customer', password='secure-pass')
        customer = Customer.objects.create(
            user=user,
            name='Cart Customer',
            email='cart@example.com',
            phone='1234567890',
        )
        category = Category.objects.create(name='Audio')
        product = Product.objects.create(
            name='Headphones',
            price=400,
            category=category,
        )
        order = Order.objects.create(customer=customer, complete=False)
        OrderItem.objects.create(order=order, product=product, quantity=2)
        self.client.force_login(user)

        response = self.client.get('/cart/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'AFN')
        self.assertContains(response, '400.00')
        self.assertContains(response, '800.00')
        self.assertNotContains(response, 'Af-')


class CheckoutOrderTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='checkout-customer',
            email='checkout@example.com',
            password='secure-pass',
        )
        self.customer = Customer.objects.create(
            user=self.user,
            name='Checkout Customer',
            email='checkout@example.com',
            phone='1234567890',
        )
        category = Category.objects.create(name='Audio')
        self.product = Product.objects.create(
            name='Headphones',
            price=400,
            category=category,
        )
        self.order = Order.objects.create(customer=self.customer, complete=False)
        OrderItem.objects.create(order=self.order, product=self.product, quantity=2)
        self.client.force_login(self.user)

    def test_checkout_renders_cash_confirmation_and_hides_unconfigured_gateway(self):
        response = self.client.get('/checkout/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Place order — Cash on delivery')
        self.assertContains(response, 'HesabPay online payment is not configured')
        self.assertNotContains(response, 'PayPal')
        self.assertContains(response, 'csrfmiddlewaretoken')

    def test_cash_checkout_creates_pending_order_and_shipping_address(self):
        response = self.client.post(
            '/process_order/',
            data=json.dumps({
                'payment_method': 'cash',
                'shipping': {
                    'address': '24 House',
                    'city': 'Kabul',
                    'state': 'Kabul',
                    'zipcode': '1001',
                },
            }),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['order_id'], self.order.id)
        self.assertEqual(response.json()['total'], '800.00')
        self.order.refresh_from_db()
        self.assertTrue(self.order.complete)
        self.assertEqual(self.order.status, Order.Status.PENDING)
        self.assertEqual(self.order.payment_method, Order.PaymentMethod.CASH)
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PENDING)
        self.assertTrue(OrderStatusHistory.objects.filter(
            order=self.order,
            previous_status=Order.Status.UNKNOWN,
            new_status=Order.Status.PENDING,
        ).exists())
        item = self.order.orderitem_set.get()
        self.assertEqual(item.product_name, 'Headphones')
        self.assertEqual(str(item.unit_price), '400.00')
        self.assertTrue(
            ShippingAddress.objects.filter(order=self.order, city='Kabul').exists()
        )

    def test_cash_checkout_rejects_missing_shipping_address_without_finalizing(self):
        response = self.client.post(
            '/process_order/',
            data=json.dumps({'payment_method': 'cash', 'shipping': {}}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        self.assertFalse(self.order.complete)

    @override_settings(
        HESABPAY_API_KEY='test-key',
        HESABPAY_API_URL='https://api-sandbox.hesab.com',
        HESABPAY_ACCOUNT_NUMBER='123456789',
    )
    @patch('store.views._hesabpay_api_request')
    def test_hesabpay_checkout_creates_session_and_redirects(self, api_request):
        api_request.return_value = {
            'success': True,
            'status_code': 10,
            'session_id': 'sandbox-session-id',
            'url': 'https://checkout.hesab.com/session/sandbox-session-id',
        }

        response = self.client.post(
            '/process_order/',
            data=json.dumps({
                'payment_method': 'hesabpay',
                'shipping': {
                    'address': '24 House',
                    'city': 'Kabul',
                    'state': 'Kabul',
                    'zipcode': '1001',
                },
            }),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()['checkout_url'],
            'https://checkout.hesab.com/session/sandbox-session-id',
        )
        sent_payload = api_request.call_args.args[2]
        self.assertEqual(sent_payload['user_id'], f'habib-order-{self.order.id}')
        self.assertEqual(sent_payload['items'][0]['price'], 800.0)
        self.order.refresh_from_db()
        self.assertTrue(self.order.complete)
        self.assertEqual(self.order.payment_method, Order.PaymentMethod.HESABPAY)
        self.assertEqual(self.order.gateway_session_id, 'sandbox-session-id')

    @override_settings(
        HESABPAY_API_KEY='test-key',
        HESABPAY_API_URL='https://api-sandbox.hesab.com',
        HESABPAY_ACCOUNT_NUMBER='123456789',
    )
    @patch('store.views._hesabpay_api_request')
    def test_verified_hesabpay_webhook_records_payment_once(self, api_request):
        self.order.complete = True
        self.order.payment_method = Order.PaymentMethod.HESABPAY
        self.order.payment_status = Order.PaymentStatus.PENDING
        self.order.gateway_session_id = 'sandbox-session-id'
        self.order.save()
        item = self.order.orderitem_set.get()
        item.product_name = 'Headphones'
        item.unit_price = '400.00'
        item.save()
        payload = {
            'success': True,
            'status_code': 10,
            'transaction_id': 'hesab-transaction-123',
            'user_id': f'habib-order-{self.order.id}',
            'session_id': 'sandbox-session-id',
            'amount': 800,
            'signature': 'verified-signature',
            'timestamp': '1707719607',
        }
        api_request.side_effect = [
            {'success': True},
            {
                'success': True,
                'data': {
                    'hesab_transaction_id': 'hesab-transaction-123',
                    'to_account_number': '123456789',
                    'status': 1,
                    'amount': 800,
                },
            },
            {'success': True},
        ]

        response = self.client.post(
            '/webhooks/hesabpay/',
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PAID)
        self.assertEqual(self.order.status, Order.Status.CONFIRMED)
        self.assertEqual(self.order.transaction_id, 'hesab-transaction-123')
        self.assertEqual(
            list(self.order.status_history.values_list('new_status', flat=True)),
            [Order.Status.PENDING, Order.Status.CONFIRMED],
        )

        duplicate_response = self.client.post(
            '/webhooks/hesabpay/',
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(duplicate_response.status_code, 200)
        self.assertEqual(api_request.call_count, 3)
