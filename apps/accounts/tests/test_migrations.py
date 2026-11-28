from importlib import import_module

from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.state import ProjectState
from django.test import SimpleTestCase

rollback_guard = import_module(
    "apps.accounts.migrations.0004_prevent_totp_security_state_downgrade"
)


class TotpRollbackGuardMigrationTests(SimpleTestCase):
    def test_security_state_guard_cannot_be_reversed(self):
        migration = rollback_guard.Migration(
            "0004_prevent_totp_security_state_downgrade",
            "accounts",
        )
        with self.assertRaises(IrreversibleError):
            migration.unapply(ProjectState(), None)
