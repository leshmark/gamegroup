"""HTTP-level tests for the game router: auth gates, group scoping, the
owner-membership filter, upsert semantics, votes, and deletion.

Every test drives the real ``main.app`` through a ``TestClient`` against the
``FakeDatabaseService`` (see harness.py); tokens are minted with the same
claim shape login bakes.
"""

import json

import pytest

from harness import Emails, Harness, Ids


class TestGamesListHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_unauthenticated_401(self):
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}"
        )
        assert r.status_code == 401
        assert r.json()["detail"] == "Not authenticated"

    def test_missing_game_group_id_400(self):
        r = self.client.get("/api/v1/game", headers=self.harness.headers_for(Emails.VIEWER))
        assert r.status_code == 400
        assert "game_group_id query parameter is required" in r.json()["detail"]

    def test_unknown_group_404(self):
        r = self.client.get(
            "/api/v1/game?game_group_id=not-a-uuid",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 404

    def test_viewer_not_in_group_403(self):
        # VIEWER is a member of Default only.
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.OTHER_GROUP}",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert "this game group" in r.json()["detail"]

    def test_lists_games_owned_by_group_members(self):
        # Games are scoped to owners who are members of the group; OWNER is a
        # Default member and owns both seeded games.
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"games", "total", "limit", "offset"}
        assert body["total"] == 2
        # Decimal -> float conversion (a str on the wire would break the
        # frontend's :.1f formatting — the regression that started it).
        ratings = {g["external_id"]: g["bgg_rating"] for g in body["games"]}
        assert ratings[Ids.GAME_CAT] == 5.4
        assert isinstance(ratings[Ids.GAME_CAT], float)

    def test_no_emails_on_the_wire(self):
        # Security surface rule (owner rule 2026-12-29): non-auth/non-admin
        # routes serialize usernames only.  The seeded fake view carries the
        # email-bearing join keys (owner_email/contributor_email) exactly like
        # the real one; the route must strip them.
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        games = r.json()["games"]
        for game in games:
            assert "owner_email" not in game
            assert "contributor_email" not in game
            assert game["owner"] == "Owner User"
        assert "@" not in json.dumps(r.json())

    def test_wire_html_escapes_strings(self):
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        titles = {g["external_id"]: g["title"] for g in r.json()["games"]}
        assert titles[Ids.GAME_CAT] == "Cat &lt;b&gt;Cafe&lt;/b&gt; &amp; Co"

    def test_search(self):
        # Substring match against title/owner (ILIKE in the real DB).
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}&search=dorado",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        body = r.json()
        assert body["total"] == 1
        assert body["games"][0]["external_id"] == Ids.GAME_ELDORADO

    def test_pagination(self):
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}&limit=1",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        body = r.json()
        assert len(body["games"]) == 1
        assert body["total"] == 2  # total ignores limit
        assert body["limit"] == 1

    def test_bad_filter_criteria_400(self):
        r = self.client.get(
            f"/api/v1/game?game_group_id={Ids.DEFAULT_GROUP}&filter_criteria=%5B%5B%5B",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 400


class TestGameUpsertHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_viewer_cannot_add_403(self):
        r = self.client.post(
            "/api/v1/game",
            json={"title": "Nope Game", "min_players": 1, "max_players": 4},
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "Contributor access required"

    def test_contributor_creates_game(self):
        r = self.client.post(
            "/api/v1/game",
            json={"title": "New Game", "min_players": 1, "max_players": 6},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["message"] == "Game added/updated successfully"
        assert body["game_id"]
        assert any(g["title"] == "New Game" for g in self.fake.rows("games"))
        # Contributor junction row is recorded for the caller.
        assert any(
            row["role"] == "contributor"
            and row["user_email"] == Emails.CONTRIBUTOR
            and row["game_external_id"] == body["game_id"]
            for row in self.fake.rows("games_users")
        )

    def test_update_existing_by_game_id(self):
        r = self.client.post(
            "/api/v1/game",
            json={"game_id": Ids.GAME_CAT, "min_players": 3},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        cat = next(g for g in self.fake.rows("games") if g["external_id"] == Ids.GAME_CAT)
        assert cat["min_players"] == 3

    def test_junction_only_favorite_toggle(self):
        # No games-row fields -> junction-only path: favourite role written,
        # no games row created.
        before = len(self.fake.rows("games"))
        r = self.client.post(
            "/api/v1/game",
            json={"game_id": Ids.GAME_CAT, "favorited_by": [Emails.VIEWER]},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        assert len(self.fake.rows("games")) == before
        assert any(
            row["role"] == "favorite" and row["user_email"] == Emails.VIEWER
            for row in self.fake.rows("games_users")
        )

    def test_owner_username_resolved_to_email(self):
        # Owner used to be free text; usernames posted as owner must be stored
        # in the junction table as the canonical users.email.
        r = self.client.post(
            "/api/v1/game",
            json={
                "title": "Owned Game",
                "min_players": 1,
                "max_players": 4,
                "owner": "Owner User",
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        game_id = r.json()["game_id"]
        assert any(
            row["role"] == "owner"
            and row["user_email"] == Emails.OWNER
            and row["game_external_id"] == game_id
            for row in self.fake.rows("games_users")
        )

    def test_favorite_username_resolved_to_email(self):
        r = self.client.post(
            "/api/v1/game",
            json={"game_id": Ids.GAME_CAT, "favorited_by": ["View User"]},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        assert any(
            row["role"] == "favorite" and row["user_email"] == Emails.VIEWER
            for row in self.fake.rows("games_users")
        )

    def test_unknown_owner_rejected_without_partial_write(self):
        # Owner validation runs before the games upsert: a rejected request
        # must not leave a half-created game behind.
        r = self.client.post(
            "/api/v1/game",
            json={
                "title": "Ghost Game",
                "min_players": 1,
                "max_players": 4,
                "owner": "Ghost Person",
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 400
        assert "Unknown owner" in r.json()["detail"]
        assert not any(g["title"] == "Ghost Game" for g in self.fake.rows("games"))
        assert not any(
            row["role"] == "owner" and row["user_email"] == "Ghost Person"
            for row in self.fake.rows("games_users")
        )

    def test_junction_only_unknown_game_404(self):
        r = self.client.post(
            "/api/v1/game",
            json={
                "game_id": "00000000-0000-4000-8000-000000000999",
                "favorited_by": ["fan@example.com"],
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "Game not found for the provided key fields"

    def test_min_players_over_max_422(self):
        r = self.client.post(
            "/api/v1/game",
            json={"title": "Bad Range", "min_players": 5, "max_players": 2},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 422


class TestVoteHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_get_votes_requires_auth(self):
        r = self.client.get(f"/api/v1/game/{Ids.GAME_CAT}/vote")
        assert r.status_code == 401

    def test_get_votes_aggregate(self):
        r = self.client.get(
            f"/api/v1/game/{Ids.GAME_CAT}/vote",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["game_id"] == Ids.GAME_CAT
        assert body["total_votes"] == 2  # ADMIN + OWNER, both recent, Default
        assert body["user_has_voted"] is False

    def test_get_votes_user_flag(self):
        r = self.client.get(
            f"/api/v1/game/{Ids.GAME_CAT}/vote",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.json()["user_has_voted"] is True

    def test_get_votes_unknown_game_404(self):
        r = self.client.get(
            "/api/v1/game/00000000-0000-4000-8000-000000000999/vote",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 404

    def test_vote_add_duplicate_remove_cycle(self):
        headers = self.harness.headers_for(Emails.VIEWER)
        r = self.client.post(
            f"/api/v1/game/{Ids.GAME_ELDORADO}/vote",
            json={"vote": True},
            headers=headers,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["voted"] is True and body["vote_id"]

        r = self.client.post(
            f"/api/v1/game/{Ids.GAME_ELDORADO}/vote",
            json={"vote": True},
            headers=headers,
        )
        assert r.status_code == 409

        r = self.client.post(
            f"/api/v1/game/{Ids.GAME_ELDORADO}/vote",
            json={"vote": False},
            headers=headers,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["voted"] is False
        # response_model_exclude_none: no vote_id key on the remove branch.
        assert "vote_id" not in body

        r = self.client.post(
            f"/api/v1/game/{Ids.GAME_ELDORADO}/vote",
            json={"vote": False},
            headers=headers,
        )
        assert r.status_code == 200
        assert r.json()["message"] == "No active vote to remove"

    def test_vote_unknown_game_404(self):
        r = self.client.post(
            "/api/v1/game/00000000-0000-4000-8000-000000000999/vote",
            json={"vote": True},
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 404

    def test_vote_requires_group_membership_403(self):
        r = self.client.post(
            f"/api/v1/game/{Ids.GAME_ELDORADO}/vote",
            json={"vote": True, "game_group_id": Ids.OTHER_GROUP},
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert "this game group" in r.json()["detail"]


class TestGameDeleteHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_contributor_cannot_delete_403(self):
        r = self.client.delete(
            f"/api/v1/game/{Ids.GAME_ELDORADO}",
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "Groups admin access required"

    def test_plain_admin_cannot_delete_403(self):
        # Catalog deletion is deliberately gated above per-group admin
        # (owner decision 2026-12-04): is_admin alone is not enough.
        r = self.client.delete(
            f"/api/v1/game/{Ids.GAME_ELDORADO}",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 403

    def test_groups_admin_deletes_with_dependencies(self):
        r = self.client.delete(
            f"/api/v1/game/{Ids.GAME_ELDORADO}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 200
        assert r.json()["game_id"] == Ids.GAME_ELDORADO
        assert not any(
            g["external_id"] == Ids.GAME_ELDORADO for g in self.fake.rows("games")
        )
        # Soft-linked rows (no FK cascade) are removed in code.
        assert not any(
            v["external_id"] == Ids.VOTE_OLD for v in self.fake.rows("game_votes")
        )

    def test_delete_unknown_game_404(self):
        r = self.client.delete(
            "/api/v1/game/00000000-0000-4000-8000-000000000999",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 404
        assert "Game not found with ID" in r.json()["detail"]


class TestCsvDownloadHttp:
    """Display rule (owner rule 2026-12-29): the CSV download is user-facing
    output outside the admin screens, so it must carry usernames only."""

    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake
        # The view now returns username-keyed favorited_by arrays; overwrite one
        # game with email entries to also exercise the CSV service's
        # email->username fallback (legacy rows whose junction value predates
        # canonicalization, or unmapped accounts).
        for row in self.fake.rows("games_with_users"):
            if row["external_id"] == Ids.GAME_CAT:
                row["favorited_by"] = [Emails.CONTRIBUTOR, Emails.VIEWER]

    def test_csv_export_carries_usernames_not_emails(self):
        r = self.client.get(
            f"/api/v1/game/download-csv?game_group_id={Ids.DEFAULT_GROUP}",
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 200
        assert "text/csv" in r.headers["content-type"]
        # The whole export is email-free: owner/favorited_by come username-
        # keyed from the games_with_users view, and any residual join-key
        # emails are mapped to usernames in CSVService/generate_csv_download
        # (the seeded email entries above drive that fallback here).
        assert "@" not in r.text
        assert "Owner User" in r.text
        assert "Contrib User" in r.text and "View User" in r.text
