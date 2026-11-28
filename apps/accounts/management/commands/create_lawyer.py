from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from apps.accounts.models import User
from apps.accounts.phone import normalize_mobile
from apps.accounts.security import encryption_key


class Command(BaseCommand):
    help = "Create the installation's lawyer account."

    def handle(self, *args, **options):
        try:
            encryption_key()
        except ImproperlyConfigured as error:
            raise CommandError(str(error)) from error

        try:
            mobile = normalize_mobile(input("Lawyer mobile: "))
        except ValidationError as error:
            raise CommandError("A valid lawyer mobile is required.") from error

        password = getpass("Password: ")
        confirmation = getpass("Password (again): ")
        if not password:
            raise CommandError("A non-empty password is required.")
        if password != confirmation:
            raise CommandError("The passwords did not match.")

        user = User(mobile=mobile, role=User.Role.LAWYER, is_staff=True)
        try:
            validate_password(password, user=user)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error

        try:
            User.objects.create_superuser(mobile=mobile, password=password)
        except IntegrityError as error:
            raise CommandError("A user with that mobile already exists.") from error
        except ValidationError as error:
            raise CommandError("The lawyer account could not be created.") from error

        self.stdout.write(self.style.SUCCESS("Lawyer account created."))
