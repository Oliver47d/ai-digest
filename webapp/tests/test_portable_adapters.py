"""Public identity/storage adapter tests, no production accounts or network."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app import identity
from app.clouddb import Client, CloudDBError, _condition


class PortableIdentityTests(unittest.TestCase):
    def setUp(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.config = patch.dict(
            os.environ,
            {
                "AUTH_ISSUER": "https://issuer.example.org",
                "AUTH_AUDIENCE": "offline-test",
                "AUTH_JWKS_URL": "https://issuer.example.org/jwks",
                "INTEL_MEMBER_ROLES": '{"editor.fixture":"admin"}',
            },
            clear=True,
        )
        self.config.start()
        self.addCleanup(self.config.stop)
        self.jwks = patch("app.identity._jwks_client")
        mock = self.jwks.start()
        self.addCleanup(self.jwks.stop)
        mock.return_value.get_signing_key_from_jwt.return_value = SimpleNamespace(
            key=self.key.public_key()
        )

    def token(self, **changes):
        claims = {
            "sub": "editor.fixture",
            "iss": "https://issuer.example.org",
            "aud": "offline-test",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=2),
            **changes,
        }
        return jwt.encode(claims, self.key, algorithm="RS256")

    def test_valid_subject_role(self):
        result = identity.principal_from_headers(
            {"authorization": "Bearer " + self.token()}
        )
        self.assertEqual(result.role, "admin")

    def test_wrong_audience_and_expiry_rejected(self):
        for token in (self.token(aud="wrong"), self.token(exp=1)):
            with self.assertRaises(HTTPException) as error:
                identity.principal_from_headers({"authorization": "Bearer " + token})
            self.assertEqual(error.exception.status_code, 401)

    def test_signature_not_just_payload(self):
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        claims = {
            "sub": "editor.fixture",
            "iss": "https://issuer.example.org",
            "aud": "offline-test",
            "exp": 9999999999,
        }
        token = jwt.encode(claims, other_key, algorithm="RS256")
        with self.assertRaises(HTTPException) as error:
            identity.principal_from_headers({"authorization": "Bearer " + token})
        self.assertEqual(error.exception.status_code, 401)

    def test_unknown_member_and_no_default_admin(self):
        with self.assertRaises(HTTPException) as error:
            identity.principal_from_headers(
                {"authorization": "Bearer " + self.token(sub="unknown")}
            )
        self.assertEqual(error.exception.status_code, 403)
        with patch.dict(os.environ, {"INTEL_MEMBER_ROLES": "{}"}):
            with self.assertRaises(HTTPException):
                identity.principal_from_headers(
                    {"authorization": "Bearer " + self.token()}
                )

    def test_no_config_no_bypass(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as error:
                identity.principal_from_headers({"authorization": "Bearer anything"})
            self.assertEqual(error.exception.status_code, 503)


class PortableStorageTests(unittest.TestCase):
    def test_no_configuration_no_connection(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("psycopg.connect") as connect,
        ):
            with self.assertRaises(CloudDBError):
                Client().capabilities()
            connect.assert_not_called()

    def test_filter_values_are_bound_not_sql(self):
        clause, params = _condition(
            {"field": "tenant", "operator": "eq", "value": "offline'value"}
        )
        self.assertEqual(params, ["offline'value"])
        self.assertNotIn("offline", clause.as_string())

    def test_bad_table_field_and_empty_update_refused(self):
        for operation in (
            lambda: Client().query("not_allowed", {}),
            lambda: _condition({"field": "bad;field", "operator": "eq", "value": "x"}),
            lambda: Client().update_records("intel_runs", {"data": {"status": "sent"}}),
        ):
            with self.assertRaises(CloudDBError):
                operation()

    def test_only_expected_upsert_unique_key(self):
        with self.assertRaises(CloudDBError):
            Client().upsert_records(
                "intel_sources", {"conflict_fields": ["source_id"], "records": [{}]}
            )


if __name__ == "__main__":
    unittest.main()
