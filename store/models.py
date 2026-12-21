from decimal import Decimal, ROUND_HALF_UP
from django.db import models, transaction
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator, MaxValueValidator
from django.db.models import F, Q
from django.utils import timezone

# Create your models here.

class Customer(models.Model):
	user = models.OneToOneField(User, null=True, blank=True, on_delete=models.SET_NULL)
	name = models.CharField(max_length=200, null=True)
	email = models.CharField(max_length=200)
	phone = models.CharField(max_length=10)
	profile_image = models.ImageField(
		upload_to='customers/', blank=True, max_length=255,
		validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp'])],
	)
	SearchableField = ['name']

	def __str__(self):
		return str(self.name)
	
	def register(self):
		self.save()
	# 
class Category(models.Model):
    name = models.CharField(max_length=20)
    display_order = models.PositiveIntegerField(default=0)
    hide_when_empty = models.BooleanField(
        default=False,
        help_text='Hide this category from the homepage carousel when it has no active products.',
    )
    image = models.ImageField(
        upload_to='categories/',
        blank=True,
        max_length=255,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp'])],
    )
    is_active = models.BooleanField(default=True)

    @staticmethod
    def get_all_categories():
        return Category.objects.all()


    def __str__(self):
        return self.name


class PromotionSlide(models.Model):
	slug = models.SlugField(max_length=100, unique=True)
	eyebrow = models.CharField(max_length=80, help_text='Short label above the heading, such as “Special offers”.')
	heading = models.CharField(max_length=180)
	heading_highlight = models.CharField(
		max_length=100,
		blank=True,
		help_text='Optional exact phrase in the heading to highlight in gold.',
	)
	description = models.CharField(
		max_length=240,
		blank=True,
		help_text='A short supporting sentence displayed below the heading.',
	)
	button_label = models.CharField(max_length=40)
	button_url = models.CharField(
		max_length=500,
		default='/',
		blank=True,
		help_text='Use a relative path such as /?q=technology or a full external URL.',
	)
	image = models.ImageField(
		upload_to='promotions/',
		blank=True,
		max_length=255,
		validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp'])],
	)
	image_alt = models.CharField(max_length=200, blank=True)
	display_order = models.PositiveIntegerField(default=0)
	is_active = models.BooleanField(default=True)
	starts_at = models.DateTimeField(null=True, blank=True)
	ends_at = models.DateTimeField(null=True, blank=True)

	class Meta:
		ordering = ('display_order', 'pk')
		verbose_name = 'promotion slide'
		verbose_name_plural = 'promotion slides'

	def __str__(self):
		return self.eyebrow

	def clean(self):
		super().clean()
		if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
			raise ValidationError({'ends_at': 'The banner end time must be after its start time.'})

	@property
	def is_currently_active(self):
		now = timezone.now()
		return self.is_active and (self.starts_at is None or self.starts_at <= now) and (self.ends_at is None or self.ends_at > now)

