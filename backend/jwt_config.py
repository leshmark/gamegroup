"""Single source of truth for the JWT signing secret.

A known default is as good as no secret: anyone who knows it can forge JWTs
with arbitrary authorizations.  The backend therefore refuses to start — and
refuses to mint or accept tokens — unless JWT_PRIVATE_KEY is configured.
"""

import os

# JWT payload schema version, baked into every token as ``token_version``.
# Bump this whenever the claim schema changes (new required claims, payload
# reshaping) so tokens minted under the old schema are rejected with a 401
# that drives the logout/re-login flow, instead of failing confusingly
# downstream (e.g. 403s on group-scoped routes).  Tokens with no
# ``token_version`` claim at all — minted before this claim existed — are
# treated as stale the same way.
JWT_PAYLOAD_VERSION = 1

# Values that must never sign tokens: the old Python fallback and the old
# compose default.
_PLACEHOLDER_SECRETS = frozenset(
    {
        "your-secret-key-change-in-production",
        "00000000-0000-0000-0000-000000000000",
    }
)


class JWTConfig:
    """JWT signing-secret access.

    Project policy (owner rule 2026-12-07): no module-level (unbound)
    functions — this lives on a class and callers hold an instance
    (``JWTConfig().get_jwt_secret()``).
    """

    def get_jwt_secret(self) -> str:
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
