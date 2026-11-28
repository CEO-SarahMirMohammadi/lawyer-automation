import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.accounts.phone import normalize_mobile


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, mobile, password, role, **extra_fields):
        mobile = normalize_mobile(mobile)
        user = self.model(mobile=mobile, role=role, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.full_clean(exclude=("password", "last_login"))
        user.save(using=self._db)
        return user

    def create_user(self, mobile, password=None, **extra_fields):
        role = extra_fields.pop("role", self.model.Role.CLIENT)
        if role != self.model.Role.CLIENT:
            raise ValueError("Public account creation is limited to clients.")
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(mobile, password, role, **extra_fields)

    def create_superuser(self, mobile, password=None, **extra_fields):
        role = extra_fields.pop("role", self.model.Role.LAWYER)
        if role != self.model.Role.LAWYER:
            raise ValueError("A superuser must have the lawyer role.")
        if not password:
            raise ValueError("A lawyer account requires a password.")
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        extra_fields.setdefault("is_active", True)
        return self._create_user(
            mobile,
            password,
            self.model.Role.LAWYER,
            **extra_fields,
        )


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        LAWYER = "lawyer", "Lawyer"
        CLIENT = "client", "Client"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobile = models.CharField(max_length=11, unique=True)
    role = models.CharField(max_length=12, choices=Role.choices)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "mobile"
    REQUIRED_FIELDS = []

    class Meta:
        db_table = "id_users"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(role="lawyer", is_staff=True)
                    | Q(role="client", is_staff=False, is_superuser=False)
                ),
                name="id_user_role_staff_consistent",
            ),
            models.UniqueConstraint(
                fields=("role",),
                condition=Q(role="lawyer"),
                name="id_only_one_lawyer",
            ),
        ]

    def clean(self):
        super().clean()
        self.mobile = normalize_mobile(self.mobile)
        if self.role == self.Role.LAWYER and not self.is_staff:
            raise ValidationError({"is_staff": "حساب وکیل باید دسترسی مدیریتی داشته باشد."})
        if self.role == self.Role.CLIENT and (self.is_staff or self.is_superuser):
            raise ValidationError({"role": "حساب موکل نمی‌تواند دسترسی مدیریتی داشته باشد."})

    def __str__(self):
        return f"User {self.pk}"


class OTPChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobile = models.CharField(max_length=11, db_index=True)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "id_otps"
        indexes = [
            models.Index(fields=("-created_at",), name="id_otp_created_idx"),
            models.Index(
                fields=("mobile", "-created_at"),
                name="id_otp_mobile_created_idx",
            )
        ]


class OTPRequestAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ip_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "id_otp_request_attempts"
        indexes = [
            models.Index(
                fields=("ip_hash", "-created_at"),
                name="id_otp_ip_created_idx",
            )
        ]


class LoginAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobile = models.CharField(max_length=11, db_index=True)
    attempted_at = models.DateTimeField(auto_now_add=True)
    succeeded = models.BooleanField(default=False)

    class Meta:
        db_table = "id_login_attempts"
        indexes = [
            models.Index(
                fields=("mobile", "-attempted_at"),
                name="id_login_mobile_time_idx",
            )
        ]


class TotpDevice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="totp_device",
    )
    encrypted_secret = models.TextField()
    key_version = models.CharField(max_length=32, default="1")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_accepted_timestep = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "id_totp"


class RecoveryCode(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="recovery_codes",
    )
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "id_recovery_codes"
        indexes = [models.Index(fields=("user", "used_at"), name="id_recovery_user_used_idx")]
