from django.views.generic import TemplateView
from core.permissions import (
    RoleRequiredMixin,
    ROLE_SALESMAN,
    ROLE_ADMIN,
    ROLE_OWNER,
)


class OrderCreateView(RoleRequiredMixin, TemplateView):
    """
    New Sales Order creation view. Accessible to Salesman, Admin, Owner.
    Accountants cannot view or POST.
    """
    allowed_roles = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/order_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "New Sales Order"
        return context

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)


class OrderInboxView(RoleRequiredMixin, TemplateView):
    """
    Admin Order Inbox for review, approval, and rejection.
    Salesmen get 403 Forbidden on this admin URL.
    """
    allowed_roles = [ROLE_ADMIN, ROLE_OWNER]
    template_name = 'sales/order_inbox.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "Order Inbox"
        return context
