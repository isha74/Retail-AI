"""DRF serializers for multi-tenant auth, branches, submissions, and chatbot."""

from django.contrib.auth import authenticate, get_user_model
from django.utils.text import slugify
from rest_framework import serializers
from retail_app.models import Branch, BranchEntry, Tenant, UserProfile


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["id", "name", "code"]


class BranchSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)

    class Meta:
        model = Branch
        fields = ["id", "tenant", "tenant_name", "city", "name", "branch_code"]
        read_only_fields = ["id", "tenant", "tenant_name"]


class BranchEntrySerializer(serializers.ModelSerializer):
    """Read/update serializer for BranchEntry records."""

    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    city = serializers.CharField(source="branch.city", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    branch_code = serializers.CharField(source="branch.branch_code", read_only=True)
    submitted_by_username = serializers.CharField(source="submitted_by.username", read_only=True)
    formatted_date = serializers.CharField(read_only=True)
    total_collection = serializers.FloatField(read_only=True)
    average_order_value = serializers.FloatField(read_only=True)

    class Meta:
        model = BranchEntry
        fields = [
            "id",
            "reported_at",
            "formatted_date",
            "tenant",
            "tenant_name",
            "branch",
            "city",
            "branch_name",
            "branch_code",
            "cash_collection",
            "online_collection",
            "total_orders",
            "num_employees",
            "customer_rating",
            "customer_feedback",
            "total_collection",
            "average_order_value",
            "submitted_by_username",
            "synced_to_sheet",
            "created_at",
        ]
        read_only_fields = ["id", "tenant", "synced_to_sheet", "created_at"]


class ShopSubmitSerializer(serializers.ModelSerializer):
    """Validates daily shop submissions; reported_at defaults to current datetime."""

    branch_id = serializers.IntegerField(required=False, allow_null=True)
    reported_at = serializers.DateTimeField(required=False)
    total_orders = serializers.IntegerField(min_value=0, max_value=100000)
    customer_rating = serializers.IntegerField(min_value=1, max_value=5)

    class Meta:
        model = BranchEntry
        fields = [
            "branch_id",
            "reported_at",
            "cash_collection",
            "online_collection",
            "total_orders",
            "num_employees",
            "customer_rating",
            "customer_feedback",
        ]

    def validate_cash_collection(self, value):
        if value < 0:
            raise serializers.ValidationError("Cash collection cannot be negative.")
        return value

    def validate_online_collection(self, value):
        if value < 0:
            raise serializers.ValidationError("Online collection cannot be negative.")
        return value

    def validate_num_employees(self, value: int) -> int:
        if value < 1 or value > 5000:
            raise serializers.ValidationError("Number of employees must be between 1 and 5000.")
        return value

    def validate_customer_feedback(self, value: str) -> str:
        return value.strip()


class ChatRequestSerializer(serializers.Serializer):
    """Validates incoming owner chatbot questions."""

    question = serializers.CharField(min_length=1, max_length=1000, trim_whitespace=True)


class LoginSerializer(serializers.Serializer):
    """Validates username and password for DRF token login."""

    username = serializers.CharField(trim_whitespace=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = authenticate(
            request=self.context.get("request"),
            username=attrs.get("username"),
            password=attrs.get("password"),
        )
        if not user:
            raise serializers.ValidationError("Invalid username or password.")
        if not user.is_active:
            raise serializers.ValidationError("This user account is disabled.")
        attrs["user"] = user
        return attrs


def serialize_user_context(user) -> dict:
    """Return consistent user + tenant + role + branch payload for auth endpoints."""
    profile: UserProfile | None = getattr(user, "profile", None)
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_superuser": user.is_superuser,
        "is_staff": user.is_staff,
        "role": profile.role if profile else ("superuser" if user.is_superuser else None),
        "tenant": (
            {"id": profile.tenant.id, "name": profile.tenant.name, "code": profile.tenant.code}
            if profile
            else None
        ),
        "branch": (
            {
                "id": profile.branch.id,
                "city": profile.branch.city,
                "name": profile.branch.name,
                "branch_code": profile.branch.branch_code,
            }
            if profile and profile.branch
            else None
        ),
    }


class InitialBranchInputSerializer(serializers.Serializer):
    """Input for optional shops created alongside a new franchise."""

    city = serializers.CharField(max_length=100, trim_whitespace=True)
    name = serializers.CharField(max_length=120, trim_whitespace=True)
    branch_code = serializers.CharField(max_length=50, trim_whitespace=True)


class SuperadminRegisterFranchiseSerializer(serializers.Serializer):
    """Superadmin-only registration for a new Franchise (Tenant), Owner login, and initial shops."""

    tenant_name = serializers.CharField(max_length=120, trim_whitespace=True)
    tenant_code = serializers.SlugField(max_length=60, required=False, allow_blank=True)
    admin_username = serializers.CharField(max_length=150, trim_whitespace=True)
    admin_password = serializers.CharField(min_length=6, write_only=True, trim_whitespace=False)
    admin_email = serializers.EmailField(required=False, allow_blank=True, default="")
    branches = InitialBranchInputSerializer(many=True, required=False, default=list)

    def validate(self, attrs):
        User = get_user_model()
        tenant_name = attrs["tenant_name"]
        raw_code = (attrs.get("tenant_code") or "").strip()
        tenant_code = slugify(raw_code or tenant_name)
        if not tenant_code:
            raise serializers.ValidationError({"tenant_code": "Could not derive a valid tenant code."})
        attrs["tenant_code"] = tenant_code

        if Tenant.objects.filter(name__iexact=tenant_name).exists():
            raise serializers.ValidationError({"tenant_name": "A franchise with this name already exists."})
        if Tenant.objects.filter(code__iexact=tenant_code).exists():
            raise serializers.ValidationError({"tenant_code": "A franchise with this code already exists."})
        if User.objects.filter(username__iexact=attrs["admin_username"]).exists():
            raise serializers.ValidationError({"admin_username": "This admin username is already taken."})

        seen_codes = set()
        for item in attrs.get("branches", []):
            code_key = item["branch_code"].strip().lower()
            if code_key in seen_codes:
                raise serializers.ValidationError(
                    {"branches": f"Duplicate branch_code '{item['branch_code']}' in request."}
                )
            seen_codes.add(code_key)

        return attrs


class SuperadminCreateBranchSerializer(serializers.Serializer):
    """Serializer to register a shop under a franchise (and optional staff login)."""

    tenant_id = serializers.IntegerField(required=False, allow_null=True)
    city = serializers.CharField(max_length=100, trim_whitespace=True)
    name = serializers.CharField(max_length=120, trim_whitespace=True)
    branch_code = serializers.CharField(max_length=50, trim_whitespace=True)
    staff_username = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    staff_password = serializers.CharField(
        min_length=6, write_only=True, required=False, allow_blank=True, default="", trim_whitespace=False
    )
    staff_email = serializers.EmailField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        User = get_user_model()
        forced_tenant = self.context.get("tenant")
        if forced_tenant is not None:
            tenant = forced_tenant
        else:
            tenant_id = attrs.get("tenant_id")
            tenant = Tenant.objects.filter(id=tenant_id).first() if tenant_id else None
            if not tenant:
                raise serializers.ValidationError({"tenant_id": "Valid Franchise (Tenant) is required."})
        attrs["tenant"] = tenant

        if Branch.objects.filter(tenant=tenant, branch_code__iexact=attrs["branch_code"]).exists():
            raise serializers.ValidationError(
                {"branch_code": f"Branch code '{attrs['branch_code']}' already exists for {tenant.name}."}
            )

        staff_username = attrs.get("staff_username", "").strip()
        staff_password = attrs.get("staff_password", "")
        if staff_username and not staff_password:
            raise serializers.ValidationError(
                {"staff_password": "Password is required when creating a staff login."}
            )
        if staff_password and not staff_username:
            raise serializers.ValidationError(
                {"staff_username": "Username is required when a staff password is provided."}
            )
        if staff_username and User.objects.filter(username__iexact=staff_username).exists():
            raise serializers.ValidationError({"staff_username": "This staff username is already taken."})

        return attrs


class SuperadminCreateUserSerializer(serializers.Serializer):
    """Serializer to create a Tenant Admin (owner) or Branch Staff login."""

    tenant_id = serializers.IntegerField(required=False, allow_null=True)
    role = serializers.ChoiceField(choices=UserProfile.ROLE_CHOICES)
    branch_id = serializers.IntegerField(required=False, allow_null=True)
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(min_length=6, write_only=True, trim_whitespace=False)
    email = serializers.EmailField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        User = get_user_model()
        forced_tenant = self.context.get("tenant")
        if forced_tenant is not None:
            tenant = forced_tenant
        else:
            tenant_id = attrs.get("tenant_id")
            tenant = Tenant.objects.filter(id=tenant_id).first() if tenant_id else None
            if not tenant:
                raise serializers.ValidationError({"tenant_id": "Valid Franchise (Tenant) is required."})
        attrs["tenant"] = tenant

        if User.objects.filter(username__iexact=attrs["username"]).exists():
            raise serializers.ValidationError({"username": "This username is already taken."})

        branch = None
        if attrs["role"] == UserProfile.ROLE_STAFF:
            branch_id = attrs.get("branch_id")
            if not branch_id:
                raise serializers.ValidationError({"branch_id": "Branch Staff must be assigned to a shop."})
            branch = Branch.objects.filter(id=branch_id, tenant=tenant).first()
            if not branch:
                raise serializers.ValidationError(
                    {"branch_id": f"Selected shop does not belong to {tenant.name}."}
                )
        attrs["branch"] = branch
        return attrs


class TenantUserUpdateSerializer(serializers.Serializer):
    """Serializer for Tenant Owner to update a team member's role, shop, email, status, or password."""

    role = serializers.ChoiceField(choices=UserProfile.ROLE_CHOICES, required=False)
    branch_id = serializers.IntegerField(required=False, allow_null=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    password = serializers.CharField(min_length=6, write_only=True, required=False, trim_whitespace=False)

    def validate(self, attrs):
        profile: UserProfile = self.context["profile"]
        target_role = attrs.get("role", profile.role)

        if "branch_id" in attrs:
            branch_id = attrs["branch_id"]
            if branch_id is None:
                branch = None
            else:
                branch = Branch.objects.filter(id=branch_id, tenant=profile.tenant).first()
                if not branch:
                    raise serializers.ValidationError(
                        {"branch_id": f"Selected shop does not belong to {profile.tenant.name}."}
                    )
        else:
            branch = profile.branch

        if target_role == UserProfile.ROLE_STAFF and branch is None:
            raise serializers.ValidationError({"branch_id": "Branch Staff must be assigned to a shop."})
        if target_role == UserProfile.ROLE_OWNER and "branch_id" not in attrs:
            branch = None

        attrs["resolved_branch"] = branch
        return attrs
