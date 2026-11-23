from django.views.generic import TemplateView
from core.permissions import (
    RoleRequiredMixin,
    ROLE_PRODUCTION,
    ROLE_ADMIN,
    ROLE_OWNER,
)


class ProductionRunListView(RoleRequiredMixin, TemplateView):
    """
    Production runs dashboard and execution list.
    """
    allowed_roles = [ROLE_PRODUCTION, ROLE_ADMIN, ROLE_OWNER]
    template_name = 'production/run_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "Production Runs"
        return context

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)
