"""Shared test machinery for the backend suite.

Contains the in-memory ``FakeDatabaseService`` (backs every DB call the
routers and services make), ``TokenFactory`` (mints the same JWT shape the
real login flow bakes), ``Dataset`` (a small deterministic seed), and
``Harness`` (wires ``main.app`` to a fresh fake per test).

Policy note (owner rule 2026-12-07): every named function here is a method
on a class.

Import note: the suite runs as ``python -m pytest tests`` from the backend
directory, so the backend root (``main``, ``routers.*``, ``jwt_config``)
and this directory (``harness``) are both importable by name.
"""

import importlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import jwt as pyjwt
from starlette.testclient import TestClient

import main as main_module
from jwt_config import JWT_PAYLOAD_VERSION

# ``import routers.auth.router as x`` would grab the package __init__'s
# rebinding of the name (an APIRouter), not the module — importlib gives
# the real module object regardless of __init__ attribute shadowing.
admin_router_module = importlib.import_module("routers.admin.router")
auth_router_module = importlib.import_module("routers.auth.router")
game_router_module = importlib.import_module("routers.game.router")
# game_night's *live* handler is built in its package __init__
# (``_router_instance``), not the module-level ``_handler`` in router.py.
game_night_package = importlib.import_module("routers.game_night")


class Ids:
    """Deterministic UUIDs reused across the suite (never random, so
    assertions and debug output stay stable run to run)."""

    DEFAULT_GROUP = "00000000-0000-4000-8000-000000000001"
    OTHER_GROUP = "00000000-0000-4000-8000-000000000002"
    GAME_CAT = "00000000-0000-4000-8000-000000000101"
    GAME_ELDORADO = "00000000-0000-4000-8000-000000000102"
    SESSION_1 = "00000000-0000-4000-8000-000000000201"
    COMMENT_1 = "00000000-0000-4000-8000-000000000301"
    VOTE_ADMIN = "00000000-0000-4000-8000-000000000401"
    VOTE_OWNER = "00000000-0000-4000-8000-000000000402"
    VOTE_OLD = "00000000-0000-4000-8000-000000000403"


class Emails:
    """Fixture identities; memberships live in Dataset.build()."""

    ADMIN = "admin@example.com"
    GROUPS_ADMIN = "groupsadmin@example.com"
    CONTRIBUTOR = "contrib@example.com"
    VIEWER = "viewer@example.com"
    OWNER = "owner@example.com"
    OUTSIDER = "outsider@example.com"


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = []

    def execute(self, query, params=None):
        self.connection.executed.append((str(query), params))
        self.rows = self.connection.db.next_sql_results()

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, db):
        self.db = db
        self.executed = []

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.db.commits += 1

    def close(self):
        pass


