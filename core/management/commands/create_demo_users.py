from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from core.permissions import ALL_ROLES

User = get_user_model()

DEMO_USERS = [
    {
        'username': 'salesmanA',
        'email': 'salesmanA@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'salesmanB',
        'email': 'salesmanB@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'salesmanC',
        'email': 'salesmanC@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'salesmanD',
        'email': 'salesmanD@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'salesmanE',
        'email': 'salesmanE@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'salesmanF',
        'email': 'salesmanF@stockflow.local',
        'group': 'Salesman',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'admin',
        'email': 'admin@stockflow.local',
        'group': 'Admin',
        'is_staff': True,
        'is_superuser': False,
    },
    {
        'username': 'production',
        'email': 'production@stockflow.local',
        'group': 'Production',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'accountant',
        'email': 'accountant@stockflow.local',
        'group': 'Accountant',
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'owner',
        'email': 'owner@stockflow.local',
        'group': 'Owner',
        'is_staff': True,
        'is_superuser': True,
    },
]


class Command(BaseCommand):
    help = "Creates standard demo users (salesmanA, salesmanB, admin, production, accountant, owner) with password demo1234."

    def handle(self, *args, **options):
        # Ensure groups exist
        group_objs = {}
        for role_name in ALL_ROLES:
            grp, created = Group.objects.get_or_create(name=role_name)
            group_objs[role_name] = grp
            if created:
                self.stdout.write(self.style.SUCCESS(f"Created group: {role_name}"))

        default_password = "demo1234"

        for user_data in DEMO_USERS:
            username = user_data['username']
            email = user_data['email']
            group_name = user_data['group']
            is_staff = user_data['is_staff']
            is_superuser = user_data['is_superuser']

            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    'email': email,
                    'is_staff': is_staff,
                    'is_superuser': is_superuser,
                }
            )

            user.set_password(default_password)
            user.is_staff = is_staff
            user.is_superuser = is_superuser
            user.save()

            target_group = group_objs[group_name]
            user.groups.clear()
            user.groups.add(target_group)

            action = "Created" if created else "Updated"
            self.stdout.write(
                self.style.SUCCESS(f"{action} demo user '{username}' (Group: {group_name}, Staff: {is_staff})")
            )

        # Grant full model permissions to Admin group & user for Django Admin Master Data access
        from django.contrib.auth.models import Permission
        admin_group = group_objs.get('Admin')
        all_perms = Permission.objects.all()
        if admin_group:
            admin_group.permissions.set(all_perms)
            self.stdout.write(self.style.SUCCESS(f"Assigned {all_perms.count()} permissions to 'Admin' group."))

        admin_user = User.objects.filter(username='admin').first()
        if admin_user:
            admin_user.user_permissions.set(all_perms)
            self.stdout.write(self.style.SUCCESS("Granted model permissions to 'admin' user."))

        self.stdout.write(self.style.SUCCESS("All demo users configured successfully with password 'demo1234'."))
