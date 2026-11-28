from datetime import time
from django.db import migrations


def seed_default_shifts(apps, schema_editor):
    WorkShift = apps.get_model('attendance', 'WorkShift')
    defaults = [
        {
            'name': 'Regular Office Shift',
            'start_time': time(8, 0),
            'end_time': time(17, 0),
            'grace_period_minutes': 15,
            'is_active': True,
        },
        {
            'name': 'Faculty Morning Shift',
            'start_time': time(7, 30),
            'end_time': time(16, 30),
            'grace_period_minutes': 15,
            'is_active': True,
        },
        {
            'name': 'Mid-Day Support Shift',
            'start_time': time(10, 0),
            'end_time': time(19, 0),
            'grace_period_minutes': 15,
            'is_active': True,
        },
    ]
    for item in defaults:
        WorkShift.objects.get_or_create(name=item['name'], defaults=item)


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_default_shifts, migrations.RunPython.noop),
    ]
