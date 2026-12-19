"""Multi-tenant role-based database models for Retail AI."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Tenant(models.Model):
    """Represents a franchise brand/organization (e.g., Domino's)."""

    name = models.CharField(max_length=120, unique=True)
    code = models.SlugField(max_length=60, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Branch(models.Model):
    """Represents an individual shop/franchise branch inside a city for a Tenant."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="branches")
    city = models.CharField(max_length=100, db_index=True)
    name = models.CharField(max_length=120)
    branch_code = models.CharField(max_length=50, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["tenant", "city", "name"]
        unique_together = [("tenant", "branch_code")]
        verbose_name_plural = "Branches"

    def __str__(self) -> str:
        return f"{self.tenant.name} - {self.city} ({self.name} | {self.branch_code})"


class UserProfile(models.Model):
    """Links a Django User to a Tenant, a Role (owner/staff), and optional Branch."""

    ROLE_OWNER = "owner"
    ROLE_STAFF = "staff"
    ROLE_CHOICES = [
        (ROLE_OWNER, "Tenant Admin (Owner)"),
        (ROLE_STAFF, "Branch Staff"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="members")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_STAFF)
    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="staff_members",
        help_text="Required for Branch Staff; leave empty for Tenant Owner.",
    )

    def __str__(self) -> str:
        branch_part = f" -> {self.branch.city} ({self.branch.name})" if self.branch else ""
        return f"{self.user.username} [{self.tenant.name} | {self.role}{branch_part}]"


class BranchEntry(models.Model):
    """Daily collection and feedback report submitted by branch staff."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="entries")
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="entries")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="submitted_entries",
    )
    reported_at = models.DateTimeField(default=timezone.now, db_index=True)
    cash_collection = models.DecimalField(max_digits=12, decimal_places=2)
    online_collection = models.DecimalField(max_digits=12, decimal_places=2)
    total_orders = models.PositiveIntegerField(default=0)
    num_employees = models.PositiveIntegerField()
    customer_rating = models.PositiveSmallIntegerField(default=5)
    customer_feedback = models.TextField(blank=True, default="")
    synced_to_sheet = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reported_at", "id"]
        verbose_name = "Branch Entry"
        verbose_name_plural = "Branch Entries"

    def __str__(self) -> str:
        return f"{self.tenant.name} | {self.branch.city} - {self.branch.name} ({self.formatted_date})"

    @property
    def formatted_date(self) -> str:
        local_dt = timezone.localtime(self.reported_at)
        return local_dt.strftime("%d/%m/%Y %H:%M:%S")

    @property
    def total_collection(self) -> float:
        return float(self.cash_collection) + float(self.online_collection)

    @property
    def average_order_value(self) -> float:
        if not self.total_orders:
            return 0.0
        return round(self.total_collection / int(self.total_orders), 2)

    def to_sheet_dict(self) -> dict:
        """Return dict matching sheet/table export columns."""
        return {
            "Date": self.formatted_date,
            "Tenant": self.tenant.name,
            "City": self.branch.city,
            "Branch Name": self.branch.name,
            "Branch Code": self.branch.branch_code,
            "Cash Collection (₹)": float(self.cash_collection),
            "Online Collection (₹)": float(self.online_collection),
            "Total Orders": int(self.total_orders),
            "Number of Employees": int(self.num_employees),
            "Customer Rating": int(self.customer_rating),
            "Customer Feedback": self.customer_feedback,
            "Submitted By": self.submitted_by.username if self.submitted_by else "",
        }
