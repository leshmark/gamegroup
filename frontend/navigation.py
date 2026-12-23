import json

from browser import ajax, document, window
from browser.local_storage import storage

from config import BASE_URL
from utils import Utils


class Navigation:
    """Handles navigation and section display"""

    def __init__(
        self,
        current_user,
        user_admin,
        games_grid,
        user_login,
        game_night=None,
        games_library=None,
    ):
        """
        Initialize the Navigation class

        Args:
            current_user: CurrentUser instance for accessing user info
            user_admin: UserAdmin instance for loading users
            games_grid: GamesGrid instance for loading games
            user_login: UserLogin instance for user operations
            game_night: GameNight instance for game night section
            games_library: GamesLibrary instance (add-game forms; their owner
                dropdowns re-fetch members when the group switcher changes)
        """
        self.current_user = current_user
        self.user_admin = user_admin
        self.games_grid = games_grid
        self.user_login = user_login
        self.game_night = game_night
        self.games_library = games_library
        self.utils = Utils()
        window.bind("hashchange", lambda e: self.update_navigation())
        # Nav group switcher state
        self.user_groups = []
        self._groups_loaded = False
        self._group_switcher_bound = False
        # Fired by the admin UI after a group logo upload so the nav logo
        # refreshes without a full page reload.
        window.bind("group-image-updated", lambda e: self._reload_user_groups())

    def _reload_user_groups(self):
        """Force a re-fetch of the user's groups (picks up logo changes)."""
        self._groups_loaded = False
        self._load_user_groups()

    def _update_nav_logo(self, group_id):
        """Point the nav logo at the selected group's uploaded image,
        falling back to the site logo when the group has none."""
        img = document.get(selector="#nav-logo")
        if not img:
            return
        group = next(
            (g for g in self.user_groups if g.get("external_id") == group_id),
            None,
        )
        if group and group.get("has_image"):
            img[0].src = f"{BASE_URL}/api/v1/auth/game-group/{group_id}/image"
        else:
            img[0].src = "logo.png"

    def has_authorization(self, permission):
        """Check if current user has a specific authorization"""
        return self.utils.has_authorization(self.current_user, permission)

    def set_element_visibility(self, element_id, visible):
        """Set visibility of a DOM element"""
        element = document.get(selector=f"#{element_id}")
        if element:
            element[0].style.display = "block" if visible else "none"

    def redirect_to_about(self):
        """Redirect to the About section"""
        window.location.hash = "#about"
        self.update_navigation()

    # ------------------------------------------------------------------ #
    # Nav group switcher                                                  #
    # ------------------------------------------------------------------ #

    def _set_switcher_visible(self, visible):
        """Show/hide the group switcher (inline in the user-name nav item)"""
        element = document.get(selector="#nav-group-select")
        if element:
            element[0].style.display = "inline-block" if visible else "none"

    def _load_user_groups(self):
        """Fetch the current user's game groups once, then render the switcher"""
        if self._groups_loaded:
            self._render_group_selector()
            return

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                self.user_groups = data.get("game_groups", [])
                self._groups_loaded = True
                self._render_group_selector()
            # On failure leave _groups_loaded False so the next navigation retries

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/auth/game-group", True)
        req.set_header("Authorization", f"Bearer {storage.get('auth_token', '')}")
        req.send()

    def _render_group_selector(self):
        """Populate the nav <select>; default to the last selected group the
        user still belongs to, otherwise their first group."""
        select_el = document.get(selector="#nav-group-select")
        if not select_el:
            return
        select = select_el[0]

        if not self.user_groups:
            self._set_switcher_visible(False)
            return
        self._set_switcher_visible(True)

        select.innerHTML = "".join(
            f'<option value="{g["external_id"]}">{g["name"]}</option>'
            for g in self.user_groups
        )
        group_ids = [g["external_id"] for g in self.user_groups]
        stored = storage.get("game_group_id", "")
        selected = stored if stored in group_ids else group_ids[0]
        select.value = selected
        storage["game_group_id"] = selected
        self._update_nav_logo(selected)

        if not self._group_switcher_bound:
            select.bind("change", self._handle_group_change)
            self._group_switcher_bound = True

    def _handle_group_change(self, event):
        """Persist the selected group and reload the visible section's data"""
        group_id = event.target.value
        if not group_id:
            return
        storage["game_group_id"] = group_id
        self._update_nav_logo(group_id)

        hash_value = window.location.hash[1:]
        if hash_value == "game-night" and self.game_night:
            self.game_night.load()
        elif hash_value == "games":
            self.games_grid.load_games()
            # Re-fill the owner dropdowns of any add-game form left open —
            # they list the newly selected group's members, not the old one.
            if self.games_library:
                self.games_library.refresh_open_owner_dropdowns()

    def _update_nav_visibility(self):
        """Show/hide the login/logout links, permission-gated nav items, and the group switcher."""
        # Get navigation elements
        logout_container = document.select(".logout-container")
        login_container = document.select(".login-container")
        login_link = document.get(selector="a[href='#login']")

        # Reset navigation visibility
        self.set_element_visibility("admin_nav", False)
        self.set_element_visibility("games_nav", False)
        self.set_element_visibility("game_night_nav", False)
        self._set_switcher_visible(False)

        if self.current_user.logged_in:
            username = self.current_user.current_user_info.get(
                "username", "unknown user"
            )

            if username == "unknown user":
                # Not fully authenticated
                login_link[0].text = "Login"
                logout_container[0].style.display = "none"
                login_container[0].style.display = "block"
            else:
                # Fully authenticated - show username and nav items based on permissions
                login_link[0].text = username
                logout_container[0].style.display = "block"
                login_container[0].style.display = "none"

                # Show navigation items based on authorizations
                # Admin panel needs either role: is_admin manages users,
                # is_groups_admin manages game groups (see backend matrix).
                self.set_element_visibility(
                    "admin_nav",
                    self.has_authorization("is_admin")
                    or self.has_authorization("is_groups_admin"),
                )
                is_viewer_or_contrib = self.has_authorization(
                    "is_contributor"
                ) or self.has_authorization("is_viewer")
                self.set_element_visibility("games_nav", is_viewer_or_contrib)
                self.set_element_visibility("game_night_nav", is_viewer_or_contrib)

                # Populate the group switcher next to the user name
                if is_viewer_or_contrib:
                    self._load_user_groups()
        else:
            # Not logged in
            login_link[0].text = "Login"
            logout_container[0].style.display = "none"
            login_container[0].style.display = "block"

    def _show_section(self, hash_value):
        """Show the section for the current hash and load its data.

        Redirects to About when the hash names a section the user may not see.
        """
        # Show the target section and load its data
        if hash_value:
            target = document.get(selector=f"#{hash_value}")

            if hash_value == "about":
                target[0].style.display = "block"

            # Load admin data when admin section is shown (either admin role)
            if hash_value == "admin":
                if self.has_authorization("is_admin") or self.has_authorization(
                    "is_groups_admin"
                ):
                    target[0].style.display = "block"
                    self.user_admin.load_game_groups()
                else:
                    self.redirect_to_about()

            # Handle games section
            if hash_value == "games":
                if self.has_authorization("is_contributor") or self.has_authorization(
                    "is_viewer"
                ):
                    target[0].style.display = "block"
                    # Show contributor forms
                    is_contributor = self.has_authorization("is_contributor")
                    self.set_element_visibility("add-game-container", is_contributor)
                    self.set_element_visibility(
                        "add-game-by-bgg-container", is_contributor
                    )
                    self.set_element_visibility("csv-upload-container", is_contributor)
                else:
                    self.redirect_to_about()

                # Load games for viewers and contributors
                if self.has_authorization("is_viewer"):
                    self.set_element_visibility("games-grid-container", True)
                    self.games_grid.load_games()

            # Show user info on login page if logged in
            if hash_value == "login":
                target[0].style.display = "block"
                self.user_login.display_user_info(self.current_user.current_user_info)

            # Load game night section
            if hash_value == "game-night":
                if self.has_authorization("is_viewer") and self.game_night:
                    target[0].style.display = "block"
                    self.game_night.load()
                else:
                    self.redirect_to_about()
        else:
            if "gamegroupguest" in self.current_user.current_user_info.get("username", ""):
                # redirect to login page for guest users
                window.location.hash = "#login"
            elif self.current_user.logged_in and self.has_authorization("is_viewer"):
                # redirect logged-in users to game night page
                window.location.hash = "#game-night"
            else:
                target = document.get(selector="#about")
                target[0].style.display = "block"

    def update_navigation(self):
        """Update navigation links and display section based on authentication status and URL hash"""
        self._update_nav_visibility()

        hash_value = window.location.hash[1:]  # Remove the # symbol

        # Hide all sections first
        sections = document.select(".content-section")
        for section in sections:
            section.style.display = "none"

        self._show_section(hash_value)
