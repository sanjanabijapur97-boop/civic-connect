"""Test-only account provisioning for the isolated Flask test databases."""

import os
from unittest.mock import patch

from app import create_app


TEST_ACCOUNT_ENV = {
    "CIVIC_ADMIN_EMAIL": "admin@civicconnect.local",
    "CIVIC_ADMIN_PASSWORD": "TestAdminPass123",
    "CIVIC_CITIZEN_EMAIL": "citizen@civicconnect.local",
    "CIVIC_CITIZEN_PASSWORD": "TestCitizenPass123",
    "CIVIC_STAFF_PUBLIC_TRANSPORT_EMAIL": "staff.transport@civicconnect.local",
    "CIVIC_STAFF_PUBLIC_TRANSPORT_PASSWORD": "TestStaffPass123",
    "CIVIC_STAFF_SANITATION_EMAIL": "staff.sanitation@civicconnect.local",
    "CIVIC_STAFF_SANITATION_PASSWORD": "TestStaffPass123",
    "CIVIC_STAFF_ELECTRICITY_EMAIL": "staff.electricity@civicconnect.local",
    "CIVIC_STAFF_ELECTRICITY_PASSWORD": "TestStaffPass123",
    "CIVIC_STAFF_WATER_EMAIL": "staff.water@civicconnect.local",
    "CIVIC_STAFF_WATER_PASSWORD": "TestStaffPass123",
    "CIVIC_STAFF_OTHER_EMAIL": "staff.other@civicconnect.local",
    "CIVIC_STAFF_OTHER_PASSWORD": "TestStaffPass123",
}


def create_test_app(config, env_overrides=None, provision_test_accounts=True):
    """Provision known fake users only into the caller's temporary test database."""
    account_env = {
        **(TEST_ACCOUNT_ENV if provision_test_accounts else {}),
        **(env_overrides or {}),
    }
    with patch.dict(os.environ, account_env, clear=not provision_test_accounts):
        return create_app(config)
