from decimal import Decimal

from django.db import migrations, models


def backfill_order_item_snapshots(apps, schema_editor):
    OrderItem = apps.get_model('store', 'OrderItem')
    for item in OrderItem.objects.select_related('product', 'order').iterator():
        if item.product_id and item.product:
            item.product_name = item.product.name
            if item.order_id and item.order and item.order.complete:
                item.unit_price = Decimal(str(item.product.price)).quantize(Decimal('0.01'))
            item.save(update_fields=['product_name', 'unit_price'])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0012_product_description'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='gateway_session_id',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='order',
            name='payment_method',
            field=models.CharField(choices=[('unknown', 'Not recorded'), ('cash', 'Cash on delivery'), ('hesabpay', 'HesabPay')], default='unknown', max_length=16),
        ),
        migrations.AddField(
            model_name='order',
            name='payment_status',
            field=models.CharField(choices=[('unknown', 'Not recorded'), ('pending', 'Pending'), ('paid', 'Received'), ('failed', 'Failed')], default='unknown', max_length=16),
        ),
        migrations.AddField(
            model_name='order',
            name='status',
            field=models.CharField(choices=[('unknown', 'Status not recorded'), ('pending', 'Pending'), ('processing', 'Processing'), ('shipped', 'On the way'), ('delivered', 'Received by customer'), ('cancelled', 'Cancelled')], default='unknown', max_length=16),
        ),
        migrations.AddField(
            model_name='orderitem',
            name='product_name',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='orderitem',
            name='unit_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.RunPython(backfill_order_item_snapshots, noop),
    ]
