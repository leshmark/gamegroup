import json

from browser import ajax
from browser.local_storage import storage

from config import BASE_URL


class CurrentUser:
    """Handles fetching current user information"""

    def __init__(self, on_ready=None):
        """
        Initialize the CurrentUser class

        Args:
            on_ready: Callback function to call when the user info fetch completes (success or failure)
        """
        self.on_ready = on_ready
        self.current_user_info = {}
        self.logged_in = False
        self.get_current_user_info()

    def get_current_user_info(self):
        """Fetch current user info from backend"""

        def on_complete(req):
            if req.status == 200:
                # Clear the link verification semaphore to signal that origininating window received the auth verification response.
                storage['link_verification_semaphore'] = 'false'
                response = json.loads(req.text)
                self.current_user_info = response
                self.logged_in = True
                if self.on_ready:
                    self.on_ready()
                return response
            else:
                storage.pop("auth_token", None)
                self.current_user_info = {}
                self.logged_in = False
                if self.on_ready:
                    self.on_ready()
                return None

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/auth/me", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token', '')}"
        )
        req.send()
