"""Shared validation of game-group external (GUID7) ids.

Single home for the checks the routers used to duplicate
(``GameRouter``/``GameNightRouter._resolve_group_external_id`` and
``AdminRouter._resolve_game_group``). The "resolve" naming is retired:
ids are external-only since the integer internal ids were dropped, so
these methods only *validate* — UUID format first (404 on junk instead
of a ``::UUID`` cast error 500), then existence (404 before writes
create dangling ``game_group_external_id`` soft links).

Membership/authorization is *not* checked here — that stays with the
payload-only ``AuthDependencies.require_group_*`` guards at the call
sites (PR #119 design).
"""

import uuid

from fastapi import HTTPException

from database_service import DatabaseService


class GroupIdValidator:
    """Validates game-group GUID7 ids for the routers."""

    def __init__(self, db_service: DatabaseService):
        self.db_service = db_service

    def validate_group_id(self, game_group_id: str) -> str:
        """Validate a supplied GUID7 group id and confirm the group exists.

        Returns the validated external id string.
        """
        return self._lookup(game_group_id, columns=["external_id"])["external_id"]

    def validate_group_id_or_default(self, game_group_id: str = None) -> str:
        """Same as ``validate_group_id``, falling back to the seeded Default
        group by name for the optional-``game_group_id`` endpoints."""
        if game_group_id:
            return self.validate_group_id(game_group_id)
        rows = self.db_service.read_table(
            table_name="game_groups",
            filter_criteria=[{"col": "name", "op": "=", "val": "Default"}],
            columns=["external_id"],
            limit=1,
        )
        if not rows:
            raise HTTPException(status_code=500, detail="Default game group is missing")
        return rows[0]["external_id"]

    def validate_group(self, game_group_id: str) -> dict:
        """Validate and return the group row (``external_id``, ``name``) —
        the shape the admin delete/image/member endpoints need."""
        return self._lookup(game_group_id, columns=["external_id", "name"])

    def _lookup(self, game_group_id: str, columns: list) -> dict:
        try:
            uuid.UUID(str(game_group_id))
        except ValueError:
            raise HTTPException(
                status_code=404, detail=f"Game group '{game_group_id}' not found"
            )
        rows = self.db_service.read_table(
            table_name="game_groups",
            filter_criteria=[
                {"col": "external_id", "op": "=", "val": game_group_id}
            ],
            columns=columns,
            limit=1,
        )
        if not rows:
            raise HTTPException(
                status_code=404, detail=f"Game group '{game_group_id}' not found"
            )
        return rows[0]
