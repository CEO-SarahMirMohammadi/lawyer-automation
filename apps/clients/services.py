from dataclasses import dataclass, field
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.accounts.phone import normalize_mobile
from apps.clients.models import ClientProfile


class RegistrationProfileLinkUnavailable(Exception):
    pass


_CASE_PROFILE_REFERENCE_ISSUER = object()


@dataclass(frozen=True, init=False)
class CaseClientProfileReference:
    profile_id: UUID
    _issuer: object = field(repr=False, compare=False)

    def __init__(self, *args, **kwargs):
        raise TypeError("CaseClientProfileReference instances are issued by Clients.")


@dataclass(frozen=True)
class CaseClientProfileChoice:
    profile_id: UUID
    full_name: str


def _active_client_identity(identity):
    from apps.accounts.selectors import (
        validate_active_client_identity,
    )

    verified_identity = validate_active_client_identity(identity)
    if verified_identity is None:
        raise PermissionDenied
    return verified_identity


def _active_lawyer_identity(identity):
    from apps.accounts.selectors import validate_active_lawyer_identity

    verified_identity = validate_active_lawyer_identity(identity)
    if verified_identity is None:
        raise PermissionDenied
    return verified_identity


def resolve_case_client_profile(profile_id, *, identity):
    _active_lawyer_identity(identity)
    profile_id = ClientProfile.objects.filter(pk=profile_id).values_list(
        "pk",
        flat=True,
    ).first()
    if profile_id is None:
        raise ClientProfile.DoesNotExist
    reference = object.__new__(CaseClientProfileReference)
    object.__setattr__(reference, "profile_id", profile_id)
    object.__setattr__(reference, "_issuer", _CASE_PROFILE_REFERENCE_ISSUER)
    return reference


def list_case_client_profiles(*, identity):
    _active_lawyer_identity(identity)
    return tuple(
        CaseClientProfileChoice(profile_id=profile_id, full_name=full_name)
        for profile_id, full_name in ClientProfile.objects.order_by(
            "full_name",
            "pk",
        ).values_list("pk", "full_name")
    )


def validate_case_client_profile_reference(reference, *, identity):
    _active_lawyer_identity(identity)
    if (
        not isinstance(reference, CaseClientProfileReference)
        or getattr(reference, "_issuer", None) is not _CASE_PROFILE_REFERENCE_ISSUER
    ):
        raise PermissionDenied
    profile_id = ClientProfile.objects.filter(
        pk=reference.profile_id,
    ).values_list("pk", flat=True).first()
    if profile_id is None:
        raise ClientProfile.DoesNotExist
    return reference


def create_client_profile(*, identity, full_name, contact_email=""):
    with transaction.atomic():
        verified_identity = _active_client_identity(identity)
        profile = ClientProfile(
            user_id=verified_identity.user_id,
            full_name=full_name,
            contact_email=contact_email,
        )
        profile.full_clean()
        profile.save()
    return profile


def get_registration_profile_id(mobile):
    normalized = normalize_mobile(mobile)
    return (
        ClientProfile.objects.filter(
            user__isnull=True,
            registration_mobile=normalized,
        )
        .values_list("pk", flat=True)
        .first()
    )


def link_registration_profile(profile_id, *, identity):
    with transaction.atomic():
        verified_identity = _active_client_identity(identity)
        normalized = normalize_mobile(verified_identity.mobile)
        updated = ClientProfile.objects.filter(
            pk=profile_id,
            user__isnull=True,
            registration_mobile=normalized,
        ).update(
            user_id=verified_identity.user_id,
            registration_mobile=None,
            updated_at=timezone.now(),
        )
        if updated != 1:
            raise RegistrationProfileLinkUnavailable
        return ClientProfile.objects.get(pk=profile_id)


def get_own_profile(identity):
    verified_identity = _active_client_identity(identity)
    try:
        return ClientProfile.objects.get(user_id=verified_identity.user_id)
    except ClientProfile.DoesNotExist as error:
        raise PermissionDenied from error


def update_own_profile(identity, *, full_name, contact_email):
    with transaction.atomic():
        verified_identity = _active_client_identity(identity)
        profile = ClientProfile.objects.select_for_update().filter(
            user_id=verified_identity.user_id,
        ).first()
        if profile is None:
            raise PermissionDenied
        profile.full_name = full_name
        profile.contact_email = contact_email
        profile.full_clean()
        profile.save(update_fields=("full_name", "contact_email", "updated_at"))
    return profile
