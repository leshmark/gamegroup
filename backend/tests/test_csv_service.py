"""Unit tests for CSVService: upload validation, per-row error tolerance,
and CSV download generation."""

import asyncio
import io

import pytest
from fastapi import HTTPException
from fastapi.datastructures import UploadFile

from harness import Dataset, Emails, FakeDatabaseService
from routers.game.csv_service import CSVService
from routers.game.game_service import GameDataService


class TestCsvUpload:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.game_service = GameDataService(self.fake)
        self.service = CSVService(self.fake, self.game_service)

    @staticmethod
    def _upload(filename, body):
        return UploadFile(
            io.BytesIO(body.encode("utf-8")),
            filename=filename,
            headers=None,
        )

    def _process(self, filename, body):
        return asyncio.run(
            self.service.process_csv_upload(
                self._upload(filename, body), Emails.CONTRIBUTOR
            )
        )

    def test_non_csv_rejected(self):
        with pytest.raises(HTTPException) as exc:
            self._process("games.txt", "title,owner,min_players,max_players\n")
        assert exc.value.status_code == 400
        assert "CSV" in exc.value.detail

    def test_missing_columns_rejected(self):
        with pytest.raises(HTTPException) as exc:
            self._process("games.csv", "a,b\n1,2\n")
        assert exc.value.status_code == 400
        assert "columns" in exc.value.detail

    def test_mixed_rows_partial_import(self):
        body = (
            "title,owner,min_players,max_players\n"
            "Good Game,owner@example.com,2,4\n"
            "Bad Numbers,owner@example.com,x,4\n"
            "Reversed Range,owner@example.com,6,2\n"
        )
        result = self._process("games.csv", body)
        assert result["games_added"] == 1
        errors = result["errors"]
        assert len(errors) == 2
        assert "Row 3" in errors[0] and "Invalid data format" in errors[0]
        assert "Row 4" in errors[1] and "min_players" in errors[1]
        assert any(r["title"] == "Good Game" for r in self.fake.rows("games"))
        junction = [r for r in self.fake.rows("games_users")]
        assert any(
            r.get("role") == "owner" and r.get("user_email") == "owner@example.com"
            for r in junction
        )
        assert any(
            r.get("role") == "contributor"
            and r.get("user_email") == Emails.CONTRIBUTOR
            for r in junction
        )

    def test_clean_import_has_no_errors(self):
        body = "title,owner,min_players,max_players,tags\nSolo,owner@example.com,1,1,a,b\n"
        result = self._process("games.csv", body)
        assert result["games_added"] == 1
        assert result["errors"] is None

    def test_owner_username_resolved_to_email(self):
        # The CSV owner column may name a user by username; the junction row
        # must store the canonical users.email, not the free text.
        body = "title,owner,min_players,max_players\nSolo,Owner User,1,1\n"
        result = self._process("games.csv", body)
        assert result["games_added"] == 1
        assert any(
            r.get("role") == "owner" and r.get("user_email") == Emails.OWNER
            for r in self.fake.rows("games_users")
        )

    def test_unknown_owner_row_rejected(self):
        # Unknown owners fail the row before the games upsert — no game
        # without an owner row is left behind.
        body = "title,owner,min_players,max_players\nGhost Game,ghost@example.com,2,4\n"
        result = self._process("games.csv", body)
        assert result["games_added"] == 0
        assert len(result["errors"]) == 1
        assert "Row 2" in result["errors"][0]
        assert "Unknown owner" in result["errors"][0]
        assert not any(g["title"] == "Ghost Game" for g in self.fake.rows("games"))


class TestCsvDownload:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = CSVService(self.fake, GameDataService(self.fake))

    def test_empty_list(self):
        assert self.service.generate_csv_download([]) == ""

    def test_headers_and_joined_lists(self):
        games = [
            {
                "title": "Cat Cafe",
                "owner": "Owner User",
                "min_players": 2,
                "max_players": 4,
                "description": "d",
                "short_description": "s",
                "tags": ["party", "tile"],
                "image_url": "u",
                "bgg_link": "l",
                "bgg_rating": 5.4,
                "favorited_by": ["a@x.com", "b@x.com"],
            }
        ]
        csv_text = self.service.generate_csv_download(games)
        lines = csv_text.strip().splitlines()
        header = lines[0].split(",")
        # Export leads with the external GUID7 id, not the internal PK.
        assert header[:5] == [
            "external_id",
            "title",
            "owner",
            "min_players",
            "max_players",
        ]
        assert '"party,tile"' in lines[1] or "party,tile" in lines[1]
        assert "5.4" in lines[1]

    def test_favorited_by_emails_mapped_to_usernames(self):
        # Display rule (owner rule 2026-12-29): emails never appear in
        # user-facing output outside admin screens — the export maps the
        # favorited_by join-key emails to usernames (case-insensitively),
        # falling back to the raw value for unmapped (deleted) accounts.
        games = [
            {
                "title": "Cat Cafe",
                "owner": "Owner User",
                "favorited_by": ["Ada@X.com", "ghost@x.com"],
            }
        ]
        csv_text = self.service.generate_csv_download(
            games,
            email_to_username={"ada@x.com": "Ada", "ghost@x.com": "Ghost Person"},
        )
        assert "@" not in csv_text
        assert "Ada" in csv_text and "Ghost Person" in csv_text
