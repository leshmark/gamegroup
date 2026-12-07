"""Admin routes for user and system administration"""

import base64

import psycopg2
from fastapi import APIRouter, HTTPException, Depends, Request

from ..auth.auth_service import AuthService
from ..request_helpers import RequestHelpers
from .models import (
    AuthorizationListResponse,
    GameGroupImageUpload,
    GameGroupListResponse,
    GameGroupMemberRequest,
    GameGroupUpsert,
    GroupDeleteResponse,
    GroupImageUploadResponse,
    GroupMemberAddResponse,
    GroupMemberRemoveResponse,
    GroupUpsertResponse,
    GroupUserListResponse,
    MagicLinkRequest,
    MagicLinkResponse,
    UserDeleteResponse,
    UserListResponse,
    UserUpsert,
    UserUpsertResponse,
    VoteHistoryResponse,
)
from database_service import DatabaseService
from auth_dependencies import AuthDependencies
from group_id_validator import GroupIdValidator

# Uploaded group logos: size cap and the formats whose magic bytes we accept.
# The declared MIME type is only a claim; the signature check is what counts.
MAX_GROUP_IMAGE_BYTES = 5 * 1024 * 1024
GROUP_IMAGE_SIGNATURES = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),  # plus "WEBP" at offset 8, checked separately
}


