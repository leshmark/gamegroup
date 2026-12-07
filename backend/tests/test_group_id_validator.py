"""Unit tests for GroupIdValidator (404 on junk/unknown, Default fallback)."""

import pytest
from fastapi import HTTPException

from group_id_validator import GroupIdValidator
from harness import Dataset, FakeDatabaseService, Ids


class TestGroupIdValidator:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.validator = GroupIdValidator(self.fake)

    def test_valid_id_passes_through(self):
        assert self.validator.validate_group_id(Ids.DEFAULT_GROUP) == Ids.DEFAULT_GROUP

    def test_non_uuid_404(self):
        with pytest.raises(HTTPException) as exc:
            self.validator.validate_group_id("not-a-uuid")
        assert exc.value.status_code == 404
        assert "not found" in exc.value.detail

    def test_unknown_but_valid_uuid_404(self):
        with pytest.raises(HTTPException) as exc:
            self.validator.validate_group_id(
                "00000000-0000-4000-8000-000000000999"
            )
        assert exc.value.status_code == 404

    def test_none_falls_back_to_default_group(self):
        assert self.validator.validate_group_id_or_default(None) == Ids.DEFAULT_GROUP

    def test_explicit_id_used_by_or_default(self):
        assert (
            self.validator.validate_group_id_or_default(Ids.OTHER_GROUP)
            == Ids.OTHER_GROUP
        )

    def test_missing_default_group_500(self):
        self.fake.tables["game_groups"] = [
            g for g in self.fake.rows("game_groups") if g["name"] != "Default"
        ]
        with pytest.raises(HTTPException) as exc:
            self.validator.validate_group_id_or_default(None)
        assert exc.value.status_code == 500
        assert "Default game group is missing" in exc.value.detail

    def test_validate_group_returns_row(self):
        group = self.validator.validate_group(Ids.DEFAULT_GROUP)
        assert group["name"] == "Default"
        assert group["external_id"] == Ids.DEFAULT_GROUP
