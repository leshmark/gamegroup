"""Single source of truth for the JWT signing secret.

A known default is as good as no secret: anyone who knows it can forge JWTs
with arbitrary authorizations.  The backend therefore refuses to start — and
refuses to mint or accept tokens — unless JWT_PRIVATE_KEY is configured.
"""

import os

# Values that must never sign tokens: the old Python fallback and the old
# compose default.
_PLACEHOLDER_SECRETS = frozenset(
    {
        "your-secret-key-change-in-production",
        "00000000-0000-0000-0000-000000000000",
    }
)


def get_jwt_secret() -> str:
    """Return the configured JWT signing secret.

    Raises:
        ValueError: If JWT_PRIVATE_KEY is unset, empty, or a known
            placeholder — a misconfigured deploy must fail loudly rather
            than silently sign tokens with a well-known key.
    """
    secret = os.getenv("JWT_PRIVATE_KEY", "")
    if not secret or secret in _PLACEHOLDER_SECRETS:
        raise ValueError(
            "JWT_PRIVATE_KEY is not configured (or is a known placeholder); "
            "refusing to run with a default signing secret"
        )
    return secret