class AdminRouter:
    def __init__(self):
        self.db_service = DatabaseService()
        self.auth_dependencies = AuthDependencies()
        self.auth_service = AuthService(self.db_service)
        self.group_id_validator = GroupIdValidator(self.db_service)
        self.request_helpers = RequestHelpers()
        self.router = self._build_router()

    def _build_router(self) -> APIRouter:
        router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
        require_admin = self.auth_dependencies._get_require_admin_dependency()
        # Group administration (create/update/delete groups, add/remove
        # members) additionally requires the is_groups_admin authorization; the
        # read-only group endpoints stay plain-admin so every admin keeps the
        # group selector and per-group user grid.
        require_groups_admin = (
            self.auth_dependencies._get_require_groups_admin_dependency()
        )

        @router.get("/authorization", response_model=AuthorizationListResponse)
        def get_authorizations(current_user: dict = Depends(require_admin)):
            """Get a list of all available authorizations/roles in the system (admin access required)"""
            return self._get_authorizations(current_user)

        @router.get("/vote-history", response_model=VoteHistoryResponse)
        def get_vote_history(
            game_group_id: str = None,
            current_user: dict = Depends(require_admin),
        ):
            """Return each game's next-play vote counts for the last 12 calendar weeks.

            ``game_group_id`` is the game group's GUID7 external id; when given,
            only that group's votes are counted.
            """
            return self._get_vote_history(current_user, game_group_id)

        @router.get("/game-group", response_model=GameGroupListResponse)
        def get_game_groups(current_user: dict = Depends(require_admin)):
            """List all game groups with their member counts (admin access required)"""
            return self._get_game_groups(current_user)

        # Stays 200: create-or-update depending on external_id (upsert semantics).
        @router.post("/game-group", response_model=GroupUpsertResponse)
        def upsert_game_group(
            group: GameGroupUpsert,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Create or update a game group (groups admin access required)"""
            return self._upsert_game_group(group, current_user)

        @router.post(
            "/game-group/{group_id}/image", response_model=GroupImageUploadResponse
        )
        def upload_game_group_image(
            group_id: str,
            upload: GameGroupImageUpload,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Upload/replace a game group's logo image (groups admin access required)"""
            return self._upload_game_group_image(group_id, upload)

        @router.delete("/game-group/{group_id}", response_model=GroupDeleteResponse)
        def delete_game_group(
            group_id: str,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Delete a game group by GUID7 external id (groups admin access required)"""
            return self._delete_game_group(group_id, current_user)

        @router.get(
            "/game-group/{group_id}/user", response_model=GroupUserListResponse
        )
        def get_group_users(
            group_id: str,
            limit: int = 20,
            offset: int = 0,
            sort_by: str = "created_at",
            sort_order: str = "DESC",
            current_user: dict = Depends(require_admin),
        ):
            """List the users who belong to a game group (admin access required)"""
            return self._get_group_users(
                group_id, limit, offset, sort_by, sort_order, current_user
            )

        # 201 when the membership row is created; re-adding an existing member
        # is now 409 (was a 200 "already a member" dict). The frontend gate
        # accepts 200/201 and surfaces detail for the 409.
        @router.post(
            "/game-group/{group_id}/user",
            status_code=201,
            response_model=GroupMemberAddResponse,
        )
        def add_group_user(
            group_id: str,
            member: GameGroupMemberRequest,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Add an existing user to a game group (groups admin access required)"""
            return self._add_group_user(group_id, member, current_user)

        @router.delete(
            "/game-group/{group_id}/user/{user_email}",
            response_model=GroupMemberRemoveResponse,
        )
        def remove_group_user(
            group_id: str,
            user_email: str,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Remove a user from a game group (groups admin access required)"""
            return self._remove_group_user(group_id, user_email, current_user)

        @router.get("/user", response_model=UserListResponse)
        def get_users(
            limit: int = 20,
            offset: int = 0,
            sort_by: str = "created_at",
            sort_order: str = "DESC",
            filter_criteria: str = None,
            current_user: dict = Depends(require_admin),
        ):
            """Get one or more users in the system (admin access required) with filtering and pagination"""
            try:
                parsed_filter = DatabaseService.parse_http_filter_criteria(filter_criteria) if filter_criteria else None
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            return self._get_users(limit, offset, sort_by, sort_order, parsed_filter, current_user)

        # Stays 200: keyed on username (upsert semantics).
        @router.post("/user", response_model=UserUpsertResponse)
        def upsert_user(
            user: UserUpsert,
            current_user: dict = Depends(require_admin),
        ):
            """Upsert user information (admin access required)"""
            return self._upsert_user(user, current_user)

        @router.post("/user/magic-link", response_model=MagicLinkResponse)
        def issue_magic_link(
            link_request: MagicLinkRequest,
            request: Request,
            current_user: dict = Depends(require_admin),
        ):
            """Generate a reusable (non-one-time) magic link for an existing
            user and return it for out-of-band delivery (admin access required)"""
            return self._issue_magic_link(link_request, request)

        @router.delete("/user/{username}", response_model=UserDeleteResponse)
        def delete_user(
            username: str,
            current_user: dict = Depends(require_admin),
        ):
            """Delete a user from the system by username (admin access required)"""
            return self._delete_user(username, current_user)

        return router

    def _get_authorizations(self, current_user: dict):
        return {
            "authorizations": [
                "is_viewer",
                "is_contributor",
                "is_admin",
                "is_groups_admin",
            ]
        }  # available authorization levels

    def _get_vote_history(self, current_user: dict, game_group_id: str = None):
        try:
            # The client addresses groups by GUID7; the soft-link column holds
            # the same external id.
            group_external_id = None
            if game_group_id:
                group_external_id = self.group_id_validator.validate_group(game_group_id)["external_id"]

            conn = self.db_service.get_connection()
            try:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        WITH weeks AS (
                            SELECT generate_series(
                                date_trunc('week', CURRENT_DATE) - INTERVAL '11 weeks',
                                date_trunc('week', CURRENT_DATE),
                                INTERVAL '1 week'
                            )::date AS week_start
                        ),
                        weekly_votes AS (
                            SELECT
                                game_external_id,
                                date_trunc('week', created_at)::date AS week_start,
                                COUNT(*) AS vote_count
                            FROM game_votes
                            WHERE created_at >= date_trunc('week', CURRENT_DATE) - INTERVAL '11 weeks'
                              AND (%s::UUID IS NULL OR game_group_external_id = %s)
                            GROUP BY game_external_id, date_trunc('week', created_at)::date
                        )
                        SELECT
                            game.external_id,
                            game.title,
                            json_agg(
                                json_build_object(
                                    'week_start', weeks.week_start,
                                    'vote_count', COALESCE(weekly_votes.vote_count, 0)
                                )
                                ORDER BY weeks.week_start
                            ) AS weekly_votes
                        FROM games AS game
                        CROSS JOIN weeks
                        LEFT JOIN weekly_votes
                            ON weekly_votes.game_external_id = game.external_id
                            AND weekly_votes.week_start = weeks.week_start
                        GROUP BY game.external_id, game.title
                        ORDER BY LOWER(game.title), game.external_id
                        """,
                        (group_external_id, group_external_id),
                    )
                    rows = cursor.fetchall()
            finally:
                conn.close()

            games = [
                {
                    "game_id": str(game_id),  # uuid.UUID from the query
                    "title": title,
                    "weekly_votes": weekly_votes,
                }
                for game_id, title, weekly_votes in rows
            ]
            weeks = games[0]["weekly_votes"] if games else []
            return {
                "weeks": [week["week_start"] for week in weeks],
                "games": games,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve vote history: {str(e)}"
            )

    def _get_users(self, limit, offset, sort_by, sort_order, filter_criteria, current_user):
        try:
            # View over users + game_group_users so each row still carries a
            # comma-separated ``authorizations`` string for the frontend.
            users = self.db_service.read_table(
                table_name="users_with_authorizations",
                filter_criteria=filter_criteria,
                columns=None,
                sort_by=sort_by,
                sort_order=sort_order.upper(),
                limit=limit,
                offset=offset,
            )
            count = self.db_service.read_table(
                table_name="users_with_authorizations",
                filter_criteria=filter_criteria,
                count_only=True,
            )
            return {"users": users, "count": count}
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve users: {str(e)}"
            )

    def _upsert_user(self, user: UserUpsert, current_user: dict):
        try:
            authorizations = []
            if user.is_viewer:
                authorizations.append("is_viewer")
            if user.is_contributor:
                authorizations.append("is_contributor")
            if user.is_admin:
                authorizations.append("is_admin")
            if user.is_groups_admin:
                authorizations.append("is_groups_admin")

            authorizations_str = ",".join(authorizations) if authorizations else ""

            record = (
                {"username": user.username},
                {
                    "email": user.email,
                },
            )

            successful_ids, errors = self.db_service.upsert_records("users", [record])

            if errors:
                raise HTTPException(
                    status_code=500, detail=f"Failed to upsert user: {errors[0]['error']}"
                )

            user_id = successful_ids[0]

            # Authorizations live on the game_group_users membership row and
            # are scoped to the group the admin panel is managing; without a
            # group in the request they fall back to the Default group (which
            # every pre-existing user belongs to).
            if user.game_group_id:
                target_group = self.group_id_validator.validate_group(user.game_group_id)
            else:
                default_group = self.db_service.read_table(
                    table_name="game_groups",
                    filter_criteria=[{"col": "name", "op": "=", "val": "Default"}],
                    columns=["external_id", "name"],
                )
                if not default_group:
                    raise HTTPException(
                        status_code=500, detail="Default game group is missing"
                    )
                target_group = default_group[0]

            membership_record = (
                {
                    "game_group_external_id": target_group["external_id"],
                    "user_email": user.email,
                },
                {"authorizations": authorizations_str},
            )

            _, membership_errors = self.db_service.upsert_records(
                "game_group_users", [membership_record]
            )

            if membership_errors:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to upsert user authorizations: {membership_errors[0]['error']}",
                )
            return {
                "message": "User upserted successfully",
                "user_id": str(user_id),
                "email": user.email,
                "username": user.username,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to upsert user: {str(e)}")

    def _delete_user(self, username: str, current_user: dict):
        try:
            # Membership rows carry the user's authorizations and are soft-linked
            # by email; remove them alongside the account so a re-added user with
            # the same email does not inherit stale authorizations.
            user_rows = self.db_service.read_table(
                table_name="users",
                filter_criteria=[{"col": "username", "op": "=", "val": username}],
                columns=["email"],
            )
            if user_rows:
                self.db_service.delete_records(
                    "game_group_users", [{"user_email": user_rows[0]["email"]}]
                )

            successful_ids, errors = self.db_service.delete_records("users", [{"username": username}])

            if errors:
                error_detail = errors[0]["error"]
                if "No record found" in error_detail:
                    raise HTTPException(status_code=404, detail=f"User with username '{username}' not found")
                else:
                    raise HTTPException(status_code=500, detail=f"Failed to delete user: {error_detail}")

            deleted_id = successful_ids[0]
            return {
                "message": f"User '{username}' deleted successfully",
                "username": username,
                "user_id": str(deleted_id),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete user: {str(e)}")

    def _issue_magic_link(self, link_request: MagicLinkRequest, request: Request):
        """Issue a reusable (non-one-time) magic link for an existing user.

        Admin-only by construction: unlike the public request-link endpoint,
        this one hands the link back to the caller for out-of-band delivery,
        so it must never be reachable unauthenticated.
        """
        email = link_request.email
        try:
            if not self.auth_service.verify_user_exists(email):
                raise HTTPException(status_code=404, detail=f"User '{email}' not found")
            magic_link = self.auth_service.build_magic_link(
                email, base_url=self.request_helpers.extract_base_url(request), one_time_link=False
            )
            return {"message": "Magic link generated", "magic_link": magic_link}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Magic Link generation error: {str(e)}")

    # ------------------------------------------------------------------
    # Game group administration
    # ------------------------------------------------------------------

    def _get_game_groups(self, current_user: dict):
        try:
            groups = self.db_service.read_table(
                table_name="game_groups",
                columns=[
                    "external_id",
                    "name",
                    "description",
                    "image_content_type",
                ],
                sort_by="name",
                sort_order="ASC",
            )
            for group in groups:
                # str(): strict response model can't take psycopg2's
                # uuid.UUID objects (jsonable_encoder stringified them before).
                group["external_id"] = str(group["external_id"])
                group["member_count"] = self.db_service.read_table(
                    table_name="game_group_users",
                    filter_criteria=[
                        {"col": "game_group_external_id", "op": "=", "val": group["external_id"]}
                    ],
                    count_only=True,
                )
                # Presence flag only — the bytes themselves are served by the
                # dedicated image endpoint, never shipped in list payloads.
                group["has_image"] = bool(group.pop("image_content_type", None))
            return {"game_groups": groups, "count": len(groups)}
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve game groups: {str(e)}"
            )

    def _upsert_game_group(self, group: GameGroupUpsert, current_user: dict):
        try:
            if group.external_id:
                existing = self.group_id_validator.validate_group(group.external_id)
                # name is UNIQUE; reject a rename that collides with another group
                clashes = self.db_service.read_table(
                    table_name="game_groups",
                    filter_criteria=[
                        {"col": "name", "op": "=", "val": group.name},
                        {"col": "external_id", "op": "!=", "val": existing["external_id"]},
                    ],
                    columns=["external_id"],
                )
                if clashes:
                    raise HTTPException(
                        status_code=409,
                        detail=f"A game group named '{group.name}' already exists",
                    )
                record = (
                    {"external_id": existing["external_id"]},
                    {"name": group.name, "description": group.description or ""},
                )
            else:
                # Creates are keyed on name (UNIQUE), which also makes the seed
                # of the Default group idempotent.
                record = (
                    {"name": group.name},
                    {"description": group.description or ""},
                )

            successful_ids, errors = self.db_service.upsert_records(
                "game_groups", [record]
            )
            if errors:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to upsert game group: {errors[0]['error']}",
                )
            return {
                "message": "Game group upserted successfully",
                "group_id": str(successful_ids[0]),
                "name": group.name,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to upsert game group: {str(e)}"
            )

    def _upload_game_group_image(self, group_id: str, upload: GameGroupImageUpload):
        try:
            group = self.group_id_validator.validate_group(group_id)

            content_type = (upload.content_type or "").strip().lower()
            if content_type not in GROUP_IMAGE_SIGNATURES:
                raise HTTPException(
                    status_code=415,
                    detail=(
                        f"Unsupported image type '{content_type}'; "
                        "allowed: " + ", ".join(sorted(GROUP_IMAGE_SIGNATURES))
                    ),
                )

            try:
                data = base64.b64decode(upload.image_base64, validate=True)
            except Exception:
                raise HTTPException(
                    status_code=400, detail="image_base64 is not valid base64"
                )

            if not data:
                raise HTTPException(status_code=400, detail="Image is empty")
            if len(data) > MAX_GROUP_IMAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Image exceeds the "
                        f"{MAX_GROUP_IMAGE_BYTES // (1024 * 1024)} MB limit"
                    ),
                )

            # Sniff the actual format; the declared MIME type must match.
            if content_type == "image/webp":
                matches = data.startswith(b"RIFF") and data[8:12] == b"WEBP"
            else:
                matches = any(
                    data.startswith(sig)
                    for sig in GROUP_IMAGE_SIGNATURES[content_type]
                )
            if not matches:
                raise HTTPException(
                    status_code=400,
                    detail="Image content does not match its declared type",
                )

            # BYTEA can't ride the generic upsert (its values are inlined as
            # base64-of-text), so write with a parameterized query instead.
            conn = self.db_service.get_connection()
            try:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE game_groups
                        SET image = %s,
                            image_content_type = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE external_id = %s
                        """,
                        (psycopg2.Binary(data), content_type, group["external_id"]),
                    )
                conn.commit()
            finally:
                conn.close()

            return {
                "message": "Group image uploaded successfully",
                "group_id": str(group["external_id"]),
                "size": len(data),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to upload group image: {str(e)}"
            )

    def _delete_game_group(self, group_id: str, current_user: dict):
        try:
            group = self.group_id_validator.validate_group(group_id)
            if group["name"] == "Default":
                raise HTTPException(
                    status_code=409, detail="Cannot delete the Default game group"
                )

            # Groups are soft-linked, so deleting one would orphan (or silently
            # re-home) its activity; require it be emptied or moved first.
            activity_tables = (
                "game_votes",
                "game_night_sessions",
                "game_night_comments",
            )
            activity_count = 0
            for table in activity_tables:
                activity_count += self.db_service.read_table(
                    table_name=table,
                    filter_criteria=[
                        {"col": "game_group_external_id", "op": "=", "val": group["external_id"]}
                    ],
                    count_only=True,
                )
            if activity_count:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Cannot delete game group '{group['name']}': it still has "
                        f"{activity_count} activity record(s)"
                    ),
                )

            # Membership rows are soft-linked; clear them first
            # (a group with no members is not an error).
            self.db_service.delete_records(
                "game_group_users", [{"game_group_external_id": group["external_id"]}]
            )

            successful_ids, errors = self.db_service.delete_records(
                "game_groups", [group["external_id"]]
            )
            if errors:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to delete game group: {errors[0]['error']}",
                )
            return {
                "message": f"Game group '{group['name']}' deleted successfully",
                "group_id": str(group["external_id"]),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to delete game group: {str(e)}"
            )

    def _get_group_users(self, group_id, limit, offset, sort_by, sort_order, current_user):
        try:
            group = self.group_id_validator.validate_group(group_id)
            memberships = self.db_service.read_table(
                table_name="game_group_users",
                filter_criteria=[
                    {"col": "game_group_external_id", "op": "=", "val": group["external_id"]}
                ],
                columns=["user_email", "authorizations"],
            )
            auth_by_email = {
                m["user_email"]: (m.get("authorizations") or "")
                for m in memberships
            }
            emails = list(auth_by_email)
            if not emails:
                return {"users": [], "count": 0}

            # Two-step listing: the junction table gives the member emails, then
            # the users view supplies the rows.  The view's ``authorizations``
            # is the union across groups; replace it with this group's own
            # per-membership values so edits are group-independent.
            filter_criteria = [{"col": "email", "op": "IN", "val": emails}]
            users = self.db_service.read_table(
                table_name="users_with_authorizations",
                filter_criteria=filter_criteria,
                sort_by=sort_by,
                sort_order=sort_order.upper(),
                limit=limit,
                offset=offset,
            )
            for user in users:
                user["authorizations"] = auth_by_email.get(user.get("email"), "")
            count = self.db_service.read_table(
                table_name="users_with_authorizations",
                filter_criteria=filter_criteria,
                count_only=True,
            )
            return {"users": users, "count": count}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve game group users: {str(e)}"
            )

    def _add_group_user(self, group_id: str, member: GameGroupMemberRequest, current_user: dict):
        try:
            group = self.group_id_validator.validate_group(group_id)

            user_rows = self.db_service.read_table(
                table_name="users",
                filter_criteria=[{"col": "email", "op": "=", "val": member.email}],
                columns=["email"],
            )
            if not user_rows:
                raise HTTPException(
                    status_code=404, detail=f"User with email '{member.email}' not found"
                )

            existing = self.db_service.read_table(
                table_name="game_group_users",
                filter_criteria=[
                    {"col": "game_group_external_id", "op": "=", "val": group["external_id"]},
                    {"col": "user_email", "op": "=", "val": member.email},
                ],
                columns=["user_email"],
            )
            if existing:
                # Conflict instead of 200-with-message dict; the frontend
                # already surfaces the "detail" text on non-200.
                raise HTTPException(
                    status_code=409,
                    detail=f"User '{member.email}' is already a member of game group '{group['name']}'",
                )

            record = (
                {"game_group_external_id": group["external_id"], "user_email": member.email},
                {"authorizations": ""},
            )
            _, errors = self.db_service.upsert_records("game_group_users", [record])
            if errors:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to add user to game group: {errors[0]['error']}",
                )
            return {
                "message": f"User '{member.email}' added to game group '{group['name']}'",
                "group_id": str(group["external_id"]),
                "email": member.email,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to add user to game group: {str(e)}"
            )

    def _remove_group_user(self, group_id: str, user_email: str, current_user: dict):
        try:
            group = self.group_id_validator.validate_group(group_id)
            successful_ids, errors = self.db_service.delete_records(
                "game_group_users",
                [{"game_group_external_id": group["external_id"], "user_email": user_email}],
            )
            if errors:
                error_detail = errors[0]["error"]
                if "No record found" in error_detail:
                    raise HTTPException(
                        status_code=404,
                        detail=f"User '{user_email}' is not a member of game group '{group['name']}'",
                    )
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to remove user from game group: {error_detail}",
                )
            return {
                "message": f"User '{user_email}' removed from game group '{group['name']}'",
                "group_id": str(group["external_id"]),
                "email": user_email,
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to remove user from game group: {str(e)}"
            )


_handler = AdminRouter()
router = _handler.router
