from app.core.config import Settings

STAFF_TOKEN = "staff-test-token-" + "s" * 32
STAFF_READ_ONLY_TOKEN = "staff-readonly-token-" + "r" * 32
PARTNER_KEY = "partner-test-key-" + "p" * 32
SIGNING_SECRET = "signing-test-secret-" + "g" * 32
FINGERPRINT_SECRET = "fingerprint-test-secret-" + "f" * 32


def build_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "staff_credentials": [
            {
                "key_id": "staff-demo",
                "secret": STAFF_TOKEN,
                "scopes": ["console:read", "risk:review", "appeal:review"],
            },
            {
                "key_id": "staff-readonly",
                "secret": STAFF_READ_ONLY_TOKEN,
                "scopes": ["console:read"],
            },
        ],
        "partner_credentials": [
            {"key_id": "partner-demo", "secret": PARTNER_KEY, "scopes": ["risk:check"]},
        ],
        "signing_secret": SIGNING_SECRET,
        "entity_fingerprint_secret": FINGERPRINT_SECRET,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)
