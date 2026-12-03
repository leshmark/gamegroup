-- One-off migration: remove the integer internal ``id`` primary keys, leaving
-- the GUID7 ``external_id`` UUID as the only primary key on every entity
-- table.  The integer soft-link columns ``game_group_id`` (pointing at
-- game_groups.id) become ``game_group_external_id UUID`` (pointing at
-- game_groups.external_id), matching the existing ``game_external_id``
-- convention.
--
-- Apply ONCE per database, BEFORE deploying the code that expects the new
-- schema (the old code reads the old columns, the new code reads the new
-- ones — there is no overlap window):
--
--   dev:  docker compose -p gamegroup-dev  exec -T postgres psql -U postgres -d gamegroup -f - < migrations/2026-12-03-external-ids-only.sql
--   prod: make ENVIRONMENT=prod db-backup   # first!
--         docker compose -p gamegroup-prod exec -T postgres psql -U postgres -d gamegroup -f - < migrations/2026-12-03-external-ids-only.sql
--
-- Fresh databases get the new schema directly from db_definition.py; this
-- file is only for databases created under the old schema.

BEGIN;

-- The two read views expand g.* / u.* at creation time and therefore depend
-- on the id columns; drop them first and recreate them at the end.
DROP VIEW IF EXISTS games_with_users;
DROP VIEW IF EXISTS users_with_authorizations;

-- ---------------------------------------------------------------------
-- Activity tables: translate the integer group link to the UUID link
-- while game_groups.id still exists.  SET NOT NULL aborts the whole
-- transaction if any row pointed at a group that no longer exists.
-- ---------------------------------------------------------------------

ALTER TABLE game_votes ADD COLUMN game_group_external_id UUID;
UPDATE game_votes v
   SET game_group_external_id = g.external_id
  FROM game_groups g
 WHERE g.id = v.game_group_id;
ALTER TABLE game_votes ALTER COLUMN game_group_external_id SET NOT NULL;

ALTER TABLE game_night_sessions ADD COLUMN game_group_external_id UUID;
UPDATE game_night_sessions s
   SET game_group_external_id = g.external_id
  FROM game_groups g
 WHERE g.id = s.game_group_id;
ALTER TABLE game_night_sessions ALTER COLUMN game_group_external_id SET NOT NULL;

ALTER TABLE game_night_comments ADD COLUMN game_group_external_id UUID;
UPDATE game_night_comments c
   SET game_group_external_id = g.external_id
  FROM game_groups g
 WHERE g.id = c.game_group_id;
ALTER TABLE game_night_comments ALTER COLUMN game_group_external_id SET NOT NULL;

ALTER TABLE game_group_users ADD COLUMN game_group_external_id UUID;
UPDATE game_group_users gu
   SET game_group_external_id = g.external_id
  FROM game_groups g
 WHERE g.id = gu.game_group_id;
ALTER TABLE game_group_users ALTER COLUMN game_group_external_id SET NOT NULL;

-- ---------------------------------------------------------------------
-- game_votes: PK moves to external_id; group indexes rebuilt on the
-- UUID column.  (Dropping game_group_id auto-drops the two indexes that
-- reference it; they are recreated below with the same names.)
-- ---------------------------------------------------------------------

ALTER TABLE game_votes DROP CONSTRAINT game_votes_pkey;
DROP INDEX IF EXISTS idx_game_votes_external_id;
ALTER TABLE game_votes DROP COLUMN id;
ALTER TABLE game_votes DROP COLUMN game_group_id;
ALTER TABLE game_votes ADD PRIMARY KEY (external_id);
CREATE INDEX idx_game_votes_game_group_external_id
    ON game_votes(game_group_external_id);
CREATE UNIQUE INDEX idx_game_votes_group_user_game
    ON game_votes(game_group_external_id, user_email, game_external_id);

-- ---------------------------------------------------------------------
-- game_night_sessions / game_night_comments: same pattern.
-- ---------------------------------------------------------------------

