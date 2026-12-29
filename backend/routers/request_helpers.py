"""Shared request helpers used by multiple routers."""

from decimal import Decimal

from fastapi import Request


class RequestHelpers:
    """Stateless helpers shared by multiple routers.

    Project policy (owner rule 2026-12-07): no module-level (unbound)
    functions — every function is a method on a class.  Routers hold a
    ``RequestHelpers`` instance (``self.request_helpers``) and call these
    through it.
    """

    def rows_decimals_to_float(self, rows):
        """Return a copy of database rows with Decimal values converted to float.

        Response models type raw view rows as ``Dict[str, Any]``, and pydantic v2
        serializes ``Decimal`` inside ``Any`` fields as a JSON **string** — the
        old untyped path (jsonable_encoder) emitted a float.  The frontend formats
        ``bgg_rating`` with ``:.1f`` (game_card.py), which raises on a str.  Only
        ``bgg_rating`` is DECIMAL today, but the helper covers every column.
        """
        return [
            {k: (float(v) if isinstance(v, Decimal) else v) for k, v in row.items()}
            for row in rows
        ]

    # Columns that carry email addresses in raw view/table rows read by
    # non-auth, non-admin routes.  They exist for server-side joins/filters
    # (owner_email IN member_emails) or are stored data-layer keys, but must
    # never be serialized to clients (owner rule 2026-12-29: emails are
    # exposed only by auth/admin routes, and only where expressly needed).
    EMAIL_FIELDS = frozenset(
        {
            "owner_email",
            "contributor_email",
            "attendees",
            "logged_by",
            "author_email",
            "user_email",
        }
    )

    def strip_email_fields(self, rows, fields=None):
        """Return database rows with email-bearing keys removed.

        Applied at the route boundary *after* the read, so neither a client's
        ``columns=`` selection nor a future view column can put an email on
        the wire from a non-auth/non-admin route.  Filtering happens on the
        raw rows (filters run server-side against the DB, where the columns
        still exist), so filtering/sorting on these columns still works.
        """
        drop = self.EMAIL_FIELDS if fields is None else frozenset(fields)
        return [{k: v for k, v in row.items() if k not in drop} for row in rows]

    def extract_base_url(self, request: Request) -> str:
        """Reconstruct the public base URL the magic link should point at.

        Honours the X-Forwarded-* headers nginx sets on the /api proxy; a
        forwarded host of localhost/127.0.0.1 (a direct dev call) falls back to
        the request's own host with the forwarded port.
        """
        forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        forwarded_host = request.headers.get("x-forwarded-host", request.url.hostname)
        forwarded_port = request.headers.get("x-forwarded-port")
        if forwarded_host and forwarded_host in ("localhost", "127.0.0.1"):
            forwarded_host = request.url.hostname
            return f"{forwarded_proto}://{forwarded_host}:{forwarded_port}"
        return f"{forwarded_proto}://{forwarded_host}"
