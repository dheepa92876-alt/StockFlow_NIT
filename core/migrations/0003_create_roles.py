from django.db import migrations

ROLES = ['Salesman', 'Admin', 'Production', 'Accountant', 'Owner']


def create_roles(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for role_name in ROLES:
        Group.objects.get_or_create(name=role_name)


def remove_roles(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=ROLES).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0002_auditlog'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(create_roles, remove_roles),
    ]
