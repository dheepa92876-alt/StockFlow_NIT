from django.db import migrations


def grant_admin_permissions(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    User = apps.get_model('auth', 'User')

    admin_group = Group.objects.filter(name='Admin').first()
    all_perms = Permission.objects.all()
    if admin_group and all_perms.exists():
        admin_group.permissions.set(all_perms)

    admin_user = User.objects.filter(username='admin').first()
    if admin_user and all_perms.exists():
        admin_user.user_permissions.set(all_perms)


def reverse_grant_admin_permissions(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    User = apps.get_model('auth', 'User')

    admin_group = Group.objects.filter(name='Admin').first()
    if admin_group:
        admin_group.permissions.clear()

    admin_user = User.objects.filter(username='admin').first()
    if admin_user:
        admin_user.user_permissions.clear()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0003_create_roles'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(grant_admin_permissions, reverse_grant_admin_permissions),
    ]