class Product(models.Model):
	name = models.CharField(max_length=200)
	price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
	digital = models.BooleanField(default=False,null=True, blank=True)
	image = models.ImageField(null=True, blank=True)
	description = models.TextField(null=True)
	date_added = models.DateTimeField(auto_now_add=True, null=True, blank=True)
	updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)
	is_new_arrival = models.BooleanField(default=False)
	is_best_seller = models.BooleanField(default=False)
	is_featured = models.BooleanField(default=False)
	is_trending = models.BooleanField(default=False)
	discount_percentage = models.DecimalField(
		max_digits=5,
		decimal_places=2,
		default=Decimal('0.00'),
		validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
	)
	discount_start = models.DateTimeField(null=True, blank=True)
	discount_end = models.DateTimeField(null=True, blank=True)
	stock_quantity = models.PositiveIntegerField(default=0)
	low_stock_threshold = models.PositiveIntegerField(default=5)
	is_active = models.BooleanField(default=True)
	category = models.ForeignKey(Category, on_delete=models.CASCADE, null=True)

	class Meta:
		constraints = [
			models.CheckConstraint(check=Q(price__gte=0), name='product_price_nonnegative'),
			models.CheckConstraint(check=Q(discount_percentage__gte=0, discount_percentage__lte=100), name='product_discount_range'),
			models.CheckConstraint(check=Q(stock_quantity__gte=0), name='product_stock_nonnegative'),
			models.CheckConstraint(check=Q(low_stock_threshold__gte=0), name='product_low_stock_threshold_nonnegative'),
		]

	def __str__(self):
		return self.name

	def clean(self):
		super().clean()
		if self.discount_start and self.discount_end and self.discount_end <= self.discount_start:
			raise ValidationError({'discount_end': 'The discount end must be after its start.'})

	@property
	def original_price(self):
		return Decimal(str(self.price)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

	def active_discount_percentage(self, at=None):
		if not self.is_active:
			return Decimal('0.00')
		percentage = self.discount_percentage or Decimal('0.00')
		if percentage <= 0:
			return Decimal('0.00')
		at = at or timezone.now()
		if self.discount_start and at < self.discount_start:
			return Decimal('0.00')
		if self.discount_end and at >= self.discount_end:
			return Decimal('0.00')
		return percentage

	@property
	def discount_is_active(self):
		return self.active_discount_percentage() > 0

	@property
	def discount_amount(self):
		percentage = self.active_discount_percentage()
		return (self.original_price * percentage / Decimal('100')).quantize(
			Decimal('0.01'), rounding=ROUND_HALF_UP,
		)

	@property
	def selling_price(self):
		return (self.original_price - self.discount_amount).quantize(
			Decimal('0.01'), rounding=ROUND_HALF_UP,
		)

	@property
	def stock_status(self):
		if self.stock_quantity <= 0:
			return 'out_of_stock'
		if self.stock_quantity <= self.low_stock_threshold:
			return 'low_stock'
		return 'in_stock'

	@property
	def stock_label(self):
		if not self.is_active:
			return 'Unavailable'
		if self.stock_status == 'out_of_stock':
			return 'Out of Stock'
		if self.stock_status == 'low_stock':
			return f'Only {self.stock_quantity} Left'
		return 'In Stock'

	@property
	def is_available(self):
		return self.is_active and self.stock_quantity > 0
	@property
	def imageURL(self):
		try:
			url = self.image.url
		except:
			url = ''
		return url
	# 


class HomepageSection(models.Model):
	class Key(models.TextChoices):
		NEW_ARRIVALS = 'new_arrivals', 'New Arrivals'
		BEST_SELLERS = 'best_sellers', 'Best Sellers'
		SPECIAL_OFFERS = 'special_offers', 'Special Offers'
		FEATURED = 'featured_products', 'Featured Products'
		TRENDING = 'trending_products', 'Trending Products'
		LIMITED_STOCK = 'limited_stock', 'Limited Stock'

	key = models.SlugField(max_length=40, choices=Key.choices, unique=True)
	title = models.CharField(max_length=80)
	subtitle = models.CharField(max_length=180, blank=True)
	is_enabled = models.BooleanField(default=True)
	display_order = models.PositiveSmallIntegerField(default=0)
	max_products = models.PositiveSmallIntegerField(
		default=8,
		validators=[MinValueValidator(1), MaxValueValidator(24)],
	)

	class Meta:
		ordering = ('display_order', 'pk')
		verbose_name = 'homepage product section'
		verbose_name_plural = 'homepage product sections'

	def __str__(self):
		return self.title
	

class StaffMember(models.Model):
	full_name = models.CharField(max_length=200)
	photo = models.ImageField(
		upload_to='staff/',
		blank=True,
		max_length=255,
		validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp'])],
	)
	position = models.CharField(max_length=120)
	display_order = models.PositiveIntegerField(default=0)
	is_active = models.BooleanField(default=True)

	class Meta:
		ordering = ('display_order', 'full_name')
		verbose_name = 'staff member'
		verbose_name_plural = 'staff members'

	def __str__(self):
		return self.full_name


class Order(models.Model):
	class Status(models.TextChoices):
		UNKNOWN = 'unknown', 'Status not recorded'
		PENDING = 'pending', 'Pending'
		CONFIRMED = 'confirmed', 'Confirmed'
		PROCESSING = 'processing', 'Processing'
		SHIPPED = 'shipped', 'Shipped'
		OUT_FOR_DELIVERY = 'out_for_delivery', 'Out for delivery'
		DELIVERED = 'delivered', 'Delivered'
		CANCELLED = 'cancelled', 'Cancelled'

	class PaymentMethod(models.TextChoices):
		UNKNOWN = 'unknown', 'Not recorded'
		CASH = 'cash', 'Cash on delivery'
		HESABPAY = 'hesabpay', 'HesabPay'

	class PaymentStatus(models.TextChoices):
		UNKNOWN = 'unknown', 'Not recorded'
		PENDING = 'pending', 'Pending'
		PAID = 'paid', 'Received'
		FAILED = 'failed', 'Failed'

	customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True)
	date_ordered = models.DateTimeField(auto_now_add=True)
	complete = models.BooleanField(default=False)
	transaction_id = models.CharField(max_length=100, null=True)
	status = models.CharField(max_length=16, choices=Status.choices, default=Status.UNKNOWN)
	estimated_delivery_at = models.DateTimeField(null=True, blank=True)
	archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
	archived_by = models.ForeignKey(
		User, null=True, blank=True, on_delete=models.SET_NULL, related_name='archived_orders',
	)
	payment_method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.UNKNOWN)
	payment_status = models.CharField(max_length=16, choices=PaymentStatus.choices, default=PaymentStatus.UNKNOWN)
	gateway_session_id = models.CharField(max_length=64, blank=True)
	delivery_charge = models.DecimalField(
		max_digits=8, decimal_places=2, default=Decimal('0.00'),
		validators=[MinValueValidator(Decimal('0'))],
	)

	def __str__(self):
		return str(self.id)

	STATUS_TRANSITIONS = {
		Status.UNKNOWN: {Status.PENDING, Status.CANCELLED},
		Status.PENDING: {Status.CONFIRMED, Status.CANCELLED},
		Status.CONFIRMED: {Status.PROCESSING, Status.CANCELLED},
		Status.PROCESSING: {Status.SHIPPED, Status.CANCELLED},
		Status.SHIPPED: {Status.OUT_FOR_DELIVERY},
		Status.OUT_FOR_DELIVERY: {Status.DELIVERED},
		Status.DELIVERED: set(),
		Status.CANCELLED: set(),
	}

	def validate_status_transition(self, new_status):
		try:
			new_status = self.Status(new_status)
		except ValueError:
			raise ValidationError({'status': 'Select a valid order status.'})
		if new_status == self.status:
			return
		if new_status not in self.STATUS_TRANSITIONS.get(self.status, set()):
			raise ValidationError({
				'status': f"An order cannot move from {self.get_status_display()} to {new_status.label}."
			})

	def transition_to(self, new_status, changed_by=None, note='', customer_message=''):
		"""Apply a valid status change and keep its audit event in the same transaction."""
		if self.pk is None:
			raise ValidationError('Save the order before changing its status.')
		with transaction.atomic():
			order = type(self).objects.select_for_update().get(pk=self.pk)
			order.validate_status_transition(new_status)
			previous_status = order.status
			note = (note or '').strip()
			customer_message = (customer_message or '').strip()
			if previous_status == new_status and not note and not customer_message:
				self.status = order.status
				return None
			if new_status == self.Status.CONFIRMED and previous_status != self.Status.CONFIRMED:
				order._deduct_inventory()
			elif new_status == self.Status.CANCELLED and previous_status != self.Status.CANCELLED:
				order._restore_inventory()
			type(self).objects.filter(pk=order.pk).update(status=new_status)
			history = OrderStatusHistory.objects.create(
				order=order,
				previous_status=previous_status,
				new_status=new_status,
				changed_by=changed_by,
				note=note,
				customer_message=customer_message,
			)
		self.status = new_status
		return history

	def _deduct_inventory(self):
		items = list(
			OrderItem.objects.select_for_update()
			.filter(order_id=self.pk)
			.select_related('product')
			.order_by('pk')
		)
		for item in items:
			if item.stock_deducted:
				continue
			if item.product is None or not item.product.is_active or (item.quantity or 0) <= 0:
				name = item.product_name or 'A product in this order'
				raise ValidationError({'status': f'{name} is unavailable and cannot be confirmed.'})
			updated = Product.objects.filter(
				pk=item.product_id,
				is_active=True,
				stock_quantity__gte=item.quantity,
			).update(stock_quantity=F('stock_quantity') - item.quantity)
			if updated != 1:
				raise ValidationError({
					'status': f'Not enough stock to confirm {item.product_name or item.product.name}.'
				})
			OrderItem.objects.filter(pk=item.pk, stock_deducted=False).update(stock_deducted=True)

	def _restore_inventory(self):
		items = list(
			OrderItem.objects.select_for_update()
			.filter(order_id=self.pk, stock_deducted=True)
			.select_related('product')
			.order_by('pk')
		)
		for item in items:
			if item.product_id and item.quantity and item.quantity > 0:
				Product.objects.filter(pk=item.product_id).update(
					stock_quantity=F('stock_quantity') + item.quantity,
				)
			OrderItem.objects.filter(pk=item.pk, stock_deducted=True).update(stock_deducted=False)

	def save(self, *args, **kwargs):
		if not self._state.adding:
			stored_status = type(self).objects.filter(pk=self.pk).values_list('status', flat=True).first()
			if stored_status is not None and stored_status != self.status:
				raise ValidationError({
					'status': 'Use transition_to() to change an order status and record its history.'
				})
		return super().save(*args, **kwargs)
	

	@property
	def shipping(self):
		shipping = False
		orderitems = self.orderitem_set.all()
		for i in orderitems:
			if i.product and i.product.digital is False:
				shipping = True
		return shipping
	
	@property
	def get_cart_subtotal(self):
		orderitems = self.orderitem_set.all()
		return sum((item.get_total for item in orderitems), Decimal('0.00'))

	@property
	def get_cart_total(self):
		return self.get_cart_subtotal + (self.delivery_charge or Decimal('0.00'))

	@property
	def get_cart_items(self):
		orderitems = self.orderitem_set.all()
		total = sum([item.quantity or 0 for item in orderitems])
		return total 

	@property
	def has_complete_price_history(self):
		return all(item.has_price for item in self.orderitem_set.all())


