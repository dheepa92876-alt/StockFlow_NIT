from core.permissions import (
    get_user_roles,
    ROLE_OWNER,
    ROLE_ADMIN,
    ROLE_PRODUCTION,
    ROLE_ACCOUNTANT,
    ROLE_SALESMAN,
)


def user_roles(request):
    """
    Exposes role flags and role display name to all templates.
    Strictly separates role personas according to NIT Problem Statement Section 3:
    - Salesman: Field orders & customer sales
    - Factory Admin: Order inbox, tax invoices, payments & master data
    - Production: Production runs, receipts & stock
    - Accountant: Read-only reports & GST
    - Owner: High-level operations console, audit trail & executive reports
    """
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {
            'is_salesman': False,
            'is_admin': False,
            'is_production': False,
            'is_accountant': False,
            'is_owner': False,
            'user_role_name': '',
            'low_stock_count': 0,
        }

    user = request.user
    roles = get_user_roles(user)

    is_owner_flag = ROLE_OWNER in roles or (user.is_superuser and not roles)
    is_admin_flag = ROLE_ADMIN in roles
    is_prod_flag = ROLE_PRODUCTION in roles
    is_acc_flag = ROLE_ACCOUNTANT in roles
    is_sales_flag = ROLE_SALESMAN in roles

    # If superuser has no explicit role assigned, treat as Owner
    if user.is_superuser and not (is_owner_flag or is_admin_flag or is_prod_flag or is_acc_flag or is_sales_flag):
        is_owner_flag = True

    role_name = "User"
    if is_owner_flag:
        role_name = "Owner"
    elif is_admin_flag:
        role_name = "Admin"
    elif is_prod_flag:
        role_name = "Production"
    elif is_acc_flag:
        role_name = "Accountant"
    elif is_sales_flag:
        role_name = "Salesman"

    low_stock_count = 0
    try:
        from masters.models import Item
        from inventory.services import get_balance
        for item in Item.objects.filter(type__in=['RAW', 'PACKAGING']):
            if get_balance(item) <= item.reorder_level:
                low_stock_count += 1
    except Exception:
        low_stock_count = 0

    return {
        'is_salesman': is_sales_flag,
        'is_admin': is_admin_flag,
        'is_production': is_prod_flag,
        'is_accountant': is_acc_flag,
        'is_owner': is_owner_flag,
        'user_role_name': role_name,
        'low_stock_count': low_stock_count,
    }