ALTER TABLE game_night_sessions DROP CONSTRAINT game_night_sessions_pkey;
DROP INDEX IF EXISTS idx_game_night_sessions_external_id;
ALTER TABLE game_night_sessions DROP COLUMN id;
ALTER TABLE game_night_sessions DROP COLUMN game_group_id;
ALTER TABLE game_night_sessions ADD PRIMARY KEY (external_id);
CREATE INDEX idx_game_night_sessions_game_group_external_id
    ON game_night_sessions(game_group_external_id);

ALTER TABLE game_night_comments DROP CONSTRAINT game_night_comments_pkey;
DROP INDEX IF EXISTS idx_game_night_comments_external_id;
ALTER TABLE game_night_comments DROP COLUMN id;
ALTER TABLE game_night_comments DROP COLUMN game_group_id;
ALTER TABLE game_night_comments ADD PRIMARY KEY (external_id);
CREATE INDEX idx_game_night_comments_game_group_external_id
    ON game_night_comments(game_group_external_id);

-- ---------------------------------------------------------------------
-- game_group_users: composite PK rebuilt on the UUID column.
-- ---------------------------------------------------------------------

ALTER TABLE game_group_users DROP CONSTRAINT game_group_users_pkey;
ALTER TABLE game_group_users DROP COLUMN game_group_id;
ALTER TABLE game_group_users ADD PRIMARY KEY (game_group_external_id, user_email);

-- ---------------------------------------------------------------------
-- Entity tables: PK moves to external_id.  The legacy standalone unique
-- indexes on external_id are dropped first so ADD PRIMARY KEY creates a
-- clean <table>_pkey index.
-- ---------------------------------------------------------------------

ALTER TABLE auth_links DROP CONSTRAINT auth_links_pkey;
DROP INDEX IF EXISTS idx_auth_links_external_id;
ALTER TABLE auth_links DROP COLUMN id;
ALTER TABLE auth_links ADD PRIMARY KEY (external_id);

ALTER TABLE games DROP CONSTRAINT games_pkey;
DROP INDEX IF EXISTS idx_games_external_id;
ALTER TABLE games DROP COLUMN id;
ALTER TABLE games ADD PRIMARY KEY (external_id);

ALTER TABLE games_json DROP CONSTRAINT games_json_pkey;
DROP INDEX IF EXISTS idx_games_json_external_id;
ALTER TABLE games_json DROP COLUMN id;
ALTER TABLE games_json ADD PRIMARY KEY (external_id);

ALTER TABLE users DROP CONSTRAINT users_pkey;
DROP INDEX IF EXISTS idx_users_external_id;
ALTER TABLE users DROP COLUMN id;
ALTER TABLE users ADD PRIMARY KEY (external_id);

ALTER TABLE game_groups DROP CONSTRAINT game_groups_pkey;
ALTER TABLE game_groups DROP CONSTRAINT game_groups_external_id_key;
ALTER TABLE game_groups DROP COLUMN id;
ALTER TABLE game_groups ADD PRIMARY KEY (external_id);

-- ---------------------------------------------------------------------
-- Recreate the read views (identical definitions; g.* / u.* now expand
-- without the id columns).
-- ---------------------------------------------------------------------

CREATE VIEW games_with_users AS
SELECT
    g.*,
    (
        SELECT gu.user_email
        FROM games_users gu
        WHERE gu.game_external_id = g.external_id
          AND gu.role = 'owner'
        ORDER BY gu.created_at, gu.user_email
        LIMIT 1
    ) AS owner,
    (
        SELECT array_agg(gu.user_email ORDER BY gu.created_at, gu.user_email)
        FROM games_users gu
        WHERE gu.game_external_id = g.external_id
          AND gu.role = 'favorite'
    ) AS favorited_by,
    (
        SELECT array_agg(gu.user_email ORDER BY gu.created_at, gu.user_email)
        FROM games_users gu
        WHERE gu.game_external_id = g.external_id
          AND gu.role = 'contributor'
    ) AS contributors,
    (
        SELECT gu.user_email
        FROM games_users gu
        WHERE gu.game_external_id = g.external_id
          AND gu.role = 'contributor'
        ORDER BY gu.created_at DESC, gu.user_email
        LIMIT 1
    ) AS contributor_email,
    (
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
FROM games g;

CREATE VIEW users_with_authorizations AS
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
FROM users u;

COMMIT;