class OrderStatusHistory(models.Model):
	order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='status_history')
	previous_status = models.CharField(max_length=16, choices=Order.Status.choices)
	new_status = models.CharField(max_length=16, choices=Order.Status.choices)
	changed_at = models.DateTimeField(auto_now_add=True)
	changed_by = models.ForeignKey(
		User,
		null=True,
		blank=True,
		on_delete=models.SET_NULL,
		related_name='order_status_changes',
	)
	note = models.TextField(blank=True)
	customer_message = models.TextField(blank=True)

	class Meta:
		ordering = ('changed_at', 'pk')
		verbose_name = 'order status history'
		verbose_name_plural = 'order status history'

	def __str__(self):
		return f'Order #{self.order_id}: {self.previous_status} to {self.new_status}'

class OrderItem(models.Model):
	product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
	order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True)
	quantity = models.IntegerField(default=0, null=True, blank=True)
	date_added = models.DateTimeField(auto_now_add=True)
	product_name = models.CharField(max_length=200, blank=True)
	unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
	stock_deducted = models.BooleanField(default=False)

	@property
	def has_price(self):
		return self.unit_price is not None or self.product is not None

	@property
	def get_total(self):
		quantity = self.quantity or 0
		if self.unit_price is not None:
			return self.unit_price * quantity
		if self.product is None:
			return Decimal('0.00')
		return self.product.selling_price * quantity
	
	
