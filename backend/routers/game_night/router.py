"""Game night routes for recording and retrieving game play sessions"""

from fastapi import APIRouter, HTTPException, Depends
import logging
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone

from .models import (
    CommentCreateResponse,
    CommentDeleteResponse,
    DiscussionCommentsResponse,
    GameNightCommentCreate,
    GameNightSessionCreate,
    GameNightSessionListResponse,
    GroupMembersResponse,
    RequestedGamesResponse,
    SessionCreateResponse,
    SessionDeleteResponse,
    VoteCountsResponse,
    VotersResponse,
)
from database_service import DatabaseService
from auth_dependencies import AuthDependencies
from group_id_validator import GroupIdValidator
from ..game.game_service import GameDataService
from ..request_helpers import RequestHelpers
from ..vote_window import VoteWindow, VOTE_WINDOW_DAYS

logger = logging.getLogger(__name__)


class GameNightRouter:
    def __init__(self):
        self.db_service = DatabaseService()
        self.auth_dependencies = AuthDependencies()
        self.group_id_validator = GroupIdValidator(self.db_service)
        self.request_helpers = RequestHelpers()
        # Reused for username -> canonical users.email decoding on attendee
        # input (owner rule 2026-12-29: usernames are the transport format,
        # the data layer stays email-keyed).
        self.game_service = GameDataService(self.db_service)
        # Shared with VoteService: the Requested-games table, voters list and
        # vote counts must agree with the per-game vote status/toggle on which
        # votes are active (bug report 2026-12-22).
        self.vote_window = VoteWindow(self.db_service)
        self.router = self._build_router()

    def _build_router(self) -> APIRouter:
        router = APIRouter(prefix="/api/v1/game-night", tags=["game-night"])
        require_viewer = self.auth_dependencies._get_require_viewer_dependency()
        require_contributor = self.auth_dependencies._get_require_contributor_dependency()
        require_admin = self.auth_dependencies._get_require_admin_dependency()

        @router.get("", response_model=GameNightSessionListResponse)
        def get_game_night_sessions(
            limit: int = 10,
            offset: int = 0,
            filter_criteria: str = None,
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve paginated game night sessions in reverse chronological order (viewer access required).
            Optionally scope to a game group via its external GUID7 id (?game_group_id=...);
            when omitted, the Default group is used."""
            try:
                parsed_filter = DatabaseService.parse_http_filter_criteria(filter_criteria) if filter_criteria else None
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_game_night_sessions(
                limit, offset, current_user, filter_criteria=parsed_filter, game_group_id=group_id
            )

        # 201: unambiguous create (key_fields is always {}); the frontend gate
        # for this call site accepts 200/201.
        @router.post("", status_code=201, response_model=SessionCreateResponse)
        def create_game_night_session(
            session: GameNightSessionCreate,
            current_user: dict = Depends(require_contributor),
        ):
            """Create a new game night session entry (contributor access required)"""
            return self._create_game_night_session(session, current_user)

        @router.get("/requested-games", response_model=RequestedGamesResponse)
        def get_requested_games(
            limit: int = 5,
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve the top voted games for next play (viewer access required).
            Optionally scope to a game group via its external GUID7 id."""
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_requested_games(limit, current_user, game_group_id=group_id)

        @router.get("/vote-counts", response_model=VoteCountsResponse)
        def get_vote_counts(
            game_ids: str = None,
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve active next-play vote counts per game (viewer access required).

            Optionally restrict to specific games via a comma-separated list of
            external GUID7 game ids, e.g. ?game_ids=018f...,0190.... When omitted,
            all games with active votes are returned. Optionally scope to a game
            group via its external GUID7 id (?game_group_id=...).
            """
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_vote_counts(game_ids, current_user, game_group_id=group_id)

        @router.get("/voters", response_model=VotersResponse)
        def get_voters(
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve the usernames of members with active next-play votes
            (viewer access required). Only *that* a member voted is exposed —
            not what they voted for or their vote values. Optionally scope to a
            game group via its external GUID7 id (?game_group_id=...)."""
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_voters(current_user, game_group_id=group_id)

        @router.get("/group-members", response_model=GroupMembersResponse)
        def get_group_members(
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve the members of a game group (viewer access required).
            Feeds the session form's attendee multi-select. Optionally scope to
            a game group via its external GUID7 id (?game_group_id=...)."""
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_group_members(group_id)

        @router.delete("/{session_id}", response_model=SessionDeleteResponse)
        def delete_game_night_session(
            session_id: str,
            current_user: dict = Depends(require_admin),
        ):
            """Delete a game night session by external GUID7 id (admin access required)"""
            return self._delete_game_night_session(session_id, current_user)

        @router.get("/discussion", response_model=DiscussionCommentsResponse)
        def get_discussion_comments(
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve recent discussion comments for the upcoming game night session (viewer access required).
            Optionally scope to a game group via its external GUID7 id."""
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_discussion_comments(current_user, game_group_id=group_id)

        # 201: unambiguous create; the frontend gate accepts 200/201.
        @router.post("/discussion", status_code=201, response_model=CommentCreateResponse)
        def post_discussion_comment(
            comment: GameNightCommentCreate,
            current_user: dict = Depends(require_contributor),
        ):
            """Post a comment to the upcoming game night discussion (contributor access required)"""
            return self._post_discussion_comment(comment, current_user)

        @router.delete(
            "/discussion/{comment_id}", response_model=CommentDeleteResponse
        )
        def delete_discussion_comment(
            comment_id: str,
            current_user: dict = Depends(require_admin),
        ):
            """Delete a discussion comment by external GUID7 id (admin access required)"""
            return self._delete_discussion_comment(comment_id, current_user)

        return router

    def _member_emails(self, game_group_id: str) -> list:
        """Emails of a group's members from the game_group_users junction.
        Server-side join key only — never serialized to a client (owner rule
        2026-12-29); the client-facing form is :meth:`_get_group_members`."""
        memberships = self.db_service.read_table(
            table_name="game_group_users",
            filter_criteria=[
                {"col": "game_group_external_id", "op": "=", "val": game_group_id}
            ],
            columns=["user_email"],
        )
        return [m["user_email"] for m in memberships]

    def _get_group_members(self, game_group_id: str):
        """Return the members of a game group as **usernames only** (feeds the
        session form's attendee picker and the library owner dropdown).  The
        emails live in the join step and stay there."""
        try:
            emails = self._member_emails(game_group_id)
            username_map = {}
            if emails:
                users = self.db_service.read_table(
                    table_name="users",
                    filter_criteria=[{"col": "email", "op": "IN", "val": emails}],
                    columns=["email", "username"],
                )
                username_map = {u["email"]: u.get("username") or "" for u in users}
            # "Unknown member" keeps the picker label non-blank if a
            # membership outlives its users row; the email never goes on the
            # wire.
            members = [{"username": username_map.get(e) or "Unknown member"} for e in emails]
            return {"members": members}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve group members: {str(e)}")

    def _get_game_night_sessions(self, limit: int, offset: int, current_user: dict, filter_criteria: list = None, game_group_id: str = None):
        try:
            combined_filter = list(filter_criteria) if filter_criteria else []
            if game_group_id is not None:
                combined_filter.append(
                    {"col": "game_group_external_id", "op": "=", "val": game_group_id}
                )
            sessions = self.db_service.read_table(
                table_name="game_night_sessions",
                filter_criteria=combined_filter,
                sort_by="session_date",
                sort_order="DESC",
                limit=limit,
                offset=offset,
            )
            total_count = self.db_service.read_table(
                table_name="game_night_sessions",
                filter_criteria=combined_filter,
                count_only=True,
            )

            # Resolve attendee emails to usernames once for the whole page —
            # the session view shows names, never emails.  Attendees whose user
            # record no longer exists are omitted from the display, and the
            # raw email columns are stripped from the response below.
            attendee_emails = {
                email
                for session in sessions
                for email in (session.get("attendees") or [])
            }
            username_map = {}
            if attendee_emails:
                users = self.db_service.read_table(
                    table_name="users",
                    filter_criteria=[
                        {"col": "email", "op": "IN", "val": list(attendee_emails)}
                    ],
                    columns=["email", "username"],
                )
                username_map = {u["email"]: u.get("username") or "" for u in users}

            # Enrich each session with game titles for the games_played IDs
            enriched_sessions = []
            for session in sessions:
                enriched = dict(session)
                game_ids = session.get("games_played") or []
                if game_ids:
                    games = self.db_service.read_table(
                        table_name="games",
                        filter_criteria=[{"col": "external_id", "op": "IN", "val": game_ids}],
                        columns=["external_id", "title", "image_url"],
                    )
                    enriched["games_played_details"] = games
                else:
                    enriched["games_played_details"] = []
                enriched["attendee_names"] = [
                    username_map[email]
                    for email in (session.get("attendees") or [])
                    if username_map.get(email)
                ]
                enriched_sessions.append(enriched)

            # Route boundary (owner rule 2026-12-29): attendee_names is the
            # display form; the raw attendee email array and the logged_by
            # email stay server-side only.
            enriched_sessions = self.request_helpers.strip_email_fields(
                enriched_sessions, fields=("attendees", "logged_by")
            )

            return {
                "sessions": enriched_sessions,
                "total": total_count,
                "limit": limit,
                "offset": offset,
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve game night sessions: {str(e)}")

    def _create_game_night_session(self, session: GameNightSessionCreate, current_user: dict):
        try:
            key_fields = {}  # Always insert new sessions
            # game_group_id arrives as an external GUID7 string; validate it
            # (falling back to Default) and store it on the session row.
            data_fields = session.model_dump(exclude_none=True, exclude={"game_group_id"})
            group_id = self.group_id_validator.validate_group_id_or_default(session.game_group_id)
            # Logging a session requires the contributor authorization in the
            # session's own group (JWT payload check, no DB query).
            self.auth_dependencies.require_group_contributor(current_user, group_id)
            data_fields["game_group_external_id"] = group_id
            data_fields["logged_by"] = current_user["email"]

            # Attendees arrive as usernames (owner rule 2026-12-29 — the form
            # only offers member usernames; emails are also accepted from
            # legacy clients and decoded the same way).  Decode to canonical
            # users.email before validating membership, and write the resolved
            # emails so the row stays email-keyed like the rest of the data
            # layer.  Error details echo the submitted *usernames*, not emails.
            if session.attendees:
                member_emails = set(self._member_emails(group_id))
                resolved_attendees = []
                invalid = []
                for value, canonical in self.game_service.resolve_user_emails(
                    session.attendees
                ):
                    if canonical is None or canonical not in member_emails:
                        invalid.append(value)
                    else:
                        resolved_attendees.append(canonical)
                if invalid:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Attendees are not members of this game group: {', '.join(invalid)}",
                    )
                data_fields["attendees"] = resolved_attendees

            successful_ids, errors = self.db_service.upsert_records(
                "game_night_sessions",
                [(key_fields, data_fields)],
            )

            if errors:
                raise HTTPException(status_code=500, detail=f"Failed to create game night session: {errors[0]['error']}")

            return {
                "message": "Game night session created successfully",
                "session_id": str(successful_ids[0]),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to create game night session: {str(e)}")

    def _get_vote_counts(self, game_ids: str, current_user: dict, game_group_id: str = None):
        try:
            parsed_ids = None
            if game_ids is not None and game_ids.strip():
                parsed_ids = []
                for part in game_ids.split(","):
                    if not part.strip():
                        continue
                    try:
                        # Validate GUID7/UUID format; keep as strings for SQL binding
                        uuid.UUID(part.strip())
                    except ValueError:
                        raise HTTPException(
                            status_code=400,
                            detail="game_ids must be a comma-separated list of UUIDs",
                        )
                    parsed_ids.append(part.strip())

            cutoff = self.vote_window.active_cutoff(game_group_id)
            counts = self._vote_counts_by_game(
                game_ids=parsed_ids, cutoff=cutoff, game_group_id=game_group_id
            )
            # Keys arrive as uuid.UUID from the aggregate query; stringify for
            # the strict Dict[str, int] response model (the wire always did).
            return {
                "vote_counts": {str(gid): count for gid, count in counts.items()},
                "cutoff": cutoff.isoformat(),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve vote counts: {str(e)}")

    def _get_voters(self, current_user: dict, game_group_id: str = None):
        """Distinct usernames of members with an active next-play vote.

        Uses the same activity window as the requested-games grid (votes since
        the last logged session, at most 14 days back) and the same group
        scoping, so the list matches the votes shown above it. Only the
        username is exposed — never the vote value, which game was voted on,
        or the voter's email (votes by accounts with no username row are
        dropped rather than falling back to their email).
        """
        try:
            cutoff = self.vote_window.active_cutoff(game_group_id)
            where_group = "AND v.game_group_external_id = %s" if game_group_id is not None else ""
            query = f"""
                SELECT DISTINCT u.username
                FROM game_votes v
                JOIN users u ON u.email = v.user_email
                WHERE v.created_at > %s {where_group}
                  AND u.username IS NOT NULL AND u.username <> ''
                ORDER BY u.username
            """
            params = [cutoff]
            if game_group_id is not None:
                params.append(game_group_id)
            conn = self.db_service.get_connection()
            try:
                with conn.cursor() as cursor:
                    cursor.execute(query, params)
                    voters = [row[0] for row in cursor.fetchall()]
            finally:
                conn.close()
            return {"voters": voters, "cutoff": cutoff.isoformat()}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve voters: {str(e)}")

    def _get_requested_games(self, limit: int, current_user: dict, game_group_id: str = None):
        try:
            cutoff = self.vote_window.active_cutoff(game_group_id)

            # Count active votes per game within the window (single aggregate query)
            counts = self._vote_counts_by_game(cutoff=cutoff, game_group_id=game_group_id)
            if not counts:
                return {"games": []}

            vote_counts = Counter(counts)
            top_game_ids = [gid for gid, _ in vote_counts.most_common(limit)]

            # Fetch game details for those external IDs
            games = self.db_service.read_table(
                table_name="games",
                filter_criteria=[{"col": "external_id", "op": "IN", "val": top_game_ids}],
                columns=["external_id", "title", "bgg_rating", "short_description", "image_url", "bgg_link", "rules_link", "min_players", "max_players"],
            )

            # Attach vote counts and return sorted by count descending
            game_map = {g["external_id"]: g for g in games}
            result = []
            for gid, count in vote_counts.most_common(limit):
                if gid in game_map:
                    game = dict(game_map[gid])
                    game["next_play_vote_count"] = count
                    result.append(game)

            # Decimal -> float (same reason as the games list; keeps the
            # requested-games wire format identical to the pre-model path).
            return {"games": self.request_helpers.rows_decimals_to_float(result)}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve requested games: {str(e)}")

    def _delete_game_night_session(self, session_id: str, current_user: dict):
        try:
            conn = self.db_service.get_connection()
            try:
                from psycopg2 import sql
                with conn.cursor() as cursor:
                    # The request carries no group id — take it from the row
                    # and require the admin authorization in that group.
                    cursor.execute(
                        "SELECT game_group_external_id FROM game_night_sessions WHERE external_id = %s::uuid",
                        [session_id],
                    )
                    group_row = cursor.fetchone()
                    if not group_row:
                        raise HTTPException(status_code=404, detail=f"Game night session {session_id} not found")
                    self.auth_dependencies.require_group_admin(current_user, str(group_row[0]))

                    cursor.execute(
                        sql.SQL("DELETE FROM game_night_sessions WHERE external_id = %s::uuid RETURNING external_id"),
                        [session_id],
                    )
                    row = cursor.fetchone()
                    if not row:
                        raise HTTPException(status_code=404, detail=f"Game night session {session_id} not found")
                    conn.commit()
            finally:
                conn.close()
            return {"message": "Game night session deleted successfully", "session_id": session_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete game night session: {str(e)}")

    def _get_comment_cutoff(self, current_user: dict, game_group_id: str = None) -> datetime:
        """Return the cutoff datetime: max(14 days ago, last session date in the group).

        Capped at now: a session can be logged with a future date (the form
        defaults to next Tuesday 18:00), and an uncapped future cutoff would
        hide every discussion comment."""
        now = datetime.now(timezone.utc)
        fourteen_days_ago = now - timedelta(days=VOTE_WINDOW_DAYS)
        latest_session_date = self.vote_window.latest_session_column("session_date", game_group_id)
        if latest_session_date:
            if isinstance(latest_session_date, str):
                latest_session_date = datetime.fromisoformat(latest_session_date)
                if latest_session_date.tzinfo is None:
                    latest_session_date = latest_session_date.replace(tzinfo=timezone.utc)
            return min(now, max(fourteen_days_ago, latest_session_date))
        return fourteen_days_ago

    def _get_discussion_comments(self, current_user: dict, game_group_id: str = None):
        try:
            cutoff = self._get_comment_cutoff(current_user, game_group_id)
            comment_filter = [{"col": "created_at", "op": ">", "val": cutoff}]
            if game_group_id is not None:
                comment_filter.append(
                    {"col": "game_group_external_id", "op": "=", "val": game_group_id}
                )
            comments = self.db_service.read_table(
                table_name="game_night_comments",
                filter_criteria=comment_filter,
                sort_by="created_at",
                sort_order="ASC",
            )
            # display_name is the transport form; the author_email data-layer
            # key never goes on the wire (owner rule 2026-12-29).
            return {"comments": self.request_helpers.strip_email_fields(
                comments, fields=("author_email",)
            )}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to retrieve discussion comments: {str(e)}")

    def _post_discussion_comment(self, comment: GameNightCommentCreate, current_user: dict):
        try:
            author_email = current_user["email"]
            username = current_user.get("username", "")
            is_guest = "gamegroupguest" in username.lower()

            if is_guest:
                display_name = (comment.contributor_name or "").strip() or "Anonymous Coward"
            else:
                display_name = username or author_email

            group_id = self.group_id_validator.validate_group_id_or_default(comment.game_group_id)
            self.auth_dependencies.require_group_contributor(current_user, group_id)
            data_fields = {
                "comment_text": comment.comment_text.strip(),
                "author_email": author_email,
                "display_name": display_name,
                "game_group_external_id": group_id,
            }

            successful_ids, errors = self.db_service.upsert_records(
                "game_night_comments",
                [({}, data_fields)],
            )
            if errors:
                raise HTTPException(status_code=500, detail=f"Failed to post comment: {errors[0]['error']}")

            return {
                "message": "Comment posted successfully",
                "comment_id": str(successful_ids[0]),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to post comment: {str(e)}")

    def _delete_discussion_comment(self, comment_id: str, current_user: dict):
        try:
            conn = self.db_service.get_connection()
            try:
                from psycopg2 import sql
                with conn.cursor() as cursor:
                    # The request carries no group id — take it from the row
                    # and require the admin authorization in that group.
                    cursor.execute(
                        "SELECT game_group_external_id FROM game_night_comments WHERE external_id = %s::uuid",
                        [comment_id],
                    )
                    group_row = cursor.fetchone()
                    if not group_row:
                        raise HTTPException(status_code=404, detail=f"Comment {comment_id} not found")
                    self.auth_dependencies.require_group_admin(current_user, str(group_row[0]))

                    cursor.execute(
                        sql.SQL("DELETE FROM game_night_comments WHERE external_id = %s::uuid RETURNING external_id"),
                        [comment_id],
                    )
                    row = cursor.fetchone()
                    if not row:
                        raise HTTPException(status_code=404, detail=f"Comment {comment_id} not found")
                    conn.commit()
            finally:
                conn.close()
            return {"message": "Comment deleted successfully", "comment_id": comment_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete comment: {str(e)}")

    def _vote_counts_by_game(self, game_ids: list = None, cutoff: datetime = None, game_group_id: str = None) -> dict:
        """Count active next-play votes per game in a single aggregate query.

        Args:
            game_ids: Optional list of external (GUID7 UUID) game ids to restrict
                the count to. When None, every game with an active vote is included.
            cutoff: Oldest timestamp that still counts as an active vote —
                callers pass VoteWindow.active_cutoff(). Falls back to a bare
                14 days ago if omitted.
            game_group_id: Optional external (GUID7 UUID) game group id to scope
                the count to.

        Returns:
            Dict of {game_external_id (uuid.UUID): vote_count}. Games with no
            active votes are omitted, so callers should use ``.get(game_id, 0)``.
        """
        if game_ids is not None and not game_ids:
            return {}
        if cutoff is None:
            cutoff = datetime.now(timezone.utc) - timedelta(days=14)

        # psycopg2 adapts a list of str as text[]; cast to uuid[] so the
        # comparison against the uuid column type-checks.
        where_group = "AND game_group_external_id = %s" if game_group_id is not None else ""
        where_game = "AND game_external_id = ANY(%s::uuid[])" if game_ids is not None else ""
        params = [cutoff]
        if game_group_id is not None:
            params.append(game_group_id)
        if game_ids is not None:
            params.append([str(g) for g in game_ids])
        query = f"""
            SELECT game_external_id, COUNT(*) AS vote_count
            FROM game_votes
            WHERE created_at > %s {where_group} {where_game}
            GROUP BY game_external_id
        """

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(query, params)
                return {row[0]: row[1] for row in cursor.fetchall()}
        finally:
            conn.close()
