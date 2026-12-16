"""Environment-controlled feature flags.

Single source of truth for every ``FEATURE_*`` switch so routes, services,
and the public ``GET /api/v1/auth/feature-flags`` endpoint read the same
values.  Parsing follows the ``FLARESOLVERR_ENABLED`` convention
(backend/routers/game/bgg_scraper.py): the env value is trimmed and
lowercased, and anything other than ``1/true/yes/on`` means OFF; an unset
variable falls back to the flag's default.  Flags are read per request, so
changing one only needs a container recreate — no code change.
"""

import os


class FeatureFlags:
    """Feature-flag accessors.  Staticmethods only — the flags live in the
    environment, there is no instance state to hold."""

    # Default for FEATURE_PIN_LOGIN: on, preserving existing behavior.
    PIN_LOGIN_DEFAULT = "true"

    @staticmethod
    def pin_login_enabled() -> bool:
        """True (default) keeps the PIN backup login available; false hides
        the login page's "PIN Backup" tab and makes the set-pin /
        login-with-pin endpoints return 404 like routes that don't exist."""
        raw = os.getenv("FEATURE_PIN_LOGIN", FeatureFlags.PIN_LOGIN_DEFAULT)
        return raw.strip().lower() in ("1", "true", "yes", "on")
