import json

from utils import Utils


class GameCard:
    """Handles the creation of individual game card HTML"""

    def __init__(self, game_data, current_user):
        """
        Initialize the GameCard with game data

        Args:
            game_data: Dictionary containing game information
            current_user: The current logged-in user

        """
        self.game = game_data
        self.current_user = current_user
        self.utils = Utils()
        # Flat authorization list for the logged-in user ([] when logged out)
        self.authorizations = self.utils.authorizations_of(self.current_user)

    def render(self):
        """Generate and return the HTML for this game card"""
        # Handle image
        image_content = ""
        if self.game.get("image_url"):
            image_content = f"<img src='{self.game['image_url']}' alt='Game Image' class='game-card-image-content' style='height: 70%; object-fit: cover;'>"
        else:
            image_content = '<div style="font-size: 3rem;">🎲</div>'

        # Handle description
        description = self.game.get("description", "")
        desc_html = ""
        if description:
            desc_html = f'<p class="game-card-description">{description}</p>'

        # Handle short description
        short_description = self.game.get("short_description", "")
        short_desc_html = ""
        if short_description:
            short_desc_html = (
                f'<p class="game-card-short-description">{short_description}</p>'
            )

        # Handle tags
        tags_html = ""
        if self.game.get("tags"):
            tags_html = '<div class="game-card-tags">'
            for tag in self.game["tags"]:
                tags_html += f'<span class="game-tag">{tag}</span>'
            tags_html += "</div>"

        # Handle BGG rating
        rating_html = ""
        if self.game.get("bgg_rating"):
            rating_html = (
                f'<div class="game-card-rating">⭐ {self.game["bgg_rating"]:.1f}</div>'
            )

        # Handle BGG link
        bgg_link_html = ""
        if self.game.get("bgg_link"):
            bgg_link_html = (
                '<div class="game-card-link">'
                f'<a href="{self.game["bgg_link"]}" target="_blank" rel="noopener noreferrer">'
                "View on BoardGameGeek</a>"
                "</div>"
            )

        # Handle rulespal rulebook link (stored column first, else derived from title)
        rules_link_html = ""
        rulespal_link = self.game.get("rules_link") or self.utils.rulespal_url(
            self.game.get("title", "")
        )
        if rulespal_link:
            rules_link_html = (
                '<div class="game-card-rules-link">'
                f'<a href="{rulespal_link}" target="_blank" rel="noopener noreferrer">'
                "View Rules</a>"
                "</div>"
            )

        # Player count
        players = f"{self.game['min_players']}"
        if self.game["min_players"] != self.game["max_players"]:
            players += f"-{self.game['max_players']}"

        # Delete button for group admins — DELETE /game/{id} requires
        # is_groups_admin exactly (is_admin manages users, not the catalog).
        can_delete_game = self.utils.has_authorization(
            self.current_user, "is_groups_admin"
        )
        delete_button_html = ""
        if can_delete_game:
            delete_icon = "🗑️"
            delete_button_html = f'''
            <button class="game-card-delete-btn" data-game-id="{self.game["external_id"]}" title="Delete game">
                Delete {delete_icon}
            </button>
            '''

        # Next play vote button for contributors
        next_play_vote_html = ""
        if "is_contributor" in self.authorizations:
            next_play_vote_count = self.game.get("next_play_vote_count", 0)
            next_play_vote_html = f'''
            <button class="game-card-next-play-vote-btn" data-game-id="{self.game["external_id"]}" title="Vote for next play">
                Vote +/- {next_play_vote_count}
            </button>
            '''

        # Favorite button for logged in contributors
        favorite_html = ""
        if "is_contributor" in self.authorizations:
            favorited_by = (
                []
                if not self.game.get("favorited_by", [])
                else self.game.get("favorited_by", [])
            )
            # The favorite round-trip speaks usernames (owner rule 2026-12-29):
            # the view's favorited_by array is username-keyed and the toggle
            # POSTs usernames back, so compare against the username — not the
            # email, and not repr() of anything (a repr-vs-list comparison was
            # the old bug that left fresh cards showing the empty heart).
            current_user_username = self.current_user.current_user_info.get(
                "username", ""
            )
            is_favorited = current_user_username in list(favorited_by)
            favorite_icon = "❤️" if is_favorited else "🤍"
            # Store favorited_by list in data attribute for efficient client-side toggling
            favorited_by_json = json.dumps(favorited_by)
            favorite_html = f'''
            <button class="game-card-favorite-btn" data-game-id="{self.game["external_id"]}" data-favorited-by='{favorited_by_json}' title="Favorite game">
                Favorite {favorite_icon} 
            </button>
            '''

        # NOTE: the ``owner`` field is a display name — the backend's
        # games_with_users view resolves the games_users owner row to
        # users.username (emails are never rendered outside admin screens).
        # Build the complete card HTML with flip structure
        card_html = f"""
        <div class="game-card-container">
            <div class="game-card">
                <div class="game-card-front">
                    <div class="game-card-image">
                        {image_content}
                    <div class="game-card-front-footer">
                        <span class="flip-hint">Click to flip to details</span>
                    </div>
                    </div>
                    <div class="game-card-content">
                        <h3 class="game-card-title">{self.game["title"]}</h3>
                        <p class="game-card-owner">Owner: {self.game["owner"]}</p>
                        <div class="game-card-details">
                            <div class="game-card-detail">
                                <span class="game-card-detail-icon">👥</span>
                                <span>{players} players</span>
                            </div>
                        </div>
                        {short_desc_html}
                        {rating_html}
                        {bgg_link_html}
                        {rules_link_html}
                        {tags_html}
                    </div>
                        <div class="game-card-actions">
                             {next_play_vote_html if "is_contributor" in self.authorizations else ""} 
                             {favorite_html if "is_contributor" in self.authorizations else ""} 
                             {delete_button_html if can_delete_game else ""}
                        </div>
                </div>
                <div class="game-card-back">
                    <div class="game-card-back-content">
                        <h3 class="game-card-title">{self.game["title"]}</h3>
                        <div class="game-card-back-description">
                            {desc_html if description else '<p class="game-card-description">No detailed description available.</p>'}
                        </div>
                        <div class="game-card-back-footer">
                            <span class="flip-hint">Click to flip back</span>
                        </div>
                    </div>
                </div>
            </div>
        </div>
        """

        return card_html
