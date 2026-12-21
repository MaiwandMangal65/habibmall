from decimal import Decimal, ROUND_HALF_UP

from django.db import migrations


def snapshot_existing_prices(apps, schema_editor):
    OrderItem = apps.get_model('store', 'OrderItem')
    database = schema_editor.connection.alias
    items = (
        OrderItem.objects.using(database)
        .filter(unit_price__isnull=True, product__isnull=False)
        .select_related('product')
        .iterator()
    )
    for item in items:
        product = item.product
        item.unit_price = Decimal(str(product.price)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if not item.product_name:
            item.product_name = product.name
        item.save(using=database, update_fields=['unit_price', 'product_name'])


class Migration(migrations.Migration):
    dependencies = [
        ('store', '0023_product_merchandising_inventory'),
    ]

    operations = [
        migrations.RunPython(snapshot_existing_prices, migrations.RunPython.noop),
    ]
