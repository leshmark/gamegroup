"""Game routes for game library management"""

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from fastapi.responses import StreamingResponse
import json
import logging
import io

from .models import (
    AddGameByBGGResponse,
    AddGameByBGGLink,
    CSVUploadResponse,
    GameCreate,
    GameDeleteResponse,
    GameListResponse,
    GameUpsertResponse,
    VoteRequest,
    VoteStatusResponse,
    VoteToggleResponse,
)
from .game_service import GameDataService
from .bgg_scraper import BGGScraper
from .csv_service import CSVService
from .vote_service import DuplicateVoteError, VoteService
from database_service import DatabaseService
from auth_dependencies import AuthDependencies
from group_id_validator import GroupIdValidator
from ..request_helpers import RequestHelpers

logger = logging.getLogger(__name__)


class GameRouter:
    def __init__(self):
        self.db_service = DatabaseService()
        self.auth_dependencies = AuthDependencies()
        self.bgg_scraper = BGGScraper()
        self.game_service = GameDataService(self.db_service)
        self.csv_service = CSVService(self.db_service, self.game_service)
        self.vote_service = VoteService(self.db_service)
        self.group_id_validator = GroupIdValidator(self.db_service)
        self.request_helpers = RequestHelpers()
        self.router = self._build_router()

    def _build_router(self) -> APIRouter:
        router = APIRouter(prefix="/api/v1/game", tags=["game"])
        require_viewer = self.auth_dependencies._get_require_viewer_dependency()
        require_contributor = self.auth_dependencies._get_require_contributor_dependency()
        require_groups_admin = (
            self.auth_dependencies._get_require_groups_admin_dependency()
        )

        @router.get("", response_model=GameListResponse)
        def get_games(
            limit: int = 20,
            offset: int = 0,
            sort_by: str = None,
            sort_order: str = "ASC",
            filter_criteria: str = None,
            search: str = None,
            columns=None,
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Retrieve the list of games with pagination, optional sorting, filtering, and full-text search.
            ``game_group_id`` (external GUID7 id) is REQUIRED: results are limited to games owned by
            members of that group, and the caller must hold viewer authorization in that group."""
            if not game_group_id:
                raise HTTPException(
                    status_code=400,
                    detail="game_group_id query parameter is required",
                )
            try:
                parsed_filter = DatabaseService.parse_http_filter_criteria(filter_criteria) if filter_criteria else None
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            group_id = self.group_id_validator.validate_group_id(game_group_id)
            # Group-scoped read: the viewer authorization must be held in
            # that group (JWT payload check, no DB query).
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_games(limit, offset, sort_by, sort_order, parsed_filter, search, columns, current_user, game_group_id=group_id)

        # Stays 200 on create: this is an upsert (bgg_link+owner or title+owner
        # key), not a pure create, and the frontend gates on 200.
        @router.post("", response_model=GameUpsertResponse)
        def upsert_game(
            game: GameCreate,
            current_user: dict = Depends(require_contributor),
        ):
            """Add or update a game in the library (contributor access required). Uses bgg_link+owner or title+owner as unique key."""
            return self._upsert_game(game, current_user)

        @router.post(
            "/action/add-game-by-bgg-link", response_model=AddGameByBGGResponse
        )
        def upsert_game_by_bgg_link(
            request: AddGameByBGGLink,
            current_user: dict = Depends(require_contributor),
        ):
            """Add or update a game from a BoardGameGeek URL, optionally using cached BGG JSON first (contributor access required). Uses bgg_link+owner as unique key."""
            return self._upsert_game_by_bgg_link(request, current_user)

        # Partial imports stay 200 with the per-row "errors" list by design.
        @router.post("/upload-csv", response_model=CSVUploadResponse)
        async def upload_games_csv(
            file: UploadFile = File(...),
            current_user: dict = Depends(require_contributor),
        ):
            """Upload CSV file to bulk import games (contributor access required)"""
            return await self._upload_games_csv(file, current_user)

        @router.get("/download-csv")
        def download_games_csv(
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Download the game library as a CSV file, scoped to one game group.
            ``game_group_id`` (external GUID7 id) is REQUIRED; the caller must hold
            viewer authorization in that group."""
            if not game_group_id:
                raise HTTPException(
                    status_code=400,
                    detail="game_group_id query parameter is required",
                )
            group_id = self.group_id_validator.validate_group_id(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._download_games_csv(current_user, game_group_id=group_id)

        @router.delete("/{game_id}", response_model=GameDeleteResponse)
        def delete_game(
            game_id: str,
            current_user: dict = Depends(require_groups_admin),
        ):
            """Delete a game from the library by external GUID7 id
            (groups-admin access required — the catalog is global, so deletion
            is gated above per-group admin; owner decision 2026-12-04)"""
            return self._delete_game(game_id, current_user)

        @router.get("/{game_id}/vote", response_model=VoteStatusResponse)
        def get_game_votes(
            game_id: str,
            game_group_id: str = None,
            current_user: dict = Depends(require_viewer),
        ):
            """Get vote information for a game by external GUID7 id (viewer access required). Returns all votes and aggregate data.
            Optionally scope to a game group via its external GUID7 id (?game_group_id=...)."""
            group_id = self.group_id_validator.validate_group_id_or_default(game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._get_game_votes(game_id, current_user, game_group_id=group_id)

        # Toggle (add or remove), so 200 either way; vote_id is only present
        # on the add branch (response_model_exclude_none keeps the wire shape).
        @router.post(
            "/{game_id}/vote",
            response_model=VoteToggleResponse,
            response_model_exclude_none=True,
        )
        def vote_on_game(
            game_id: str,
            vote_request: VoteRequest,
            current_user: dict = Depends(require_viewer),
        ):
            """Record or remove a vote for a game (viewer access required). True = add vote, False = remove vote."""
            group_id = self.group_id_validator.validate_group_id_or_default(vote_request.game_group_id)
            self.auth_dependencies.require_group_viewer(current_user, group_id)
            return self._vote_on_game(game_id, vote_request, current_user, game_group_id=group_id)

        return router

    def _get_games(self, limit, offset, sort_by, sort_order, filter_criteria, search, columns, current_user, game_group_id: str = None):
        try:
            search_cols = ["title", "owner"] if search else None
            combined_filter = list(filter_criteria or [])
            if game_group_id:
                # game_group_id is already resolved/validated by the caller.
                # Narrow the library to games whose owner is a member of the
                # selected group (owner is resolved by the games_with_users
                # view from the games_users junction table).
                members = self.db_service.read_table(
                    table_name="game_group_users",
                    filter_criteria=[
                        {"col": "game_group_external_id", "op": "=", "val": game_group_id}
                    ],
                    columns=["user_email"],
                )
                member_emails = [m["user_email"] for m in members]
                if not member_emails:
                    return {"games": [], "total": 0, "limit": limit, "offset": offset}
                combined_filter.append(
                    {"col": "owner_email", "op": "IN", "val": member_emails}
                )
            # games_with_users view resolves owner/favorited_by/contributors from
            # the games_users junction table (games itself has no user columns).
            games = self.db_service.read_table(
                table_name="games_with_users",
                filter_criteria=combined_filter,
                columns=columns,
                sort_by=sort_by,
                sort_order=sort_order.upper(),
                limit=limit,
                offset=offset,
                search_query=search,
                search_columns=search_cols,
            )
            total_count = self.db_service.read_table(
                table_name="games_with_users",
                filter_criteria=combined_filter,
                columns=columns,
                count_only=True,
                search_query=search,
                search_columns=search_cols,
            )
            # Decimal -> float: pydantic's Any serializer would emit
            # bgg_rating as a JSON string (game_card formats it :.1f).
            # Strip email-only join-key columns at the route boundary
            # (owner rule 2026-12-29): owner_email drives the group-scope
            # filter above and contributor_email is a data-layer key, but
            # neither may reach the wire — not even when the client asks for
            # them via columns= (the view's display columns are username-
            # keyed: owner, favorited_by, contributors).
            rows = self.request_helpers.strip_email_fields(
                games, fields=("owner_email", "contributor_email")
            )
            return {"games": self.request_helpers.rows_decimals_to_float(rows), "total": total_count, "limit": limit, "offset": offset}
        except HTTPException:
            # don't rewrap intentional HTTP errors as 500
            raise
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve games: {str(e)}"
            )

    def _upsert_game(self, game: GameCreate, current_user: dict):
        try:
            # Validate the owner before touching the games table: a bad owner
            # must not leave a half-created game behind.  The junction write
            # itself resolves usernames to canonical emails (GameDataService).
            if game.owner is not None:
                self.game_service.validate_owner_known(game.owner)

            if game.game_id is not None:
                # game_id carries the external GUID7 id of the game to update
                key_fields = {"external_id": game.game_id}
            elif game.bgg_link:
                key_fields = {"bgg_link": game.bgg_link}
            else:
                key_fields = {"title": game.title}

            # owner / favorited_by live in the games_users junction table now,
            # so they are excluded from the games row itself.
            data_fields = game.model_dump(
                exclude_none=True, exclude={"game_id", "owner", "favorited_by"}
            )

            if data_fields:
                game_id = self.game_service.upsert_game(
                    key_fields=key_fields,
                    data_fields=data_fields,
                    error_message="Failed to add/update game"
                )
            else:
                # Junction-only request (e.g. favorite toggle): no games row
                # fields to write, just resolve/validate the target game.
                lookup = (
                    [{"col": "external_id", "op": "=", "val": game.game_id}]
                    if game.game_id is not None
                    else [
                        {"col": col, "op": "=", "val": val}
                        for col, val in key_fields.items()
                    ]
                )
                existing = self.db_service.read_table(
                    "games",
                    filter_criteria=lookup,
                    columns=["external_id"],
                    limit=1,
                )
                if not existing:
                    raise HTTPException(
                        status_code=404,
                        detail="Game not found for the provided key fields",
                    )
                game_id = existing[0]["external_id"]

            if game.owner is not None:
                self.game_service.replace_games_users_role(
                    game_id, "owner", [game.owner]
                )
            if game.favorited_by is not None:
                self.game_service.replace_games_users_role(
                    game_id, "favorite", game.favorited_by
                )
            self.game_service.add_games_users_contributor(
                game_id, current_user["email"]
            )

            # str(): psycopg2 hands back uuid.UUID objects for external ids;
            # jsonable_encoder already stringified them on the wire before —
            # the strict response model now requires the real thing.
            return {"message": "Game added/updated successfully", "game_id": str(game_id)}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to add/update game: {str(e)}")

    def _upsert_game_by_bgg_link(self, request: AddGameByBGGLink, current_user: dict):
        try:
            # Validate the owner before the (expensive) BGG fetch; the
            # junction write resolves it to the canonical users.email.
            self.game_service.validate_owner_known(request.owner)

            logger.info(f"Fetching game data from BGG URL: {request.bgg_url}")

            game_data = None
            bgg_id = self.bgg_scraper.extract_bgg_id_from_url(request.bgg_url)

            if request.use_cached_info:
                if bgg_id is None:
                    logger.warning(f"Could not extract BGG ID from URL for cache lookup: {request.bgg_url}")
                else:
                    cached_records = self.db_service.read_table(
                        table_name="games_json",
                        filter_criteria=[{"col": "bgg_id", "op": "=", "val": bgg_id}],
                        limit=1,
                    )
                    if cached_records:
                        logger.info(f"Using cached BGG data for BGG ID: {bgg_id}")
                        try:
                            game_data = json.loads(cached_records[0]["json_data"])
                        except json.JSONDecodeError:
                            logger.warning(
                                f"Cached BGG data for BGG ID {bgg_id} is invalid JSON; falling back to scraping"
                            )
                    else:
                        logger.info(f"No cached BGG data found for BGG ID: {bgg_id}")

            if game_data is None:
                game_data = self.bgg_scraper.get_game_data(request.bgg_url)

            if not game_data:
                raise HTTPException(
                    status_code=404,
                    detail="Could not extract game data from the provided BGG URL"
                )

            game_info = self.bgg_scraper.extract_game_info(game_data, request.bgg_url)

            json_record = (
                {"bgg_id": game_info['bgg_id']},
                {
                    "title": game_info['title'],
                    "json_data": json.dumps(game_info['raw_json']),
                },
            )

            json_ids, json_errors = self.db_service.upsert_records("games_json", [json_record])

            if json_errors:
                logger.warning(f"Failed to store JSON data: {json_errors[0]['error']}")
            else:
                logger.info(f"Stored JSON data with ID: {json_ids[0]}")

            game_id = self.game_service.upsert_game(
                key_fields={"bgg_link": game_info['bgg_link']},
                data_fields={
                    "title": game_info['title'],
                    "min_players": game_info['min_players'],
                    "max_players": game_info['max_players'],
                    "description": game_info['description'],
                    "short_description": game_info['short_description'],
                    "image_url": game_info['image_url'],
                    "bgg_rating": game_info['bgg_rating'],
                },
                error_message="Failed to add/update game to library"
            )

            # User links live in games_users now: owner row + contributor row.
            self.game_service.replace_games_users_role(game_id, "owner", [request.owner])
            self.game_service.add_games_users_contributor(
                game_id, current_user["email"]
            )

            logger.info(f"Successfully added/updated game '{game_info['title']}' with ID: {game_id}")

            return {
                "message": "Game added/updated successfully from BGG",
                "game_id": str(game_id),
                "bgg_id": game_info['bgg_id'],
                "title": game_info['title'],
                "owner": request.owner,
            }

        except HTTPException:
            raise
        except ValueError as e:
            logger.error(f"Invalid game data from BGG: {str(e)}")
            raise HTTPException(
                status_code=400,
                detail=f"Invalid game data: {str(e)}"
            )
        except Exception as e:
            logger.error(f"Error adding/updating game from BGG: {str(e)}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail=f"Failed to add/update game from BGG: {str(e)}"
            )

    async def _upload_games_csv(self, file: UploadFile, current_user: dict):
        try:
            return await self.csv_service.process_csv_upload(file, current_user["email"])
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to process CSV: {str(e)}")

    def _download_games_csv(self, current_user: dict, game_group_id: str):
        try:
            # Scope the export to games whose owner is a member of the
            # selected group — the same owner-membership filter _get_games
            # applies for scoped library reads.
            members = self.db_service.read_table(
                table_name="game_group_users",
                filter_criteria=[
                    {"col": "game_group_external_id", "op": "=", "val": game_group_id}
                ],
                columns=["user_email"],
            )
            member_emails = [m["user_email"] for m in members]
            games = (
                []
                if not member_emails
                else self.db_service.read_table(
                    table_name="games_with_users",
                    filter_criteria=[
                        {"col": "owner_email", "op": "IN", "val": member_emails}
                    ],
                    columns=None,
                    sort_by="external_id",
                    sort_order="ASC",
                    limit=None,
                    offset=None,
                )
            )

            # Display rule (owner rule 2026-12-29): emails never appear in
            # user-facing output outside admin screens — map the favorited_by
            # join-key emails to usernames for the export (users is a small
            # table; a full read is cheaper than threading per-game emails).
            email_to_username = {
                u["email"].lower(): u["username"]
                for u in self.db_service.read_table(
                    table_name="users", columns=["email", "username"]
                )
                if u.get("email") and u.get("username")
            }
            csv_content = self.csv_service.generate_csv_download(
                games, email_to_username=email_to_username
            )

            return StreamingResponse(
                io.StringIO(csv_content),
                media_type="text/csv",
                headers={"Content-Disposition": "attachment; filename=games_library.csv"}
            )
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to generate CSV: {str(e)}"
            )

    def _delete_game(self, game_id: str, current_user: dict):
        try:
            successful_ids, errors = self.db_service.delete_records("games", [game_id])

            if errors:
                raise HTTPException(
                    status_code=404, detail=f"Game not found with ID {game_id}"
                )

            # No FK cascade anymore (all relationships are soft links), so the
            # dependent game_votes / games_users rows are removed in code.
            self.game_service.delete_game_dependencies(game_id)

            return {"message": "Game deleted successfully", "game_id": game_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete game: {str(e)}")

    def _get_game_votes(self, game_id: str, current_user: dict, game_group_id: str):
        try:
            return self.vote_service.get_game_votes(
                game_id, current_user["email"], game_group_id=game_group_id
            )
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            logger.error(f"Error retrieving votes: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to retrieve votes: {str(e)}")

    def _vote_on_game(self, game_id: str, vote_request: VoteRequest, current_user: dict, game_group_id: str):
        try:
            return self.vote_service.vote_on_game(
                game_id, current_user["email"], vote_request.vote, game_group_id=game_group_id
            )
        except DuplicateVoteError as e:
            # Already holding a vote within the window is a conflict, not a
            # missing resource (was previously reported as 404).
            raise HTTPException(status_code=409, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            logger.error(f"Error recording vote: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to record vote: {str(e)}")


_handler = GameRouter()
router = _handler.router
