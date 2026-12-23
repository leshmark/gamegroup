from browser import timer, window
from browser.local_storage import storage

from auth import Auth
from current_user import CurrentUser
from game_library_updater import GameLibraryUpdater
from game_night import GameNight
from games_grid import GamesGrid
from games_library import GamesLibrary
from navigation import Navigation
from user_admin import UserAdmin
from user_login import UserLogin


class App:
    """Main application class for managing navigation and authentication"""

    def __init__(self):
        """Initialize the application and bind event handlers"""
        # Create independent components.  CurrentUser first: its constructor
        # only starts the async /auth/me fetch, and UserAdmin takes it as a
        # constructor dependency (logged-out-safe until the fetch lands).
        self.current_user = CurrentUser(on_ready=self._on_user_ready)
        self.user_admin = UserAdmin(self.current_user)
        self.library_updater = GameLibraryUpdater()

    def _on_user_ready(self):
        """Called when current user info fetch completes; initialize dependent components."""
        # Create user_login
        self.user_login = UserLogin(Auth(), self.current_user)

        # Create games_grid with current_user, then games_library
        self.games_grid = GamesGrid(self.current_user)
        self.games_library = GamesLibrary(self.games_grid)

        # Create game night component
        self.game_night = GameNight(self.current_user)

        # Create navigation with all dependencies ready
        self.navigation = Navigation(
            self.current_user,
            self.user_admin,
            self.games_grid,
            self.user_login,
            self.game_night,
            self.games_library,
        )

        self.navigation.update_navigation()


class AuthTokenWatcher:
    """Polls for auth_token changes every 5 seconds and reloads on change.

    A class (not module-level functions/globals) per the project policy that
    every function is a method on a class (owner rule 2026-12-07)."""

    def __init__(self):
        self._previous_auth_token = storage.get("auth_token", None)
        self._poll_interval = timer.set_interval(self._check_auth_token, 5000)

    def _check_auth_token(self):
        """Check for changes in authentication token and reload page if changed."""
        current_token = storage.get("auth_token", None)
        if current_token != self._previous_auth_token:
            timer.clear_interval(self._poll_interval)
            window.location.reload()
        self._previous_auth_token = current_token


auth_token_watcher = AuthTokenWatcher()

# Initialize the application
app = App()
