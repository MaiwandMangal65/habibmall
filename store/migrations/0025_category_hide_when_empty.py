from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0024_snapshot_legacy_order_item_prices'),
    ]

    operations = [
        migrations.AddField(
            model_name='category',
            name='hide_when_empty',
            field=models.BooleanField(
                default=False,
                help_text='Hide this category from the homepage carousel when it has no active products.',
            ),
        ),
    ]