class ShippingAddress(models.Model):
	customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True)
	order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True)
	recipient_name = models.CharField(max_length=120, blank=True)
	phone = models.CharField(max_length=30, blank=True)
	address = models.CharField(max_length=200, null=False)
	city = models.CharField(max_length=200, null=False)
	state = models.CharField(max_length=200, null=False)
	zipcode = models.CharField(max_length=200, null=False)
	district = models.CharField(max_length=100, blank=True)
	date_added = models.DateTimeField(auto_now_add=True)

	def __str__(self):
		return self.address


class CustomerAddress(models.Model):
	customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='saved_addresses')
	recipient_name = models.CharField(max_length=120)
	phone = models.CharField(max_length=30)
	province = models.CharField(max_length=100)
	city = models.CharField(max_length=100)
	district = models.CharField(max_length=100, blank=True)
	street = models.CharField(max_length=200)
	details = models.CharField(max_length=200, blank=True)
	is_default = models.BooleanField(default=False)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('-is_default', '-created_at', '-pk')

	def __str__(self):
		return f'{self.recipient_name} — {self.city}, {self.province}'

	def save(self, *args, **kwargs):
		with transaction.atomic():
			if self.is_default:
				type(self).objects.filter(customer_id=self.customer_id, is_default=True).exclude(pk=self.pk).update(is_default=False)
			elif not type(self).objects.filter(customer_id=self.customer_id, is_default=True).exclude(pk=self.pk).exists():
				self.is_default = True
			return super().save(*args, **kwargs)