class FakeDatabaseService:
    """In-memory stand-in for ``DatabaseService``.

    ``read_table`` supports the subset of behaviour the routers/services
    actually use: filter ops (=, !=, >, >=, <, <=, IN, IS NULL,
    IS NOT NULL), columns projection, sorting, offset/limit, search, and
    count_only.  ``upsert_records`` matches an existing row by the key
    fields (mirroring the real ON CONFLICT semantics) or inserts with a
    generated external_id.  ``delete_records`` accepts either an
    external_id string or a criteria dict, and reproduces the real
    "No record found…" error strings the admin router greps for.

    Endpoints that bypass read_table and run raw SQL go through
    ``get_connection``; canned result sets are queued with ``queue_sql``
    and each ``cursor.execute()`` pops the next one (empty list when the
    queue is exhausted).
    """

    def __init__(self):
        self.tables = {}
        self.sql_queue = []
        self.executed_sql = []
        self.commits = 0
        self.upsert_calls = []
        self.delete_calls = []

    # -- seeding / inspection -------------------------------------------------

    def seed_table(self, name, rows):
        self.tables[name] = [dict(row) for row in rows]

    def rows(self, name):
        """Live row list for assertions (mutations from the code under test
        are visible here)."""
        return self.tables.setdefault(name, [])

    def queue_sql(self, *result_sets):
        """Queue result sets consumed by successive cursor.execute() calls."""
        for rs in result_sets:
            self.sql_queue.append(list(rs))

    def next_sql_results(self):
        return self.sql_queue.pop(0) if self.sql_queue else []

    # -- DatabaseService surface ----------------------------------------------

    def get_connection(self):
        conn = FakeConnection(self)
        self.executed_sql.append(conn)
        return conn

    def initialize_database(self):
        pass

    def read_table(
        self,
        table_name,
        filter_criteria=None,
        columns=None,
        sort_by=None,
        sort_order="ASC",
        limit=None,
        offset=None,
        count_only=False,
        search_query=None,
        search_columns=None,
        group_by=None,
    ):
        rows = [dict(r) for r in self.tables.get(table_name, [])]
        for cond in filter_criteria or []:
            rows = [r for r in rows if self._matches(r, cond)]
        if search_query:
            needle = str(search_query).lower()
            cols = search_columns or []
            rows = [
                r
                for r in rows
                if any(needle in str(r.get(c, "")).lower() for c in cols)
            ]
        if sort_by:
            rows.sort(
                key=lambda r: (r.get(sort_by) is None, r.get(sort_by)),
                reverse=str(sort_order).upper() == "DESC",
            )
        if offset:
            rows = rows[offset:]
        if limit is not None:
            rows = rows[:limit]
        if columns:
            rows = [{k: r.get(k) for k in columns} for r in rows]
        if count_only:
            return len(rows)
        return rows

    def upsert_records(self, table_name, records, exclude_none=True):
        table = self.tables.setdefault(table_name, [])
        ids = []
        for key_fields, update_fields in records:
            if exclude_none:
                key_fields = {k: v for k, v in key_fields.items() if v is not None}
                update_fields = {k: v for k, v in update_fields.items() if v is not None}
            self.upsert_calls.append((table_name, dict(key_fields), dict(update_fields)))
            match = next((r for r in table if self._key_match(r, key_fields)), None)
            if match is not None:
                match.update(update_fields)
                ids.append(match.get("external_id", next(iter(key_fields.values()), None)))
            else:
                row = dict(key_fields)
                row.update(update_fields)
                row.setdefault("external_id", str(uuid.uuid4()))
                table.append(row)
                ids.append(row["external_id"])
        return ids, []

    def delete_records(self, table_name, records):
        table = self.tables.setdefault(table_name, [])
        ids, errors = [], []
        for identifier in records:
            self.delete_calls.append((table_name, identifier))
            if isinstance(identifier, dict):
                match = next((r for r in table if self._key_match(r, identifier)), None)
                if match is None:
                    errors.append(
                        {
                            "identifier": identifier,
                            "error": f"No record found matching criteria: {identifier}",
                        }
                    )
                    continue
                table.remove(match)
                ids.append(match.get("external_id", next(iter(identifier.values()), None)))
            else:
                match = next(
                    (r for r in table if str(r.get("external_id")) == str(identifier)),
                    None,
                )
                if match is None:
                    errors.append(
                        {
                            "identifier": identifier,
                            "error": f"No record found with external_id {identifier}",
                        }
                    )
                    continue
                table.remove(match)
                ids.append(match.get("external_id"))
        return ids, errors

    # -- internals --------------------------------------------------------------

    def _key_match(self, row, key_fields):
        if not key_fields:
            return False
        return all(
            row.get(k) == v or str(row.get(k)) == str(v) for k, v in key_fields.items()
        )

    def _matches(self, row, cond):
        col = cond.get("col")
        op = str(cond.get("op", "=")).upper()
        val = cond.get("val")
        cell = row.get(col)
        if op == "IS NULL":
            return cell is None
        if op == "IS NOT NULL":
            return cell is not None
        if cell is None:
            return False
        if op == "=":
            return cell == val or str(cell) == str(val)
        if op == "!=":
            return not (cell == val or str(cell) == str(val))
        if op == "IN":
            return any(cell == v or str(cell) == str(v) for v in (val or []))
        if op == ">":
            return cell > val
        if op == ">=":
            return cell >= val
        if op == "<":
            return cell < val
        if op == "<=":
            return cell <= val
        if op == "ILIKE":
            return str(val).strip("%").lower() in str(cell).lower()
        raise AssertionError(f"FakeDatabaseService: unsupported op {op!r}")


