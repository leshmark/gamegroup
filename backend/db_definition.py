import logging
import os

import psycopg2


class DatabaseDefinition:
    """Handles database schema creation and initialization"""

    def __init__(self, db_service):
        """
        Initialize database definition handler

        Args:
            db_service: DatabaseService instance to use for connections
        """
        self.db_service = db_service
        self.logger = logging.getLogger(__name__)

    def initialize(self):
        """Create all database tables and seed initial data"""
        self.logger.info("Initializing database schema...")
        self.create_auth_links_table()
        self.create_users_table()
        self.initialize_users_table()
        self.create_games_table()
        self.create_games_json_table()
        # Game groups: the seeded Default group's external id is needed to seed
        # the default memberships below.
        self.create_game_groups_table()
        self.initialize_game_groups_table()
        self.seed_default_group_image()
        self.create_game_group_users_table()
        default_group_external_id = self.get_default_game_group_external_id()
        self.initialize_game_group_users_table(default_group_external_id)
        self.create_game_votes_table()
        self.create_game_night_sessions_table()
        self.create_game_night_comments_table()
        self.create_games_users_table()
        # One-shot repair of historical free-text values in games_users.user_email
        # (runs after user seeding so accounts added via INITIAL_USERS resolve).
        self.migrate_games_users_emails()
        # Read-compatibility view exposing the moved user fields alongside games.
        self.create_games_with_users_view()
        # Read-compatibility view exposing the moved authorizations alongside users.
        self.create_users_with_authorizations_view()
        self.logger.info("Database schema initialization complete.")

    def create_auth_links_table(self):
        """Create the auth_links table for storing one-time authentication tokens"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS auth_links (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            token VARCHAR(255) UNIQUE NOT NULL,
            email VARCHAR(255) NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMPTZ NOT NULL,
            used BOOLEAN DEFAULT FALSE,
            used_at TIMESTAMPTZ,
            one_time_link BOOLEAN DEFAULT TRUE
        );
        
        CREATE INDEX IF NOT EXISTS idx_auth_links_token ON auth_links(token);
        CREATE INDEX IF NOT EXISTS idx_auth_links_email ON auth_links(email);
        CREATE INDEX IF NOT EXISTS idx_auth_links_expires_at ON auth_links(expires_at);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("auth_links table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating auth_links table")
            raise
        finally:
            conn.close()

    def create_games_table(self):
        """Create the games table for storing game library information"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS games (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            title VARCHAR(255) NOT NULL,
            min_players INTEGER NOT NULL,
            max_players INTEGER NOT NULL,
            description TEXT,
            short_description VARCHAR(2000),
            tags TEXT[],
            image_url VARCHAR(25000),
            bgg_link VARCHAR(500),
            rules_link VARCHAR(500),
            bgg_rating DECIMAL(3, 2) DEFAULT 0.0,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP

        );
        
        CREATE INDEX IF NOT EXISTS idx_games_title ON games(title);
        CREATE INDEX IF NOT EXISTS idx_games_bgg_link ON games(bgg_link);
        CREATE INDEX IF NOT EXISTS idx_games_tags ON games USING GIN(tags);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("games table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating games table")
            raise
        finally:
            conn.close()

    def create_games_json_table(self):
        """Create the games_json table for storing raw JSON data from BGG"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS games_json (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            bgg_id INTEGER UNIQUE NOT NULL,
            title VARCHAR(255) NOT NULL,
            json_data TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );
        """
        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("games_json table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating game_json table")
            raise
        finally:
            conn.close()

    def create_users_table(self):
        """Create the users table for storing user information"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS users (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            username VARCHAR(255) UNIQUE NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            pin_hash TEXT,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
        CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("users table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating users table")
            raise
        finally:
            conn.close()

    # Authorizations an INITIAL_USERS entry may grant; anything else is
    # ignored with a warning so a typo in the env can't invent a role.
    _SEEDABLE_AUTHORIZATIONS = (
        "is_viewer",
        "is_contributor",
        "is_admin",
        "is_groups_admin",
    )

    def _parse_initial_users(self):
        """Parse the ``INITIAL_USERS`` env var into seed entries.

        Format: ``email:username:role,role;email:username:role`` — entries are
        separated by ``;`` and each entry's three colon-separated parts are
        email, username, and a comma-separated authorization list (joined back
        with ``,`` because that is how ``game_group_users.authorizations`` is
        stored and what the JWT consumes).  Malformed entries are skipped with
        a warning; unknown role names are dropped with a warning.  Unset or
        empty means no user seeding at all — the account list is deliberately
        not hardcoded in the repo (see .env.example).
        """
        raw = os.environ.get("INITIAL_USERS", "").strip()
        if not raw:
            return []
        parsed = []
        for entry in raw.split(";"):
            entry = entry.strip()
            if not entry:
                continue
            parts = [part.strip() for part in entry.split(":")]
            if len(parts) != 3 or not parts[0] or not parts[1]:
                self.logger.warning(
                    f"Ignoring malformed INITIAL_USERS entry {entry!r}; "
                    "expected email:username:role,role"
                )
                continue
            roles = [role.strip() for role in parts[2].split(",") if role.strip()]
            unknown = [role for role in roles if role not in self._SEEDABLE_AUTHORIZATIONS]
            if unknown:
                self.logger.warning(
                    f"Ignoring unknown authorizations {unknown} in "
                    f"INITIAL_USERS entry {entry!r}"
                )
            roles = [role for role in roles if role in self._SEEDABLE_AUTHORIZATIONS]
            parsed.append(
                {
                    "email": parts[0],
                    "username": parts[1],
                    "authorizations": ",".join(roles),
                }
            )
        return parsed

    def initialize_users_table(self):
        """Seed the users table with the accounts listed in INITIAL_USERS
        (see _parse_initial_users); with the variable unset nothing is seeded.

        Authorizations are not seeded here — they live on the
        ``game_group_users`` membership row (see
        initialize_game_group_users_table).
        """
        initial_users = self._parse_initial_users()
        if not initial_users:
            self.logger.info("INITIAL_USERS not set; skipping user seeding")
            return
        # Format: List of tuples (key_fields, update_fields)
        # key_fields are used to find existing records (email is unique)
        # update_fields contain the values to insert/update
        users = [
            (
                {"email": u["email"]},  # key fields to locate record
                {"username": u["username"]},
            )
            for u in initial_users
        ]
        successful_ids, errors = self.db_service.upsert_records("users", users)

        if errors:
            self.logger.warning(f"Errors during user initialization: {errors}")

        self.logger.info(f"Initialized {len(successful_ids)} users successfully")

    def create_game_votes_table(self):
        """Create the game_votes table for storing user votes on games.

        ``game_group_external_id`` is a soft link to ``game_groups.external_id``
        and has no default: the REST layer always resolves the group (omitted
        external ids fall back to the seeded Default group) before inserting.
        """
        create_table_query = """
        CREATE TABLE IF NOT EXISTS game_votes (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            game_external_id UUID NOT NULL,
            user_email VARCHAR(255) NOT NULL,
            vote INTEGER NOT NULL,
            game_group_external_id UUID NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_game_votes_user_email ON game_votes(user_email);
        CREATE INDEX IF NOT EXISTS idx_game_votes_created_at ON game_votes(created_at);
        CREATE INDEX IF NOT EXISTS idx_game_votes_game_external_id ON game_votes(game_external_id);
        CREATE INDEX IF NOT EXISTS idx_game_votes_game_group_external_id
            ON game_votes(game_group_external_id);
        -- One vote per user per game per group.
        CREATE UNIQUE INDEX IF NOT EXISTS idx_game_votes_group_user_game
            ON game_votes(game_group_external_id, user_email, game_external_id);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("game_votes table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating game_votes table")
            raise
        finally:
            conn.close()

    def create_game_night_sessions_table(self):
        """Create the game_night_sessions table for recording when games were played"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS game_night_sessions (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            session_date TIMESTAMPTZ NOT NULL,
            location VARCHAR(500),
            games_played UUID[],
            notes TEXT,
            attendees TEXT[],
            game_group_external_id UUID NOT NULL,
            logged_by VARCHAR(255) NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_game_night_sessions_date ON game_night_sessions(session_date);
        CREATE INDEX IF NOT EXISTS idx_game_night_sessions_logged_by ON game_night_sessions(logged_by);
        CREATE INDEX IF NOT EXISTS idx_game_night_sessions_game_group_external_id
            ON game_night_sessions(game_group_external_id);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("game_night_sessions table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating game_night_sessions table")
            raise
        finally:
            conn.close()

    def create_game_night_comments_table(self):
        """Create the game_night_comments table for upcoming session discussion posts"""
        create_table_query = """
        CREATE TABLE IF NOT EXISTS game_night_comments (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            comment_text TEXT NOT NULL,
            author_email VARCHAR(255) NOT NULL,
            display_name VARCHAR(255) NOT NULL,
            game_group_external_id UUID NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_game_night_comments_author ON game_night_comments(author_email);
        CREATE INDEX IF NOT EXISTS idx_game_night_comments_created_at ON game_night_comments(created_at);
        CREATE INDEX IF NOT EXISTS idx_game_night_comments_game_group_external_id
            ON game_night_comments(game_group_external_id);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("game_night_comments table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating game_night_comments table")
            raise
        finally:
            conn.close()

    def create_game_groups_table(self):
        """Create the game_groups table.

        ``game_groups`` is an addressable entity, so like every other entity
        table its primary key is the ``external_id`` (uuidv7) — the legacy
        integer ``id`` was removed by the one-off 2026-12-03 migration
        (applied to dev and prod, since retired from the repo).  There is
        deliberately
        no ``is_default`` flag: the Default
        group is just a row seeded by name (see initialize_game_groups_table),
        and ``UNIQUE(name)`` makes that seed an idempotent upsert.

        ``image`` holds the uploaded logo bytes (BYTEA);
        ``image_content_type`` records the MIME type and doubles as the
        "has an image" flag the list endpoints expose without shipping the
        bytes themselves.
        """
        create_table_query = """
        CREATE TABLE IF NOT EXISTS game_groups (
            external_id UUID NOT NULL PRIMARY KEY DEFAULT uuidv7(),
            name VARCHAR(255) UNIQUE NOT NULL,
            description TEXT,
            image BYTEA,
            image_content_type VARCHAR(64),
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_game_groups_name ON game_groups(name);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("game_groups table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception("Error creating game_groups table")
            raise
        finally:
            conn.close()

    def initialize_game_groups_table(self):
        """Seed the game_groups table with the Default group.

        Mirrors initialize_users_table(): the group is looked up by its UNIQUE
        ``name``, so re-running initialize() never creates a duplicate.  The
        Default group is the deterministic home for votes, sessions and
        comments inserted without an explicit group (the REST layer resolves
        an omitted group to this row's ``external_id``).
        """
        groups = [
            (
                {"name": "Default"},  # key field to locate record (UNIQUE name)
                {"description": "Default game group for pre-existing records"},
            ),
        ]
        successful_ids, errors = self.db_service.upsert_records(
            "game_groups", groups
        )

        if errors:
            self.logger.warning(f"Errors during game group initialization: {errors}")

        self.logger.info(
            f"Initialized {len(successful_ids)} game groups successfully"
        )

    def get_default_game_group_external_id(self):
        """Return the external (GUID7) id of the Default game group.

        Must be called after create_game_groups_table() +
        initialize_game_groups_table(); initialize_game_group_users_table()
        needs the id to seed the Default-group memberships.
        """
        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT external_id FROM game_groups WHERE name = %s",
                    ("Default",),
                )
                row = cursor.fetchone()
                if not row:
                    raise RuntimeError(
                        "Default game group is missing; "
                        "initialize_game_groups_table() must run first"
                    )
                return row[0]
        finally:
            conn.close()

    def seed_default_group_image(self):
        """Initialize the Default group's image to the site logo.

        Runs only when the Default group has no image yet, so a
        groups-admin upload survives later initializations.  The asset ships
        with the backend image (a copy of the frontend site logo).
        """
        logo_path = os.path.join(os.path.dirname(__file__), "default_group_logo.png")
        if not os.path.exists(logo_path):
            self.logger.warning(f"Default group logo asset missing: {logo_path}")
            return
        with open(logo_path, "rb") as fh:
            logo_bytes = fh.read()

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE game_groups
                    SET image = %s, image_content_type = 'image/png'
                    WHERE name = 'Default' AND image IS NULL
                    """,
                    (psycopg2.Binary(logo_bytes),),
                )
                conn.commit()
                if cursor.rowcount:
                    self.logger.info(
                        "Seeded Default game group image from the site logo"
                    )
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error seeding Default group image")
            raise
        finally:
            conn.close()

    def create_game_group_users_table(self):
        """Create the game_group_users junction table (group membership).

        A membership row has no identity beyond the association, so there is no
        ``id``/``external_id`` surrogate: the composite primary key
        ``(game_group_external_id, user_email)`` *is* the identity and the dedup
        rule.  ``game_group_external_id`` is a soft link to
        game_groups.external_id and ``user_email`` a soft link to users.email —
        no FK constraints anywhere.  Insert-or-delete only, so there is no
        ``updated_at``.

        ``authorizations`` (comma-separated ``is_viewer`` / ``is_contributor`` /
        ``is_admin``) moved here from ``users``: authorizations are scoped per
        game group, one value per membership row.
        """
        create_table_query = """
        CREATE TABLE IF NOT EXISTS game_group_users (
            game_group_external_id UUID NOT NULL,
            user_email VARCHAR(255) NOT NULL,
            authorizations TEXT,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (game_group_external_id, user_email)
        );

        CREATE INDEX IF NOT EXISTS idx_game_group_users_user_email
            ON game_group_users(user_email);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("game_group_users table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating game_group_users table")
            raise
        finally:
            conn.close()

    def initialize_game_group_users_table(self, default_group_external_id: str):
        """Seed Default-group memberships (with authorizations) for the users
        listed in INITIAL_USERS, mirroring initialize_users_table(); with the
        variable unset nothing is seeded.

        Rows are looked up by the composite PK
        ``(game_group_external_id, user_email)``, so re-running initialize()
        never creates a duplicate.  Seeding the authorizations here on every
        startup mirrors what initialize_users_table used to do with
        ``users.authorizations`` — the env entry's role list is what gets
        written, including ``is_groups_admin`` (which gates game group
        administration, see AuthDependencies.require_groups_admin).
        """
        initial_users = self._parse_initial_users()
        if not initial_users:
            self.logger.info(
                "INITIAL_USERS not set; skipping membership seeding"
            )
            return
        memberships = [
            (
                {"game_group_external_id": default_group_external_id, "user_email": u["email"]},
                {"authorizations": u["authorizations"]},
            )
            for u in initial_users
        ]
        successful_ids, errors = self.db_service.upsert_records(
            "game_group_users", memberships
        )

        if errors:
            self.logger.warning(
                f"Errors during game group membership initialization: {errors}"
            )

        self.logger.info(
            f"Initialized {len(successful_ids)} game group memberships successfully"
        )

    def create_games_users_table(self):
        """Create the games_users junction table (game <-> user associations).

        Composite primary key ``(game_external_id, user_email, role)`` with no
        surrogate id/external_id.  ``role`` absorbs the user links that used to
        be denormalized on ``games`` (owner / contributor_email / favorited_by[]),
        so one user can be owner AND contributor AND have favorited the same
        game.  There is no game_group_id: an association applies across groups.
        """
        create_table_query = """
        CREATE TABLE IF NOT EXISTS games_users (
            game_external_id UUID NOT NULL,
            user_email VARCHAR(255) NOT NULL,
            role VARCHAR(32) NOT NULL,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (game_external_id, user_email, role),
            CONSTRAINT chk_games_users_role
                CHECK (role IN ('owner', 'contributor', 'favorite'))
        );

        CREATE INDEX IF NOT EXISTS idx_games_users_user_email
            ON games_users(user_email);
        CREATE INDEX IF NOT EXISTS idx_games_users_role
            ON games_users(game_external_id, role);
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_table_query)
                conn.commit()
                self.logger.info("games_users table created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating games_users table")
            raise
        finally:
            conn.close()

    def migrate_games_users_emails(self):
        """One-shot repair of historical free-text games_users.user_email values.

        The owner field used to be a free-text box (frontend forms, CSV import),
        so junction rows stored display names ("Carla", "lesh") instead of the
        soft-linked ``users.email`` — the owner-membership filter
        (``owner_email IN member_emails``) then silently dropped those games from
        group views.  Rewrites any games_users value that matches a known
        username or email (case-insensitive) to the canonical ``users.email``.
        Idempotent: rewritten rows no longer match the WHERE clause, and the
        NOT EXISTS guard skips rows whose canonical twin already exists (PK
        collision).  Values with no users row at all (non-member owners) cannot
        be resolved — they are logged so an account can be created; this
        migration picks them up on the next start.
        """
        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE games_users gu
                       SET user_email = u.email
                      FROM users u
                     WHERE (lower(gu.user_email) = lower(u.username)
                            OR lower(gu.user_email) = lower(u.email))
                       AND gu.user_email <> u.email
                       AND NOT EXISTS (
                           SELECT 1 FROM games_users g2
                            WHERE g2.game_external_id = gu.game_external_id
                              AND g2.user_email = u.email
                              AND g2.role = gu.role
                       )
                    """
                )
                fixed = cursor.rowcount
                cursor.execute(
                    """
                    SELECT DISTINCT gu.user_email
                      FROM games_users gu
                     WHERE NOT EXISTS (
                         SELECT 1 FROM users u
                          WHERE lower(u.email) = lower(gu.user_email)
                             OR lower(u.username) = lower(gu.user_email)
                     )
                     ORDER BY gu.user_email
                    """
                )
                unresolved = [row[0] for row in cursor.fetchall()]
                conn.commit()
            if fixed:
                self.logger.info(
                    "Repaired %s games_users row(s): user_email rewritten to "
                    "the canonical users.email",
                    fixed,
                )
            if unresolved:
                self.logger.warning(
                    "games_users.user_email values with no matching users "
                    "account (create one and restart to repair): %s",
                    unresolved,
                )
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error repairing games_users user_email values"
            )
            raise
        finally:
            conn.close()

    def create_games_with_users_view(self):
        """Create/replace the ``games_with_users`` read view.

        ``games`` no longer stores owner / contributor_email / favorited_by, so
        the read side of the REST layer resolves them from ``games_users`` here.
        The view keeps the existing API shape (scalar ``owner`` /
        ``contributor_email``, array ``favorited_by`` / ``contributors``) and
        adds ``owner_email`` (the owner resolved to a real email address) while
        the junction table stays the single source of truth.  Reads go through
        the view; writes still target ``games`` + ``games_users`` directly.

        Display/transport rule (owner rules 2026-12-29, extended same day):
        emails never leave the data layer except through auth/admin routes,
        so every serialized column is username-keyed: ``owner``,
        ``favorited_by`` and ``contributors`` resolve to ``users.username``
        (usernames are UNIQUE NOT NULL, so they are safe identity tokens for
        the client's favorite-toggle round-trip).  The only email-bearing
        columns are the server-side join keys ``owner_email`` and
        ``contributor_email``, which the API strips from every response
        (``GameRouter._get_games`` / the CSV export).
        """
        create_view_query = """
        CREATE OR REPLACE VIEW games_with_users AS
        SELECT
            g.*,
            (
                -- Display name only: resolve the junction owner to the users
                -- row's username (owner rule 2026-12-29).  Falls back to the
                -- raw junction value only when no users row matches at all —
                -- the unresolved non-member owners migrate_games_users_emails
                -- logs for manual repair.
                SELECT COALESCE(u.username, gu.user_email)
                FROM games_users gu
                LEFT JOIN users u
                    ON u.email = gu.user_email
                    OR lower(u.username) = lower(gu.user_email)
                WHERE gu.game_external_id = g.external_id
                  AND gu.role = 'owner'
                ORDER BY gu.created_at, gu.user_email
                LIMIT 1
            ) AS owner,
            (
                -- Usernames, not emails (email-surface rule 2026-12-29): the
                -- client round-trips this list for the favorite toggle and the
                -- CSV export carries it; emails never leave the data layer.
                -- Resolution matches the owner join below; unresolved rows
                -- (deleted accounts) fall back to the raw junction value.
                SELECT array_agg(
                           COALESCE(u.username, gu.user_email)
                           ORDER BY gu.created_at, gu.user_email
                       )
                FROM games_users gu
                LEFT JOIN users u ON u.email = gu.user_email
                WHERE gu.game_external_id = g.external_id
                  AND gu.role = 'favorite'
            ) AS favorited_by,
            (
                -- Usernames, not emails — see favorited_by above.
                SELECT array_agg(
                           COALESCE(u.username, gu.user_email)
                           ORDER BY gu.created_at, gu.user_email
                       )
                FROM games_users gu
                LEFT JOIN users u ON u.email = gu.user_email
                WHERE gu.game_external_id = g.external_id
                  AND gu.role = 'contributor'
            ) AS contributors,
            (
                -- Server-side join key only (never serialized — see the
                -- strip in GameRouter._get_games).
                SELECT gu.user_email
                FROM games_users gu
                WHERE gu.game_external_id = g.external_id
                  AND gu.role = 'contributor'
                ORDER BY gu.created_at DESC, gu.user_email
                LIMIT 1
            ) AS contributor_email,
            (
                -- games_users rows historically store usernames (with case
                -- drift) in user_email; resolve to the real email via users
                -- so group-membership filters match. Falls back to the raw
                -- value when it already is an email or has no users row.
                -- Appended last: CREATE OR REPLACE VIEW can only add columns
                -- at the end.
                SELECT COALESCE(u.email, gu.user_email)
                FROM games_users gu
                LEFT JOIN users u
                    ON u.email = gu.user_email
                    OR lower(u.username) = lower(gu.user_email)
                WHERE gu.game_external_id = g.external_id
                  AND gu.role = 'owner'
                ORDER BY gu.created_at, gu.user_email
                LIMIT 1
            ) AS owner_email
        FROM games g
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_view_query)
                conn.commit()
                self.logger.info("games_with_users view created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating games_with_users view")
            raise
        finally:
            conn.close()

    def create_users_with_authorizations_view(self):
        """Create/replace the ``users_with_authorizations`` read view.

        ``users`` no longer stores ``authorizations`` — they live per game group
        on ``game_group_users``.  Group selection is not part of the UI yet, so
        the view exposes the union of a user's authorizations across all their
        memberships as the same comma-separated string the REST layer and JWT
        already use.  Reads (admin user list, JWT creation) go through the view;
        writes target ``users`` + ``game_group_users`` directly.
        """
        create_view_query = """
        CREATE OR REPLACE VIEW users_with_authorizations AS
        SELECT
            u.*,
            (
                SELECT string_agg(DISTINCT trim(tok), ',' ORDER BY trim(tok))
                FROM game_group_users ggu
                CROSS JOIN LATERAL unnest(string_to_array(ggu.authorizations, ',')) AS tok
                WHERE ggu.user_email = u.email
                  AND ggu.authorizations IS NOT NULL
                  AND trim(tok) <> ''
            ) AS authorizations
        FROM users u
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(create_view_query)
                conn.commit()
                self.logger.info("users_with_authorizations view created successfully")
        except psycopg2.Error:
            conn.rollback()
            self.logger.exception(
                "Error creating users_with_authorizations view")
            raise
        finally:
            conn.close()
