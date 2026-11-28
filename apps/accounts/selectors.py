from dataclasses import dataclass, field
from uuid import UUID

from apps.accounts.models import User


_IDENTITY_ISSUER = object()
_LAWYER_IDENTITY_ISSUER = object()


@dataclass(frozen=True, init=False)
class ActiveClientIdentity:
    user_id: UUID
    mobile: str
    _issuer: object = field(repr=False, compare=False)

    def __init__(self, *args, **kwargs):
        raise TypeError("ActiveClientIdentity instances are issued by Accounts.")


def _issue_active_client_identity(user):
    if not isinstance(user, User) or user.pk is None:
        return None
    identity = (
        User.objects.filter(
            pk=user.pk,
            role=User.Role.CLIENT,
            is_active=True,
        )
        .values("id", "mobile")
        .first()
    )
    if identity is None:
        return None
    issued = object.__new__(ActiveClientIdentity)
    object.__setattr__(issued, "user_id", identity["id"])
    object.__setattr__(issued, "mobile", identity["mobile"])
    object.__setattr__(issued, "_issuer", _IDENTITY_ISSUER)
    return issued


def get_authenticated_client_identity(user):
    if not getattr(user, "is_authenticated", False):
        return None
    return _issue_active_client_identity(user)


def validate_active_client_identity(identity):
    if (
        not isinstance(identity, ActiveClientIdentity)
        or getattr(identity, "_issuer", None) is not _IDENTITY_ISSUER
    ):
        return None
    current_identity = (
        User.objects.filter(
            pk=identity.user_id,
            role=User.Role.CLIENT,
            is_active=True,
        )
        .values("mobile")
        .first()
    )
    if current_identity is None or current_identity["mobile"] != identity.mobile:
        return None
    return identity


@dataclass(frozen=True, init=False)
class ActiveLawyerIdentity:
    user_id: UUID
    _issuer: object = field(repr=False, compare=False)

    def __init__(self, *args, **kwargs):
        raise TypeError("ActiveLawyerIdentity instances are issued by Accounts.")


def _issue_active_lawyer_identity(user):
    if not isinstance(user, User) or user.pk is None:
        return None
    identity = (
        User.objects.filter(
            pk=user.pk,
            role=User.Role.LAWYER,
            is_active=True,
        )
        .values("id")
        .first()
    )
    if identity is None:
        return None
    issued = object.__new__(ActiveLawyerIdentity)
    object.__setattr__(issued, "user_id", identity["id"])
    object.__setattr__(issued, "_issuer", _LAWYER_IDENTITY_ISSUER)
    return issued


def get_authenticated_lawyer_identity(user):
    if not getattr(user, "is_authenticated", False):
        return None
    return _issue_active_lawyer_identity(user)


def validate_active_lawyer_identity(identity):
    if (
        not isinstance(identity, ActiveLawyerIdentity)
        or getattr(identity, "_issuer", None) is not _LAWYER_IDENTITY_ISSUER
    ):
        return None
    active = User.objects.filter(
        pk=identity.user_id,
        role=User.Role.LAWYER,
        is_active=True,
    ).exists()
    return identity if active else None
