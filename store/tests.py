import json
import tempfile
from decimal import Decimal
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test import override_settings
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from .models import Category, Customer, CustomerAddress, HomepageSection, Order, OrderItem, OrderStatusHistory, Product, ProductReview, PromotionSlide, ShippingAddress, StaffMember, StockAdjustment, StoreSettings, WishlistItem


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

    def test_customer_can_create_edit_and_remove_only_their_saved_addresses(self):
        response = self.client.post(reverse('profile_address_add'), {
            'recipient_name': 'Maiwand Mangal', 'phone': '0700000000',
            'province': 'Kabul', 'city': 'Kabul', 'district': 'District 10',
            'street': 'Main Road 12', 'details': 'Blue gate', 'is_default': 'on',
        })
        address = CustomerAddress.objects.get(customer=self.customer)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(address.is_default)

        response = self.client.post(reverse('profile_address_edit', args=[address.pk]), {
            'recipient_name': 'Maiwand Mangal', 'phone': '0700000000',
            'province': 'Kabul', 'city': 'Kabul', 'district': 'District 11',
            'street': 'Updated Road', 'details': '', 'is_default': 'on',
        })
        address.refresh_from_db()
        self.assertEqual(address.street, 'Updated Road')
        self.assertEqual(response.status_code, 302)

        other = Customer.objects.create(name='Other', email='other@example.com', phone='0700000001')
        foreign_address = CustomerAddress.objects.create(
            customer=other, recipient_name='Other', phone='0700000001', province='Herat',
            city='Herat', street='Other Road',
        )
        response = self.client.post(reverse('profile_address_delete', args=[foreign_address.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(CustomerAddress.objects.filter(pk=foreign_address.pk).exists())
        self.client.post(reverse('profile_address_delete', args=[address.pk]))
        self.assertFalse(CustomerAddress.objects.filter(pk=address.pk).exists())

    def test_customer_can_add_and_remove_wishlist_items(self):
        product = Product.objects.create(name='Wishlist headphones', price=20, stock_quantity=2)
        response = self.client.post(reverse('profile_wishlist_add', args=[product.pk]))
        item = WishlistItem.objects.get(customer=self.customer, product=product)
        self.assertEqual(response.status_code, 302)
        self.client.post(reverse('profile_wishlist_remove', args=[item.pk]))
        self.assertFalse(WishlistItem.objects.filter(pk=item.pk).exists())

    def test_profile_photo_upload_is_saved_to_customer(self):
        with tempfile.TemporaryDirectory() as media_directory, override_settings(MEDIA_ROOT=media_directory):
            response = self.client.post('/profile/', {
                'form_type': 'profile', 'username': self.user.username,
                'name': 'Old Name', 'email': 'old@example.com', 'phone': '1234567890',
                'profile_image': make_staff_image('customer-photo.png'),
            })
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.profile_image.name.startswith('customers/'))

    def test_account_logout_posts_and_ends_the_session(self):
        response = self.client.post(reverse('logout'))
        self.assertRedirects(response, reverse('login'))
        self.assertFalse(response.wsgi_request.user.is_authenticated)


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
        product = Product.objects.create(name='Travel Mug', price=120, category=category, stock_quantity=10)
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
            reverse('upgradeOrder', args=[self.order.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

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

        customer_user = User.objects.create_user(username='admin-order-owner', password='secure-pass')
        self.customer.user = customer_user
        self.customer.save(update_fields=['user'])
        self.client.force_login(customer_user)
        tracking = self.client.get(reverse('track_order', args=[self.order.pk]))
        self.assertContains(tracking, 'Confirmed')
        self.assertContains(tracking, history.changed_at.strftime('%Y'))
        self.assertNotContains(tracking, 'Order checked and ready.')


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


class AdminPanelAccessTests(TestCase):
    def test_legacy_admin_dashboard_is_staff_protected_and_renders_for_staff(self):
        response = self.client.get('/admindash/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/admin/login/'))

        staff = User.objects.create_superuser(
            username='dashboard-user',
            email='dashboard@example.com',
            password='secure-admin-pass',
        )
        Customer.objects.create(
            user=staff,
            name='Dashboard Admin',
            email='dashboard@example.com',
            phone='1234567890',
        )
        category = Category.objects.create(name='Panel category')
        Product.objects.create(name='Panel product', price='25.00', category=category, stock_quantity=3)
        Order.objects.create(customer=Customer.objects.get(user=staff), complete=True, status=Order.Status.PENDING)
        self.client.force_login(staff)
        response = self.client.get('/admindash/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Admin Panel')
        self.assertContains(response, 'Recent Orders')
        self.assertContains(response, 'Quick Actions')
        self.assertContains(response, '/admindash/products/')
        self.assertContains(response, '/admindash/inventory/')
        storefront = self.client.get('/')
        self.assertNotContains(storefront, 'Admin Dashboard')

    def test_django_admin_prompts_for_login_and_opens_for_staff(self):
        anonymous_response = self.client.get('/admin/')
        self.assertEqual(anonymous_response.status_code, 302)
        self.assertTrue(anonymous_response['Location'].startswith('/admin/login/'))

        staff = User.objects.create_superuser(
            username='admin-panel-user',
            email='admin-panel@example.com',
            password='secure-admin-pass',
        )
        self.client.force_login(staff)
        response = self.client.get('/admindash/', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request['PATH_INFO'], '/admindash/')
        self.assertContains(response, 'Admin Panel')
        admin_index = self.client.get('/admin/')
        self.assertContains(admin_index, 'Store management')
        self.assertContains(admin_index, 'href="/admindash/"')

    def test_legacy_customer_and_product_admin_pages_require_staff(self):
        for path in ('/customerAdmin/', '/productAdmin/', '/createCustomer/'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/admin/login/'))


class CustomAdminWorkflowTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_superuser(
            username='custom-admin', email='custom-admin@example.com', password='secure-admin-pass',
        )
        self.category = Category.objects.create(name='Admin Test')
        self.product = Product.objects.create(
            name='Admin Product', price='100.00', category=self.category,
            stock_quantity=9, low_stock_threshold=2,
        )
        self.client.force_login(self.staff)

    def test_core_admin_pages_render(self):
        urls = [
            '/admindash/', reverse('admin_products'), reverse('admin_inventory'),
            reverse('admin_categories'), reverse('admin_orders'), reverse('admin_customers'),
            reverse('admin_promotions'), reverse('admin_banners'),
            reverse('admin_homepage_sections'), reverse('admin_staff'),
            reverse('admin_reports'), reverse('admin_reviews'), reverse('admin_settings'),
            reverse('admin_manual_order'), reverse('admin_staff_accounts'),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_product_admin_save_updates_storefront_product(self):
        response = self.client.post(reverse('admin_product_edit', args=[self.product.pk]), {
            'name': 'Updated Admin Product', 'category': self.category.pk,
            'description': 'Updated description', 'price': '125.50',
            'discount_percentage': '10', 'discount_start': '', 'discount_end': '',
            'stock_quantity': '9', 'low_stock_threshold': '2',
            'is_active': 'on', 'is_new_arrival': 'on',
            'save_action': 'save',
        })
        self.assertRedirects(response, reverse('admin_products'))
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, 'Updated Admin Product')
        self.assertEqual(self.product.selling_price, Decimal('112.95'))
        detail = self.client.get(reverse('product_detail', args=[self.product.pk]))
        self.assertContains(detail, 'Updated Admin Product')
        self.assertContains(detail, 'AFN')

    def test_invalid_product_submission_shows_validation_error(self):
        response = self.client.post(reverse('admin_product_edit', args=[self.product.pk]), {
            'name': '', 'category': self.category.pk, 'price': '-5',
            'discount_percentage': '101', 'stock_quantity': '-1',
            'low_stock_threshold': '2',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This field is required.')
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, 'Admin Product')

    def test_inventory_update_records_reason_actor_and_quantities(self):
        response = self.client.post(reverse('admin_inventory_update', args=[self.product.pk]), {
            'stock_quantity': '3', 'low_stock_threshold': '4', 'reason': 'Cycle count correction',
        })
        self.assertRedirects(response, reverse('admin_inventory'))
        self.product.refresh_from_db()
        adjustment = StockAdjustment.objects.get(product=self.product)
        self.assertEqual((self.product.stock_quantity, self.product.low_stock_threshold), (3, 4))
        self.assertEqual((adjustment.previous_quantity, adjustment.new_quantity), (9, 3))
        self.assertEqual(adjustment.changed_by, self.staff)
        self.assertEqual(adjustment.reason, 'Cycle count correction')

    def test_order_status_update_uses_transition_and_tracks_stock(self):
        customer = Customer.objects.create(name='Order Customer', email='order@example.com', phone='123')
        order = Order.objects.create(customer=customer, complete=True, status=Order.Status.PENDING)
        OrderItem.objects.create(order=order, product=self.product, quantity=2, unit_price='100.00')
        response = self.client.post(reverse('admin_order_detail', args=[order.pk]), {
            'status': Order.Status.CONFIRMED, 'note': 'Checked for fulfilment',
        })
        self.assertRedirects(response, reverse('admin_order_detail', args=[order.pk]))
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMED)
        self.assertEqual(self.product.stock_quantity, 7)
        self.assertEqual(order.status_history.get().changed_by, self.staff)

    def test_status_journey_is_persisted_in_admin_dashboard_and_customer_tracking(self):
        customer_user = User.objects.create_user(username='journey-customer', password='secure-pass')
        customer = Customer.objects.create(
            user=customer_user, name='Journey Customer', email='journey@example.com', phone='0700000000',
        )
        order = Order.objects.create(
            customer=customer, complete=True, status=Order.Status.PENDING,
            payment_method=Order.PaymentMethod.CASH, payment_status=Order.PaymentStatus.PENDING,
        )
        OrderItem.objects.create(order=order, product=self.product, quantity=2, unit_price='100.00')
        journey = [
            Order.Status.CONFIRMED, Order.Status.PROCESSING, Order.Status.SHIPPED,
            Order.Status.OUT_FOR_DELIVERY, Order.Status.DELIVERED,
        ]
        for status in journey:
            customer_message = 'Courier update: ' + Order.Status(status).label if status == Order.Status.SHIPPED else ''
            response = self.client.post(reverse('admin_order_detail', args=[order.pk]), {
                'status': status,
                'estimated_delivery_at': '2026-12-30T12:30',
                'note': 'private admin note ' + status,
                'customer_message': customer_message,
            })
            self.assertRedirects(response, reverse('admin_order_detail', args=[order.pk]))
            order.refresh_from_db()
            self.assertEqual(order.status, status)
            self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
            self.assertContains(self.client.get(reverse('admin_orders') + '?status=' + status), Order.Status(status).label)
            self.assertContains(self.client.get('/admindash/'), Order.Status(status).label)

            self.client.force_login(customer_user)
            tracking = self.client.get(reverse('track_order', args=[order.pk]))
            self.assertContains(tracking, Order.Status(status).label)
            self.assertContains(tracking, 'Estimated delivery:')
            self.assertNotContains(tracking, 'private admin note')
            self.assertContains(self.client.get(reverse('profile')), Order.Status(status).label)
            self.assertContains(self.client.get(reverse('profile') + '?tab=orders'), Order.Status(status).label)
            if status == Order.Status.SHIPPED:
                self.assertContains(tracking, customer_message)
            self.client.force_login(self.staff)

        self.assertEqual(order.status_history.count(), len(journey))
        self.assertTrue(all(event.changed_at for event in order.status_history.all()))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 7)

    def test_cancellation_restores_confirmed_inventory_once_and_archive_keeps_order(self):
        customer_user = User.objects.create_user(username='cancel-customer', password='secure-pass')
        customer = Customer.objects.create(user=customer_user, name='Cancel Customer', email='cancel@example.com', phone='123')
        order = Order.objects.create(customer=customer, complete=True, status=Order.Status.PENDING)
        OrderItem.objects.create(order=order, product=self.product, quantity=2, unit_price='100.00')
        self.client.post(reverse('admin_order_detail', args=[order.pk]), {'status': Order.Status.CONFIRMED})
        self.client.post(reverse('admin_order_detail', args=[order.pk]), {'status': Order.Status.CANCELLED})
        self.client.post(reverse('admin_order_detail', args=[order.pk]), {
            'status': Order.Status.CANCELLED, 'note': 'Duplicate cancel request',
        })
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 9)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.client.force_login(customer_user)
        self.assertEqual(self.client.get(reverse('track_order', args=[order.pk])).status_code, 200)

        self.client.force_login(self.staff)
        response = self.client.post(reverse('admin_order_archive', args=[order.pk]))
        self.assertRedirects(response, reverse('admin_orders'))
        order.refresh_from_db()
        self.assertIsNotNone(order.archived_at)
        self.assertEqual(order.archived_by, self.staff)
        self.assertTrue(OrderItem.objects.filter(order=order).exists())
        active_page = self.client.get(reverse('admin_orders')).context['orders']
        archived_page = self.client.get(reverse('admin_orders') + '?archived=1').context['orders']
        self.assertNotIn(order.pk, [listed.pk for listed in active_page])
        self.assertIn(order.pk, [listed.pk for listed in archived_page])
        self.client.post(reverse('admin_order_restore', args=[order.pk]))
        order.refresh_from_db()
        self.assertIsNone(order.archived_at)

    def test_admin_order_list_has_separate_accessible_actions_and_all_status_choices(self):
        customer = Customer.objects.create(name='List Customer', email='list@example.com', phone='123')
        order = Order.objects.create(customer=customer, complete=True, status=Order.Status.PENDING)
        response = self.client.get(reverse('admin_orders'))
        self.assertContains(response, reverse('admin_order_view', args=[order.pk]))
        self.assertContains(response, reverse('admin_order_detail', args=[order.pk]))
        self.assertContains(response, reverse('admin_order_archive', args=[order.pk]))
        self.assertContains(response, 'aria-label="View order {}'.format(order.pk))
        detail = self.client.get(reverse('admin_order_detail', args=[order.pk]))
        for status, label in Order.Status.choices:
            if status != Order.Status.UNKNOWN:
                self.assertContains(detail, f'>{label}</option>')

    def test_manual_order_creates_pending_order_with_snapshotted_prices(self):
        customer = Customer.objects.create(name='Manual Customer', email='manual@example.com', phone='123')
        response = self.client.post(reverse('admin_manual_order'), {
            'customer': customer.pk,
            'items-TOTAL_FORMS': '4', 'items-INITIAL_FORMS': '0',
            'items-MIN_NUM_FORMS': '0', 'items-MAX_NUM_FORMS': '20',
            'items-0-product': self.product.pk, 'items-0-quantity': '2',
            'items-1-product': '', 'items-1-quantity': '',
            'items-2-product': '', 'items-2-quantity': '',
            'items-3-product': '', 'items-3-quantity': '',
        })
        order = Order.objects.get(customer=customer, complete=True)
        self.assertRedirects(response, reverse('admin_order_detail', args=[order.pk]))
        item = OrderItem.objects.get(order=order)
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(item.unit_price, Decimal('100.00'))
        self.assertEqual(self.product.stock_quantity, 9)

    def test_review_requires_delivered_purchase_and_approval_before_display(self):
        customer_user = User.objects.create_user(username='review-user', password='review-pass')
        customer = Customer.objects.create(user=customer_user, name='Review Customer', email='review@example.com', phone='123')
        order = Order.objects.create(customer=customer, complete=True, status=Order.Status.DELIVERED)
        OrderItem.objects.create(order=order, product=self.product, quantity=1, unit_price='100.00')
        self.client.force_login(customer_user)
        response = self.client.post(reverse('submit_product_review', args=[self.product.pk]), {'rating': '5', 'content': 'Good product'})
        self.assertRedirects(response, reverse('product_detail', args=[self.product.pk]))
        review = ProductReview.objects.get(product=self.product)
        self.assertEqual(review.status, ProductReview.Status.PENDING)
        self.client.force_login(self.staff)
        self.client.post(reverse('admin_review_update', args=[review.pk]), {'action': 'approved'})
        response = self.client.get(reverse('product_detail', args=[self.product.pk]))
        self.assertContains(response, 'Good product')

    def test_store_settings_persist_and_update_storefront_contact(self):
        response = self.client.post(reverse('admin_settings'), {
            'store_name': 'HabibMall Test', 'store_description': 'Test store',
            'contact_email': 'new@example.com', 'contact_phone': '0700000000',
            'whatsapp_number': '0700000000', 'store_address': 'Kabul Test Address',
            'facebook_url': '', 'instagram_url': '', 'whatsapp_url': '',
            'delivery_charge': '10', 'free_delivery_threshold': '',
            'cash_on_delivery_enabled': 'on',
        })
        self.assertRedirects(response, reverse('admin_settings'))
        self.assertEqual(StoreSettings.current().store_name, 'HabibMall Test')
        storefront = self.client.get('/')
        self.assertContains(storefront, 'new@example.com')
        self.assertContains(storefront, 'Kabul Test Address')

    def test_superuser_can_create_limited_staff_role_without_superuser_flag(self):
        response = self.client.post(reverse('admin_staff_account_add'), {
            'username': 'inventory-user', 'first_name': 'Inventory', 'last_name': 'Manager',
            'email': 'inventory@example.com', 'role': 'Inventory Manager',
            'is_active': 'on', 'password': 'NotCommonName-2026!Secure',
        })
        self.assertRedirects(response, reverse('admin_staff_accounts'))
        account = User.objects.get(username='inventory-user')
        self.assertTrue(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertTrue(account.has_perm('store.view_product'))
        self.assertFalse(account.has_perm('store.change_product'))
        self.assertTrue(account.has_perm('store.view_stockadjustment'))
        self.client.force_login(account)
        self.assertEqual(self.client.get(reverse('admin_inventory')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin_product_edit', args=[self.product.pk])).status_code, 403)
        dashboard = self.client.get(reverse('admindash'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, 'Inventory Dashboard')
        self.assertNotContains(dashboard, 'Recent Orders')
        update = self.client.post(reverse('admin_inventory_update', args=[self.product.pk]), {
            'stock_quantity': '4', 'low_stock_threshold': '3', 'reason': 'Role test adjustment',
        })
        self.assertRedirects(update, reverse('admin_inventory'))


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
            stock_quantity=20,
            is_new_arrival=True,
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
            stock_quantity=20,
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
            stock_quantity=20,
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

    def test_checkout_uses_owned_saved_address_snapshot(self):
        address = CustomerAddress.objects.create(
            customer=self.customer, recipient_name='Checkout Customer', phone='0700000000',
            province='Kabul', city='Kabul', district='District 3', street='Market Street',
            details='Above pharmacy', is_default=True,
        )
        response = self.client.post('/process_order/', data=json.dumps({
            'payment_method': 'cash', 'shipping': {'address_id': address.pk},
        }), content_type='application/json')
        self.assertEqual(response.status_code, 201)
        saved_shipping = ShippingAddress.objects.get(order=self.order)
        self.assertEqual(saved_shipping.recipient_name, 'Checkout Customer')
        self.assertEqual(saved_shipping.phone, '0700000000')
        self.assertEqual(saved_shipping.address, 'Market Street, District 3, Above pharmacy')

    def test_checkout_rejects_another_customers_saved_address(self):
        other = Customer.objects.create(name='Other', email='other@example.com', phone='0700000001')
        address = CustomerAddress.objects.create(
            customer=other, recipient_name='Other', phone='0700000001', province='Herat',
            city='Herat', street='Other Road',
        )
        response = self.client.post('/process_order/', data=json.dumps({
            'payment_method': 'cash', 'shipping': {'address_id': address.pk},
        }), content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.order.complete)

    def test_delivery_settings_are_shown_and_snapshotted_in_order_total(self):
        StoreSettings.objects.create(
            store_name='Test Store', delivery_charge='30.00',
            free_delivery_threshold='1000.00', cash_on_delivery_enabled=True,
        )
        checkout = self.client.get('/checkout/')
        self.assertEqual(checkout.status_code, 200)
        self.assertEqual(checkout.context['delivery_charge'], Decimal('30.00'))
        self.assertEqual(checkout.context['checkout_total'], Decimal('830.00'))
        response = self.client.post(
            '/process_order/',
            data=json.dumps({
                'payment_method': 'cash',
                'shipping': {'address': 'A', 'city': 'Kabul', 'state': 'Kabul', 'zipcode': '1001'},
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['total'], '830.00')
        self.order.refresh_from_db()
        self.assertEqual(self.order.delivery_charge, Decimal('30.00'))
        self.assertEqual(self.order.get_cart_subtotal, Decimal('800.00'))

    def test_free_delivery_threshold_waives_charge(self):
        StoreSettings.objects.create(
            store_name='Test Store', delivery_charge='30.00',
            free_delivery_threshold='800.00',
        )
        response = self.client.get('/checkout/')
        self.assertEqual(response.context['delivery_charge'], Decimal('0.00'))


    def test_checkout_uses_discounted_price_and_preserves_order_snapshot(self):
        self.product.discount_percentage = Decimal('25.00')
        self.product.save()
        response = self.client.post(
            '/process_order/',
            data=json.dumps({
                'payment_method': 'cash',
                'shipping': {'address': 'A', 'city': 'Kabul', 'state': 'Kabul', 'zipcode': '1001'},
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        item = self.order.orderitem_set.get()
        self.assertEqual(item.unit_price, Decimal('300.00'))
        self.assertEqual(item.get_total, Decimal('600.00'))
        self.product.price = Decimal('500.00')
        self.product.discount_percentage = Decimal('0.00')
        self.product.save()
        item.refresh_from_db()
        self.assertEqual(item.get_total, Decimal('600.00'))

    def test_cash_checkout_rejects_missing_shipping_address_without_finalizing(self):
        response = self.client.post(
            '/process_order/',
            data=json.dumps({'payment_method': 'cash', 'shipping': {}}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        self.assertFalse(self.order.complete)

    def test_checkout_rejects_cart_quantity_above_stock(self):
        self.product.stock_quantity = 1
        self.product.save()
        response = self.client.post(
            '/process_order/',
            data=json.dumps({
                'payment_method': 'cash',
                'shipping': {'address': 'A', 'city': 'Kabul', 'state': 'Kabul', 'zipcode': '1001'},
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 409)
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


class BannerSchedulingTests(TestCase):
    def test_only_active_scheduled_banner_slides_appear_on_storefront(self):
        now = timezone.now()
        PromotionSlide.objects.create(
            slug='currently-active-test', eyebrow='Current', heading='Current banner', button_label='Shop',
        )
        PromotionSlide.objects.create(
            slug='future-test', eyebrow='Future', heading='Future banner', button_label='Shop',
            starts_at=now + timedelta(days=1),
        )
        PromotionSlide.objects.create(
            slug='expired-test', eyebrow='Expired', heading='Expired banner', button_label='Shop',
            ends_at=now - timedelta(days=1),
        )
        response = self.client.get('/')
        self.assertContains(response, 'Current banner')
        self.assertNotContains(response, 'Future banner')
        self.assertNotContains(response, 'Expired banner')


class ProductMerchandisingTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Merch')

    def test_discount_price_and_savings_use_decimal_and_expiry(self):
        product = Product.objects.create(
            name='Promo item', price='100.00', category=self.category,
            discount_percentage='12.50',
        )
        product.refresh_from_db()
        self.assertEqual(product.selling_price, Decimal('87.50'))
        self.assertEqual(product.discount_amount, Decimal('12.50'))
        self.assertTrue(product.discount_is_active)

        product.discount_end = timezone.now() - timedelta(seconds=1)
        product.save()
        self.assertFalse(product.discount_is_active)
        self.assertEqual(product.selling_price, Decimal('100.00'))

    def test_discount_percentage_server_validation(self):
        product = Product(
            name='Invalid discount', price='10.00', category=self.category,
            discount_percentage='100.01',
        )
        with self.assertRaises(ValidationError):
            product.full_clean()

    def test_cart_refuses_quantity_above_stock(self):
        user = User.objects.create_user(username='stock-customer', password='secure-pass')
        Customer.objects.create(user=user, name='Stock Customer', email='stock@example.com', phone='1234567890')
        product = Product.objects.create(name='Limited', price='20.00', category=self.category, stock_quantity=1)
        self.client.force_login(user)
        url = reverse('update_item')
        self.assertEqual(self.client.post(url, json.dumps({'productId': product.pk, 'action': 'add'}), content_type='application/json').status_code, 200)
        response = self.client.post(url, json.dumps({'productId': product.pk, 'action': 'add'}), content_type='application/json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(OrderItem.objects.get(product=product).quantity, 1)

    def test_confirm_deducts_inventory_once_and_cancel_restores_it(self):
        product = Product.objects.create(name='Stocked item', price='20.00', category=self.category, stock_quantity=4)
        order = Order.objects.create()
        item = OrderItem.objects.create(order=order, product=product, product_name=product.name, quantity=2, unit_price='20.00')
        order.transition_to(Order.Status.PENDING)
        order.transition_to(Order.Status.CONFIRMED)
        product.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(product.stock_quantity, 2)
        self.assertTrue(item.stock_deducted)
        order.transition_to(Order.Status.CANCELLED)
        product.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(product.stock_quantity, 4)
        self.assertFalse(item.stock_deducted)

    def test_homepage_sections_are_dynamic_and_view_all_works(self):
        first = Product.objects.create(name='Fresh item', price='30.00', category=self.category, stock_quantity=10, is_new_arrival=True)
        hidden = Product.objects.create(name='Hidden item', price='40.00', category=self.category, stock_quantity=10)
        Product.objects.filter(pk=hidden.pk).update(date_added=timezone.now() - timedelta(days=60))
        HomepageSection.objects.filter(key=HomepageSection.Key.NEW_ARRIVALS).update(is_enabled=True, max_products=1)
        response = self.client.get(reverse('store'))
        self.assertTrue(response.context['homepage_sections'], response.context['homepage_sections'])
        new_arrivals = next(section for section in response.context['homepage_sections'] if section['title'] == 'New Arrivals')
        self.assertEqual([product.name for product in new_arrivals['products']], [first.name])
        self.assertNotIn('All Products', [section['title'] for section in response.context['homepage_sections']])
        self.assertContains(response, 'Browse All Products')
        self.assertContains(response, '?view=all')
        home_html = response.content.decode()
        self.assertLess(home_html.index('Browse All Products'), home_html.index('<footer class="site-footer'))
        self.assertLess(home_html.rindex('Browse All Products'), home_html.index('<footer class="site-footer'))
        self.assertEqual(new_arrivals['view_all_url'], f"{reverse('store')}?section={HomepageSection.Key.NEW_ARRIVALS}&view=all")
        self.assertContains(response, first.name)
        self.assertNotContains(response, hidden.name)
        full_catalog = self.client.get(reverse('store'), {'view': 'all'})
        self.assertContains(full_catalog, first.name)
        self.assertContains(full_catalog, hidden.name)
        collection = self.client.get(reverse('store'), {'section': HomepageSection.Key.NEW_ARRIVALS, 'view': 'all'})
        self.assertContains(collection, first.name)
        self.assertNotContains(collection, 'Hidden item')

    def test_admin_has_promotional_controls_and_stock_filters(self):
        admin_user = User.objects.create_superuser(username='merch-admin', password='secure-pass', email='admin@example.com')
        self.client.force_login(admin_user)
        response = self.client.get('/admin/store/product/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'stock_availability')
        self.assertContains(response, 'discount_status')
        self.assertContains(response, 'Add product')

    def test_all_products_catalogue_shows_unpromoted_out_of_stock_products(self):
        product = Product.objects.create(name='No promotion', price='10.00', category=self.category, stock_quantity=0)
        available = Product.objects.create(name='Available item', price='12.00', category=self.category, stock_quantity=4)
        promoted = Product.objects.create(name='Featured catalog item', price='15.00', category=self.category, stock_quantity=2, is_featured=True)
        response = self.client.get(reverse('store'), {'view': 'all'})
        self.assertEqual({item.pk for item in response.context['collection_products']}, {product.pk, available.pk, promoted.pk})
        self.assertContains(response, 'Out of Stock')
        self.assertContains(response, 'disabled aria-disabled="true"')
        self.assertContains(response, 'Add to Cart')

    def test_all_products_catalogue_pagination_keeps_the_full_catalog_accessible(self):
        products = [
            Product.objects.create(name=f'Catalog item {index}', price='10.00', category=self.category, stock_quantity=1)
            for index in range(13)
        ]
        first_page = self.client.get(reverse('store'), {'view': 'all'})
        self.assertEqual(first_page.context['collection_page'].paginator.count, 13)
        self.assertEqual(len(first_page.context['collection_products']), 12)
        self.assertNotContains(first_page, 'Browse All Products')
        second_page = self.client.get(reverse('store'), {'view': 'all', 'page': 2})
        self.assertEqual([item.pk for item in second_page.context['collection_products']], [products[0].pk])

    def test_category_carousel_can_hide_empty_categories_and_admin_shows_product_count(self):
        empty = Category.objects.create(name='Empty merch', hide_when_empty=True)
        populated = Category.objects.create(name='Populated merch', hide_when_empty=True)
        Product.objects.create(name='Category item', price='10.00', category=populated, stock_quantity=1)
        response = self.client.get(reverse('store'))
        carousel_categories = list(response.context['categories'])
        self.assertNotIn(empty, carousel_categories)
        self.assertIn(populated, carousel_categories)

        admin_user = User.objects.create_superuser(username='category-count-admin', password='secure-pass', email='count@example.com')
        self.client.force_login(admin_user)
        admin_response = self.client.get('/admin/store/category/')
        self.assertContains(admin_response, 'Active products')
        self.assertContains(admin_response, 'Populated merch')
        self.assertContains(admin_response, '1')

    def test_product_admin_allows_inline_inventory_edits(self):
        from .admin import ProductAdmin
        self.assertIn('stock_quantity', ProductAdmin.list_editable)
        self.assertIn('low_stock_threshold', ProductAdmin.list_editable)
        promotion_fields = ProductAdmin.fieldsets[4][1]['fields']
        self.assertEqual(set(promotion_fields), {'is_new_arrival', 'is_best_seller', 'is_featured', 'is_trending'})

    def test_section_activation_and_display_order_drive_promotional_homepage(self):
        from .models import HomepageSection
        HomepageSection.objects.update(is_enabled=False)
        featured = HomepageSection.objects.get(key=HomepageSection.Key.FEATURED)
        best = HomepageSection.objects.get(key=HomepageSection.Key.BEST_SELLERS)
        featured.is_enabled = True
        featured.display_order = 1
        featured.save()
        best.is_enabled = True
        best.display_order = 2
        best.save()
        Product.objects.create(name='Featured one', price='10.00', category=self.category, is_featured=True, stock_quantity=2)
        Product.objects.create(name='Best one', price='11.00', category=self.category, is_best_seller=True, stock_quantity=2)
        response = self.client.get(reverse('store'))
        titles = [section['title'] for section in response.context['homepage_sections']]
        self.assertEqual(titles, ['Featured Products', 'Best Sellers'])
