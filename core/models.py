from django.conf import settings
from django.db import models
from django.utils import timezone


class CompanySettings(models.Model):
    """
    Singleton company profile and configuration for StockFlow.
    Stores company details, GSTIN, default state, and invoice prefixes.
    """
    company_name = models.CharField(max_length=255, default="StockFlow Foods")
    gstin = models.CharField(max_length=15, blank=True, default="", verbose_name="GSTIN")
    state = models.CharField(max_length=100, default="Tamil Nadu")
    address = models.TextField(blank=True, default="")
    phone = models.CharField(max_length=20, blank=True, default="")
    bank_details = models.TextField(blank=True, default="", help_text="Bank name, Account No, IFSC, Branch")
    invoice_prefix = models.CharField(max_length=10, default="TN")

    class Meta:
        verbose_name = "Company Settings"
        verbose_name_plural = "Company Settings"

    def __str__(self):
        return f"{self.company_name} ({self.gstin or 'No GSTIN'})"

    def save(self, *args, **kwargs):
        # Force single record in database (id=1)
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        """Get or create the singleton instance."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class AuditLogQuerySet(models.QuerySet):
    """QuerySet that prevents bulk modifications and deletions of AuditLog."""
    def update(self, **kwargs):
        raise PermissionError("AuditLog entries are append-only and cannot be updated.")

    def delete(self):
        raise PermissionError("AuditLog entries are append-only and cannot be deleted.")


class AuditLog(models.Model):
    """
    Append-only audit trail logging every modification, approval, and transaction.
    Rule 7: Posted invoices, purchases and production runs are never deleted.
    Corrections use credit notes or reversing movements. Every edit is written to AuditLog with user and time.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs'
    )
    action = models.CharField(max_length=50, help_text="e.g. CREATE, UPDATE, APPROVE, DISPATCH, CANCEL")
    model_name = models.CharField(max_length=100)
    object_id = models.CharField(max_length=100)
    changes = models.JSONField(default=dict, blank=True)
    timestamp = models.DateTimeField(default=timezone.now, editable=False)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        ordering = ['-timestamp']
        verbose_name = "Audit Log"
        verbose_name_plural = "Audit Logs"
        indexes = [
            models.Index(fields=['model_name', 'object_id']),
            models.Index(fields=['timestamp']),
        ]

    def __str__(self):
        user_name = self.user.username if self.user else "System"
        return f"[{self.timestamp:%Y-%m-%d %H:%M:%S}] {user_name} - {self.action} on {self.model_name} #{self.object_id}"

    def save(self, *args, **kwargs):
        if self.pk and AuditLog.objects.filter(pk=self.pk).exists():
            raise PermissionError("AuditLog entries are append-only and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("AuditLog entries are append-only and cannot be deleted.")
