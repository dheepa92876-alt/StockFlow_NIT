from core.permissions import (
    is_salesman,
    is_admin,
    is_production,
    is_accountant,
    is_owner,
)


def user_roles(request):
    """
    Exposes role flags and role display name to all templates.
    """
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {
            'is_salesman': False,
            'is_admin': False,
            'is_production': False,
            'is_accountant': False,
            'is_owner': False,
            'user_role_name': '',
        }

    role_name = "User"
    if request.user.is_superuser or is_owner(request.user):
        role_name = "Owner"
    elif is_admin(request.user):
        role_name = "Admin"
    elif is_production(request.user):
        role_name = "Production"
    elif is_accountant(request.user):
        role_name = "Accountant"
    elif is_salesman(request.user):
        role_name = "Salesman"

    return {
        'is_salesman': is_salesman(request.user),
        'is_admin': is_admin(request.user),
        'is_production': is_production(request.user),
        'is_accountant': is_accountant(request.user),
        'is_owner': is_owner(request.user),
        'user_role_name': role_name,
    }
