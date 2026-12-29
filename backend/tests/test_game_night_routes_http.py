"""HTTP-level tests for the game-night router: session list/create/delete,
the next-play vote endpoints (raw-SQL paths driven through the fake's
``queue_sql``), and the discussion thread.

Endpoints that bypass ``read_table`` and run their own SQL consume canned
result sets from ``fake.queue_sql(...)`` — one result set per
``cursor.execute()`` call, in call order.
"""

import json
from datetime import datetime, timezone

from harness import Emails, Harness, Ids, TokenFactory


class TestSessionsHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_list_requires_auth(self):
        r = self.client.get("/api/v1/game-night")
        assert r.status_code == 401

    def test_list_shape_and_enrichment(self):
        r = self.client.get(
            "/api/v1/game-night", headers=self.harness.headers_for(Emails.VIEWER)
        )
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 1
        session = body["sessions"][0]
        assert session["external_id"] == Ids.SESSION_1
        assert session["attendee_names"] == ["Admin User", "View User"]
        details = session["games_played_details"]
        assert len(details) == 1
        assert details[0]["title"] == "Cat &lt;b&gt;Cafe&lt;/b&gt; &amp; Co"
        # Route boundary strip (owner rule 2026-12-29): the raw attendee email
        # array and logged_by never make the wire; attendee_names is the
        # display form.
        assert "attendees" not in session
        assert "logged_by" not in session
        assert "@" not in json.dumps(body)

    def test_list_scoped_to_other_group(self):
        # OWNER is a member of Other; the seeded session lives in Default.
        r = self.client.get(
            f"/api/v1/game-night?game_group_id={Ids.OTHER_GROUP}",
            headers=self.harness.headers_for(Emails.OWNER),
        )
        assert r.status_code == 200
        assert r.json()["total"] == 0

    def test_list_viewer_not_in_group_403(self):
        r = self.client.get(
            f"/api/v1/game-night?game_group_id={Ids.OTHER_GROUP}",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403

    def test_create_as_contributor(self):
        # Attendees arrive as usernames (transport rule); the stored row stays
        # email-keyed (decoded server-side).
        r = self.client.post(
            "/api/v1/game-night",
            json={
                "session_date": "2026-12-09T18:00:00",
                "location": "Community Hall",
                "games_played": [Ids.GAME_CAT],
                "attendees": ["Contrib User", "View User"],
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 201
        session_id = r.json()["session_id"]
        row = next(s for s in self.fake.rows("game_night_sessions") if s["external_id"] == session_id)
        assert row["logged_by"] == Emails.CONTRIBUTOR
        assert row["attendees"] == [Emails.CONTRIBUTOR, Emails.VIEWER]
        assert row["game_group_external_id"] == Ids.DEFAULT_GROUP

    def test_create_accepts_legacy_email_attendees(self):
        # Emails still decode for legacy clients (the frontend sends
        # usernames); membership is checked on the canonical email.
        r = self.client.post(
            "/api/v1/game-night",
            json={
                "session_date": "2026-12-09T18:00:00",
                "attendees": [Emails.VIEWER],
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 201
        row = next(
            s
            for s in self.fake.rows("game_night_sessions")
            if s["external_id"] == r.json()["session_id"]
        )
        assert row["attendees"] == [Emails.VIEWER]

    def test_create_rejects_non_member_attendees(self):
        r = self.client.post(
            "/api/v1/game-night",
            json={
                "session_date": "2026-12-09T18:00:00",
                "attendees": ["Outsider"],
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 400
        assert "not members of this game group" in r.json()["detail"]
        # The 400 detail echoes the submitted username, never an email.
        assert "@" not in r.json()["detail"]

    def test_create_requires_contributor_in_that_group(self):
        r = self.client.post(
            "/api/v1/game-night",
            json={"session_date": "2026-12-09T18:00:00"},
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert "Contributor access required" in r.json()["detail"]

    def test_create_in_other_group_denied_for_default_contributor(self):
        r = self.client.post(
            "/api/v1/game-night",
            json={
                "session_date": "2026-12-09T18:00:00",
                "game_group_id": Ids.OTHER_GROUP,
            },
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403


class TestNextPlayVotesHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_requested_games(self):
        # One aggregate execute: rows are (game_external_id, vote_count).
        self.fake.queue_sql([(Ids.GAME_CAT, 2)])
        r = self.client.get(
            "/api/v1/game-night/requested-games",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        games = r.json()["games"]
        assert len(games) == 1
        assert games[0]["external_id"] == Ids.GAME_CAT
        assert games[0]["next_play_vote_count"] == 2
        assert games[0]["bgg_rating"] == 5.4  # Decimal -> float
        assert games[0]["title"] == "Cat &lt;b&gt;Cafe&lt;/b&gt; &amp; Co"

    def test_requested_games_empty(self):
        self.fake.queue_sql([])  # aggregate returns no rows
        r = self.client.get(
            "/api/v1/game-night/requested-games",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        assert r.json() == {"games": []}

    def test_vote_counts_bad_ids_400(self):
        r = self.client.get(
            "/api/v1/game-night/vote-counts?game_ids=hello",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 400
        assert "comma-separated list of UUIDs" in r.json()["detail"]

    def test_vote_counts(self):
        self.fake.queue_sql([(Ids.GAME_CAT, 3)])
        r = self.client.get(
            "/api/v1/game-night/vote-counts",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["vote_counts"] == {Ids.GAME_CAT: 3}
        # Cutoff is ISO-parseable.
        datetime.fromisoformat(body["cutoff"])

    def test_voters(self):
        self.fake.queue_sql([("Admin User",), ("View User",)])
        r = self.client.get(
            "/api/v1/game-night/voters",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        assert r.json()["voters"] == ["Admin User", "View User"]

    def test_group_members(self):
        r = self.client.get(
            "/api/v1/game-night/group-members",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        body = r.json()
        members = body["members"]
        assert len(members) == 5  # seeded Default membership
        # Username only (owner rule 2026-12-29): feeds the attendee picker and
        # the owner dropdown; the response model no longer even carries email.
        assert {"username": "View User"} in members
        assert all(set(m) == {"username"} for m in members)
        assert "@" not in json.dumps(body)


class TestSessionDeleteHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_admin_deletes_session(self):
        # Two executes on one connection: group lookup, then DELETE ... RETURNING.
        self.fake.queue_sql([(Ids.DEFAULT_GROUP,)], [(Ids.SESSION_1,)])
        r = self.client.delete(
            f"/api/v1/game-night/{Ids.SESSION_1}",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert r.json()["session_id"] == Ids.SESSION_1
        assert self.fake.commits == 1

    def test_unknown_session_404(self):
        self.fake.queue_sql([])  # group lookup finds nothing
        r = self.client.delete(
            "/api/v1/game-night/00000000-0000-4000-8000-000000000999",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 404
        assert "not found" in r.json()["detail"]

    def test_contributor_denied(self):
        r = self.client.delete(
            f"/api/v1/game-night/{Ids.SESSION_1}",
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403

    def test_admin_from_wrong_group_denied(self):
        # Coarse require_admin passes (flat is_admin), but the session's own
        # group gate (group_authorizations claim) rejects: admin is only in
        # Default, the session's row says Default — so mint a token whose
        # group map only covers Other.
        token = TokenFactory.mint(
            Emails.ADMIN,
            "Admin User",
            ["is_admin"],
            {Ids.OTHER_GROUP: ["is_admin"]},
        )
        self.fake.queue_sql([(Ids.DEFAULT_GROUP,)])
        r = self.client.delete(
            f"/api/v1/game-night/{Ids.SESSION_1}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 403
        assert "this game group" in r.json()["detail"]


class TestDiscussionHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_get_comments_escaped(self):
        r = self.client.get(
            "/api/v1/game-night/discussion",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 200
        body = r.json()
        comments = body["comments"]
        assert len(comments) == 1
        assert comments[0]["comment_text"] == "Bring &lt;script&gt; snacks"
        assert comments[0]["display_name"] == "View User"
        # author_email is the data-layer key; display_name is the transport
        # form (owner rule 2026-12-29).
        assert "author_email" not in comments[0]
        assert "@" not in json.dumps(body)

    def test_post_comment(self):
        r = self.client.post(
            "/api/v1/game-night/discussion",
            json={"comment_text": "  Bringing chips  "},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 201
        comment_id = r.json()["comment_id"]
        row = next(
            c for c in self.fake.rows("game_night_comments") if c["external_id"] == comment_id
        )
        assert row["comment_text"] == "Bringing chips"  # stripped
        assert row["display_name"] == "Contrib User"
        assert row["author_email"] == Emails.CONTRIBUTOR

    def test_post_comment_requires_contributor(self):
        r = self.client.post(
            "/api/v1/game-night/discussion",
            json={"comment_text": "viewers cannot post"},
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert "Contributor access required" in r.json()["detail"]

    def test_guest_gets_anonymous_display_name(self):
        guest = TokenFactory.mint(
            "guest-7@example.com",
            "GameGroupGuest-7",
            ["is_viewer", "is_contributor"],
            {Ids.DEFAULT_GROUP: ["is_viewer", "is_contributor"]},
        )
        r = self.client.post(
            "/api/v1/game-night/discussion",
            json={"comment_text": "guest says hi"},
            headers={"Authorization": f"Bearer {guest}"},
        )
        assert r.status_code == 201
        row = self.fake.rows("game_night_comments")[-1]
        assert row["display_name"] == "Anonymous Coward"

    def test_guest_with_contributor_name(self):
        guest = TokenFactory.mint(
            "guest-8@example.com",
            "GameGroupGuest-8",
            ["is_viewer", "is_contributor"],
            {Ids.DEFAULT_GROUP: ["is_viewer", "is_contributor"]},
        )
        r = self.client.post(
            "/api/v1/game-night/discussion",
            json={"comment_text": "hi", "contributor_name": "Ada"},
            headers={"Authorization": f"Bearer {guest}"},
        )
        assert r.status_code == 201
        assert self.fake.rows("game_night_comments")[-1]["display_name"] == "Ada"

    def test_post_comment_requires_group_membership(self):
        r = self.client.post(
            "/api/v1/game-night/discussion",
            json={"comment_text": "nope", "game_group_id": Ids.OTHER_GROUP},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403
        assert "this game group" in r.json()["detail"]

    def test_admin_deletes_comment(self):
        self.fake.queue_sql([(Ids.DEFAULT_GROUP,)], [(Ids.COMMENT_1,)])
        r = self.client.delete(
            f"/api/v1/game-night/discussion/{Ids.COMMENT_1}",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert r.json()["comment_id"] == Ids.COMMENT_1
        # The fake cannot apply the raw DELETE itself; the commit path is the
        # observable side effect (the fake's tables stay untouched by design).
        assert self.fake.commits == 1

    def test_comment_delete_requires_admin(self):
        r = self.client.delete(
            f"/api/v1/game-night/discussion/{Ids.COMMENT_1}",
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403

    def test_comment_delete_unknown_404(self):
        self.fake.queue_sql([[]])
        r = self.client.delete(
            "/api/v1/game-night/discussion/00000000-0000-4000-8000-000000000999",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 404
        assert "not found" in r.json()["detail"]