class Dataset:
    """The deterministic seed every test starts from."""

    @staticmethod
    def build(fake):
        now = datetime.now(timezone.utc)

        fake.seed_table(
            "game_groups",
            [
                {
                    "external_id": Ids.DEFAULT_GROUP,
                    "name": "Default",
                    "description": "Default group",
                    "image_content_type": "image/png",
                    "image": b"\x89PNG\x1a\x0a",
                    "created_at": now,
                },
                {
                    "external_id": Ids.OTHER_GROUP,
                    "name": "Other",
                    "description": None,
                    "image_content_type": None,
                    "image": None,
                    "created_at": now,
                },
            ],
        )

        fake.seed_table(
            "users",
            [
                {"email": Emails.ADMIN, "username": "Admin User", "external_id": str(uuid.uuid4())},
                {"email": Emails.GROUPS_ADMIN, "username": "Groups Admin", "external_id": str(uuid.uuid4())},
                {"email": Emails.CONTRIBUTOR, "username": "Contrib User", "external_id": str(uuid.uuid4())},
                {"email": Emails.VIEWER, "username": "View User", "external_id": str(uuid.uuid4())},
                {"email": Emails.OWNER, "username": "Owner User", "external_id": str(uuid.uuid4())},
                {"email": Emails.OUTSIDER, "username": "Outsider", "external_id": str(uuid.uuid4())},
            ],
        )

        fake.seed_table(
            "game_group_users",
            [
                {"game_group_external_id": Ids.DEFAULT_GROUP, "user_email": Emails.ADMIN, "authorizations": "is_admin"},
                {"game_group_external_id": Ids.DEFAULT_GROUP, "user_email": Emails.GROUPS_ADMIN, "authorizations": "is_groups_admin"},
                {"game_group_external_id": Ids.DEFAULT_GROUP, "user_email": Emails.CONTRIBUTOR, "authorizations": "is_contributor"},
                {"game_group_external_id": Ids.DEFAULT_GROUP, "user_email": Emails.VIEWER, "authorizations": "is_viewer"},
                {"game_group_external_id": Ids.DEFAULT_GROUP, "user_email": Emails.OWNER, "authorizations": "is_viewer"},
                # Owner is also a plain member of the *other* group; nobody
                # seeded belongs to Other with elevated rights.
                {"game_group_external_id": Ids.OTHER_GROUP, "user_email": Emails.OWNER, "authorizations": "is_viewer"},
            ],
        )

        cat = {
            "external_id": Ids.GAME_CAT,
            "title": "Cat <b>Cafe</b> & Co",
            "min_players": 2,
            "max_players": 4,
            "bgg_rating": Decimal("5.4"),
            "description": "Tile-laying cafe game",
            "short_description": "Cafe",
            "tags": ["party"],
            "image_url": "https://example.com/cat.png",
            "bgg_link": "https://boardgamegeek.com/boardgame/1",
            "created_at": now,
        }
        eldorado = {
            "external_id": Ids.GAME_ELDORADO,
            "title": "The Quest for El Dorado",
            "min_players": 2,
            "max_players": 4,
            "bgg_rating": Decimal("8.1"),
            "description": "Race game",
            "short_description": "Race",
            "tags": ["race", "deckbuilding"],
            "image_url": "https://example.com/eldorado.png",
            "bgg_link": "https://boardgamegeek.com/boardgame/2",
            "created_at": now,
        }
        fake.seed_table("games", [cat, eldorado])
        # Mirror the games_with_users view (owner rule 2026-12-29): display
        # columns (owner, favorited_by, contributors) are username-keyed;
        # owner_email/contributor_email are the email-bearing join keys the
        # routes filter on but strip from every response.
        fake.seed_table(
            "games_with_users",
            [
                {
                    **cat,
                    "owner_email": Emails.OWNER,
                    "owner": "Owner User",
                    "contributor_email": Emails.CONTRIBUTOR,
                    "contributors": ["Contrib User"],
                    "favorited_by": ["View User"],
                },
                {
                    **eldorado,
                    "owner_email": Emails.OWNER,
                    "owner": "Owner User",
                    "contributor_email": None,
                    "contributors": None,
                    "favorited_by": None,
                },
            ],
        )

        fake.seed_table(
            "game_votes",
            [
                {
                    "external_id": Ids.VOTE_ADMIN,
                    "game_external_id": Ids.GAME_CAT,
                    "user_email": Emails.ADMIN,
                    "game_group_external_id": Ids.DEFAULT_GROUP,
                    "vote": 1,
                    "created_at": now,
                },
                {
                    "external_id": Ids.VOTE_OWNER,
                    "game_external_id": Ids.GAME_CAT,
                    "user_email": Emails.OWNER,
                    "game_group_external_id": Ids.DEFAULT_GROUP,
                    "vote": 1,
                    "created_at": now,
                },
                # 30 days old: outside the 14-day next-play vote window.
                {
                    "external_id": Ids.VOTE_OLD,
                    "game_external_id": Ids.GAME_ELDORADO,
                    "user_email": Emails.ADMIN,
                    "game_group_external_id": Ids.OTHER_GROUP,
                    "vote": 1,
                    "created_at": now - timedelta(days=30),
                },
            ],
        )

        fake.seed_table(
            "game_night_sessions",
            [
                {
                    "external_id": Ids.SESSION_1,
                    "session_date": now - timedelta(days=1),
                    "location": "Clubhouse",
                    "notes": None,
                    "logged_by": Emails.ADMIN,
                    "game_group_external_id": Ids.DEFAULT_GROUP,
                    "attendees": [Emails.ADMIN, Emails.VIEWER],
                    "games_played": [Ids.GAME_CAT],
                    "created_at": now - timedelta(days=1),
                }
            ],
        )

        fake.seed_table(
            "game_night_comments",
            [
                {
                    "external_id": Ids.COMMENT_1,
                    "comment_text": "Bring <script> snacks",
                    "author_email": Emails.VIEWER,
                    "display_name": "View User",
                    "game_group_external_id": Ids.DEFAULT_GROUP,
                    "created_at": now,
                }
            ],
        )

        fake.seed_table(
            "users_with_authorizations",
            [
                {
                    "email": Emails.VIEWER,
                    "username": "View User",
                    "authorizations": "is_viewer",
                    "created_at": now,
                }
            ],
        )

        fake.seed_table("auth_links", [])
        fake.seed_table("games_users", [])
        fake.seed_table("games_json", [])
        return fake


