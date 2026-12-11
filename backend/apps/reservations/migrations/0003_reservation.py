import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0002_table_capacity'),
        ('shifts', '0002_close_shifts_and_end_assignments'),
    ]

    operations = [
        migrations.CreateModel(
            name='Reservation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('guest_name', models.CharField(max_length=120)),
                ('party_size', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('starts_at', models.DateTimeField()),
                ('ends_at', models.DateTimeField()),
                ('status', models.CharField(choices=[('pending', 'Ожидает подтверждения'), ('confirmed', 'Подтверждено'), ('seated', 'Гости заняли стол'), ('completed', 'Завершено'), ('cancelled', 'Отменено')], default='pending', max_length=9)),
                ('shift', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reservations', to='shifts.shift')),
                ('table', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reservations', to='reservations.table')),
            ],
            options={
                'ordering': ('starts_at', 'pk'),
                'constraints': [models.CheckConstraint(condition=models.Q(('ends_at__gt', models.F('starts_at'))), name='reservations_valid_times'), models.CheckConstraint(condition=models.Q(('party_size__gte', 1)), name='reservations_positive_party_size'), models.CheckConstraint(condition=models.Q(models.Q(('shift__isnull', True), ('status__in', ('pending', 'confirmed'))), models.Q(('shift__isnull', False), ('status__in', ('seated', 'completed'))), ('status', 'cancelled'), _connector='OR'), name='reservations_valid_status_and_shift'), models.UniqueConstraint(condition=models.Q(('status', 'seated')), fields=('table',), name='reservations_one_seated_party')],
            },
        ),
    ]