class WishlistItem(models.Model):
	customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='wishlist_items')
	product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='wishlisted_by')
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('-created_at', '-pk')
		constraints = [models.UniqueConstraint(fields=('customer', 'product'), name='unique_customer_wishlist_product')]

	def __str__(self):
		return f'{self.customer} — {self.product}'


class StockAdjustment(models.Model):
	product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_adjustments')
	previous_quantity = models.PositiveIntegerField()
	new_quantity = models.PositiveIntegerField()
	reason = models.CharField(max_length=240)
	changed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('-created_at', '-pk')

	@property
	def change_amount(self):
		return self.new_quantity - self.previous_quantity

	def __str__(self):
		return f'{self.product.name}: {self.previous_quantity} → {self.new_quantity}'


class ProductReview(models.Model):
	class Status(models.TextChoices):
		PENDING = 'pending', 'Pending'
		APPROVED = 'approved', 'Approved'
		REJECTED = 'rejected', 'Rejected'
		HIDDEN = 'hidden', 'Hidden'

	product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reviews')
	customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='reviews')
	rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
	content = models.TextField(max_length=2000)
	status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('-created_at', '-pk')
		constraints = [models.CheckConstraint(check=Q(rating__gte=1, rating__lte=5), name='product_review_rating_range')]

	def __str__(self):
		return f'{self.rating}/5 review for {self.product.name}'


class StoreSettings(models.Model):
	store_name = models.CharField(max_length=120, default='Habib Mall')
	store_description = models.CharField(max_length=300, blank=True)
	contact_email = models.EmailField(blank=True)
	contact_phone = models.CharField(max_length=40, blank=True)
	whatsapp_number = models.CharField(max_length=40, blank=True)
	store_address = models.CharField(max_length=240, blank=True)
	facebook_url = models.URLField(blank=True)
	instagram_url = models.URLField(blank=True)
	whatsapp_url = models.URLField(blank=True)
	delivery_charge = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0.00'), validators=[MinValueValidator(Decimal('0'))])
	free_delivery_threshold = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal('0'))])
	cash_on_delivery_enabled = models.BooleanField(default=True)
	store_logo = models.ImageField(upload_to='settings/', blank=True, max_length=255, validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp', 'svg'])])
	favicon = models.ImageField(upload_to='settings/', blank=True, max_length=255, validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp', 'ico'])])
	updated_at = models.DateTimeField(auto_now=True)

	def __str__(self):
		return self.store_name

	@classmethod
	def current(cls):
		return cls.objects.order_by('pk').first()


class AdminActivityLog(models.Model):
	actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
	action = models.CharField(max_length=80)
	object_type = models.CharField(max_length=80, blank=True)
	object_id = models.CharField(max_length=80, blank=True)
	summary = models.CharField(max_length=240)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('-created_at', '-pk')

	def __str__(self):
		return f'{self.action}: {self.summary}'

