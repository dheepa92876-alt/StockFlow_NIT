from django.db import models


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
