"""Unit tests for ``frontend/game_card.py`` — the pure HTML renderer."""

import pytest

from harness import FakeUser, Harness


class TestGameCard:
    @staticmethod
    def base_game(**overrides):
        game = {
            "external_id": "g-1",
            "title": "The Quest for El Dorado",
            "owner": "Ada",
            "min_players": 2,
            "max_players": 4,
        }
        game.update(overrides)
        return game

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_card import GameCard

        self.GameCard = GameCard

    def render(self, game=None, user=None):
        card = self.GameCard(game if game is not None else self.base_game(), user if user is not None else FakeUser(logged_in=False))
        return card.render()

    # -- required data ---------------------------------------------------------

    @pytest.mark.parametrize(
        "missing", ["title", "owner", "min_players", "max_players"]
    )
    def test_required_keys_raise_keyerror(self, missing):
        game = {k: v for k, v in self.base_game().items() if k != missing}
        with pytest.raises(KeyError):
            self.render(game)

    # -- image / player count / rating --------------------------------------------

    def test_image_url_renders_img_else_dice(self):
        assert "<img src='https://img.example/x.png'" in self.render(
            self.base_game(image_url="https://img.example/x.png")
        )
        assert "🎲" in self.render()

    def test_player_count_range_vs_single(self):
        assert "2-4 players" in self.render()
        assert "3 players" in self.render(self.base_game(min_players=3, max_players=3))

    def test_rating_one_decimal(self):
        assert "⭐ 7.5" in self.render(self.base_game(bgg_rating=7.53))
        assert "game-card-rating" not in self.render()

    # -- links --------------------------------------------------------------------

    def test_bgg_link_anchor(self):
        html = self.render(self.base_game(bgg_link="https://boardgamegeek.com/boardgame/1"))
        assert 'href="https://boardgamegeek.com/boardgame/1"' in html
        assert "View on BoardGameGeek" in html

    def test_rules_link_stored_wins_then_derived_then_absent(self):
        html = self.render(self.base_game(rules_link="https://rules.example/custom"))
        assert "https://rules.example/custom" in html
        assert "rulespal.com" not in html

        html = self.render()  # derived from the title
        assert "https://www.rulespal.com/the-quest-for-el-dorado/rulebook" in html

        html = self.render(self.base_game(title="!!!"))
        assert "game-card-rules-link" not in html

    # -- authorization-gated buttons -------------------------------------------------

    def test_logged_out_card_has_no_action_buttons(self):
        html = self.render()
        assert "game-card-delete-btn" not in html
        assert "game-card-next-play-vote-btn" not in html
        assert "game-card-favorite-btn" not in html

    def test_delete_button_requires_is_groups_admin(self):
        # Pin: DELETE /game/{id} is a groups-admin endpoint on the backend, so
        # the card delete button is gated on is_groups_admin — is_admin alone
        # (user management) renders no delete.
        assert "game-card-delete-btn" not in self.render(
            user=FakeUser(authorizations=["is_admin"])
        )
        html = self.render(user=FakeUser(authorizations=["is_groups_admin"]))
        assert 'class="game-card-delete-btn" data-game-id="g-1"' in html

    def test_vote_button_for_contributor_with_count(self):
        html = self.render(user=FakeUser(authorizations=["is_contributor"]))
        assert "Vote +/- 0" in html  # default when key absent
        html = self.render(
            self.base_game(next_play_vote_count=5),
            user=FakeUser(authorizations=["is_contributor"]),
        )
        assert 'class="game-card-next-play-vote-btn" data-game-id="g-1"' in html
        assert "Vote +/- 5" in html

    def test_favorite_button_carries_favorited_by_json(self):
        # favorited_by is username-keyed now (the games_with_users view
        # resolves the junction to usernames — owner rule 2026-12-29).
        html = self.render(
            self.base_game(favorited_by=["Ada"]),
            user=FakeUser(authorizations=["is_contributor"]),
        )
        assert "\"Ada\"" in html  # data-favorited-by payload

    def test_favorite_state_matches_current_username(self):
        # The renderer compares the current user's USERNAME (not repr(email))
        # against the username-keyed favorited_by list — the old repr-vs-list
        # comparison always missed and fresh cards showed 🤍 for everyone.
        html = self.render(
            self.base_game(favorited_by=["Test User"]),
            user=FakeUser(authorizations=["is_contributor"]),  # username is "Test User"
        )
        assert "Favorite ❤️" in html
        html = self.render(
            self.base_game(favorited_by=["Ada"]),
            user=FakeUser(authorizations=["is_contributor"]),
        )
        assert "Favorite 🤍" in html

    # -- descriptions -----------------------------------------------------------------

    def test_back_description_placeholder_when_missing(self):
        assert "No detailed description available." in self.render()
        assert "A great game" in self.render(self.base_game(description="A great game"))
