from django.db import models, transaction
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

# Create your models here.

class Customer(models.Model):
	user = models.OneToOneField(User, null=True, blank=True, on_delete=models.SET_NULL)
	name = models.CharField(max_length=200, null=True)
	email = models.CharField(max_length=200)
	phone = models.CharField(max_length=10)
	SearchableField = ['name']

	def __str__(self):
		return str(self.name)
	
	def register(self):
		self.save()
	# 
class Category(models.Model):
    name = models.CharField(max_length=20)
    display_order = models.PositiveIntegerField(default=0)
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

class Product(models.Model):
	name = models.CharField(max_length=200)
	price = models.FloatField()
	digital = models.BooleanField(default=False,null=True, blank=True)
	image = models.ImageField(null=True, blank=True)
	description = models.TextField(null=True)
	
	category = models.ForeignKey(Category, on_delete=models.CASCADE, null=True)

	def __str__(self):
		return self.name
	@property
	def imageURL(self):
		try:
			url = self.image.url
		except:
			url = ''
		return url
	# 
	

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
	payment_method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.UNKNOWN)
	payment_status = models.CharField(max_length=16, choices=PaymentStatus.choices, default=PaymentStatus.UNKNOWN)
	gateway_session_id = models.CharField(max_length=64, blank=True)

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

	def transition_to(self, new_status, changed_by=None, note=''):
		"""Apply a valid status change and keep its audit event in the same transaction."""
		if self.pk is None:
			raise ValidationError('Save the order before changing its status.')
		with transaction.atomic():
			order = type(self).objects.select_for_update().get(pk=self.pk)
			order.validate_status_transition(new_status)
			previous_status = order.status
			if previous_status == new_status and not note:
				self.status = order.status
				return None
			type(self).objects.filter(pk=order.pk).update(status=new_status)
			history = OrderStatusHistory.objects.create(
				order=order,
				previous_status=previous_status,
				new_status=new_status,
				changed_by=changed_by,
				note=note,
			)
		self.status = new_status
		return history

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
	def get_cart_total(self):
		orderitems = self.orderitem_set.all()
		total = sum([item.get_total for item in orderitems])
		return total 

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

	@property
	def has_price(self):
		return self.unit_price is not None or self.product is not None

	@property
	def get_total(self):
		quantity = self.quantity or 0
		if self.unit_price is not None:
			return float(self.unit_price) * quantity
		if self.product is None:
			return 0
		return self.product.price * quantity
	
	
class ShippingAddress(models.Model):
	customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True)
	order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True)
	address = models.CharField(max_length=200, null=False)
	city = models.CharField(max_length=200, null=False)
	state = models.CharField(max_length=200, null=False)
	zipcode = models.CharField(max_length=200, null=False)
	date_added = models.DateTimeField(auto_now_add=True)

	def __str__(self):
		return self.address