class TokenFactory:
    """Mints JWTs with the exact claim shape ``AuthService.create_jwt``
    bakes (flat ``authorizations`` union + per-group
    ``group_authorizations`` + ``token_version``)."""

    @staticmethod
    def mint(
        email,
        username="",
        authorizations=(),
        group_authorizations=None,
        token_version=JWT_PAYLOAD_VERSION,
        expires_in=timedelta(hours=1),
    ):
        now = datetime.now(timezone.utc)
        payload = {
            "email": email,
            "username": username,
            "exp": now + expires_in,
            "iat": now,
            "authorizations": sorted(authorizations),
            "group_authorizations": group_authorizations or {},
            "token_version": token_version,
        }
        return pyjwt.encode(payload, os.environ["JWT_PRIVATE_KEY"], algorithm="HS256")


class RecordingEmailService:
    """Stand-in for ``EmailService``: records sends, never touches SMTP."""

    def __init__(self):
        self.sent = []

    def send_auth_email(self, email, link):
        self.sent.append((email, link))


class Harness:
    """Wires the real ``main.app`` to a fresh ``FakeDatabaseService``.

    Each router handler builds its ``DatabaseService`` once at import time
    and hands the same instance to every service it constructs, so the
    fake is installed by assigning methods onto that instance
    (``handler.db_service.read_table = fake.read_table``) — no class
    patching, and per-test isolation falls out of using a fresh fake.
    (Named ``Harness`` rather than ``TestHarness`` so pytest doesn't try
    to collect it.)  ``TestClient`` is used without a ``with`` block on
    purpose: starlette 0.27 then skips lifespan startup, so
    ``initialize_database()`` never runs against a real Postgres.
    """

    def __init__(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.email_service = RecordingEmailService()

        auth_handler = auth_router_module._handler
        auth_handler.email_service = self.email_service
        for handler in (
            admin_router_module._handler,
            auth_handler,
            game_router_module._handler,
            game_night_package._router_instance,
        ):
            db = handler.db_service
            db.read_table = self.fake.read_table
            db.upsert_records = self.fake.upsert_records
            db.delete_records = self.fake.delete_records
            db.get_connection = self.fake.get_connection
            db.initialize_database = self.fake.initialize_database

        self.client = TestClient(main_module.app)

    def headers_for(self, email, username=None):
        """Authorization header whose token mirrors what login would bake
        for *email*, derived from the seeded membership rows."""
        memberships = [
            r for r in self.fake.rows("game_group_users") if r["user_email"] == email
        ]
        group_authorizations = {}
        for row in memberships:
            roles = [a.strip() for a in (row.get("authorizations") or "").split(",") if a.strip()]
            group_authorizations.setdefault(str(row["game_group_external_id"]), []).extend(roles)
        union = sorted({role for roles in group_authorizations.values() for role in roles})
        user = next((u for u in self.fake.rows("users") if u["email"] == email), None)
        token = TokenFactory.mint(
            email,
            username if username is not None else (user or {}).get("username", ""),
            union,
            group_authorizations,
        )
        return {"Authorization": f"Bearer {token}"}
