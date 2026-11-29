import json

from browser import ajax, document, timer, window
from browser.local_storage import storage

from config import BASE_URL


class UserAdmin:
    """Handles admin user management functionality"""

    def __init__(self):
        """Initialize UserAdmin"""
        self.add_user_form_visible = False
        self.update_auth_form_visible = False
        # Game group selection: the users list and vote history are scoped to
        # the group whose GUID7 external id is held here.
        self.game_groups = []
        self.current_group_id = None
        self.group_form_mode = None
        self._group_ui_bound = False
        # Users currently displayed (members of the selected group), used to
        # offer non-members in the "add existing user" dropdown.
        self.current_users = []
        # CurrentUser instance, wired in by App once user info is loaded; used
        # to check the is_groups_admin permission for the group controls.
        self.current_user = None

    def has_authorization(self, permission):
        """Check if the signed-in user has a specific authorization"""
        info = self.current_user.current_user_info if self.current_user else None
        return bool(info) and permission in info.get("authorizations", [])

    def show_notification(self, message, message_type="success", duration=4000):
        """Display an inline notification message

        Args:
            message: The message to display
            message_type: Type of message ('success', 'error')
            duration: How long to show the message in milliseconds
        """
        message_div = document["admin-message"]
        if not message_div:
            return

        # Set message and styling
        message_div.text = message
        message_div.className = f"message {message_type}"

        # Auto-hide after duration
        def hide_message():
            message_div.text = ""
            message_div.className = "message"

        timer.set_timeout(hide_message, duration)

    def show_add_user_form(self):
        """Display the add user form"""
        form_container = document["add-user-form-container"]
        if not form_container:
            return

        form_html = """
        <div class="add-user-form">
            <h3>Add New User</h3>
            <form id="add-user-form">
                <div class="form-group">
                    <label for="user-email">Email:</label>
                    <input type="email" id="user-email" name="email" required />
                </div>
                <div class="form-group">
                    <label for="user-username">Username:</label>
                    <input type="text" id="user-username" name="username" required />
                </div>
                <div class="form-group">
                    <label>Authorizations:</label>
                    <div class="checkbox-group">
                        <label>
                            <input type="checkbox" id="user-is-viewer" name="is_viewer"/>
                            Viewer
                        </label>
                        <label>
                            <input type="checkbox" id="user-is-contributor" name="is_contributor" />
                            Contributor
                        </label>
                        <label>
                            <input type="checkbox" id="user-is-admin" name="is_admin" />
                            Admin
                        </label>
                        <label>
                            <input type="checkbox" id="user-is-groups-admin" name="is_groups_admin" />
                            Groups Admin
                        </label>
                    </div>
                </div>
                <div class="form-actions">
                    <button type="submit" class="submit-btn">Add User</button>
                    <button type="button" id="cancel-add-user" class="submit-btn" style="margin-left: 1rem;">Cancel</button>
                </div>
            </form>
        </div>
        """

        form_container.innerHTML = form_html
        self.add_user_form_visible = True

        # Hide the Add User button
        add_user_btn = document["add-user-btn"]
        if add_user_btn:
            add_user_btn.style.display = "none"

        # Bind form events
        add_form = document["add-user-form"]
        if add_form:
            add_form.bind("submit", lambda e: self.handle_add_user_submit(e))

        cancel_btn = document["cancel-add-user"]
        if cancel_btn:
            cancel_btn.bind("click", lambda e: self.hide_add_user_form())

    def hide_add_user_form(self):
        """Hide the add user form"""
        form_container = document["add-user-form-container"]
        if form_container:
            form_container.innerHTML = ""
            self.add_user_form_visible = False

        # Show the Add User button
        add_user_btn = document["add-user-btn"]
        if add_user_btn:
            add_user_btn.style.display = ""

    def show_update_auth_form(self):
        """Display the update authorizations form"""
        # Get selected users
        selected_users = self.get_selected_users()

        if not selected_users:
            self.show_notification(
                "Please select at least one user to update.", "error"
            )
            return

        form_container = document["add-user-form-container"]
        if not form_container:
            return

        # Create list of selected usernames
        usernames = ", ".join([u["username"] for u in selected_users])

        # Determine which checkboxes should be checked
        # If all selected users share an authorization, check that box
        is_viewer_checked = ""
        is_contributor_checked = ""
        is_admin_checked = ""
        groups_admin_checked = ""

        if selected_users:
            # Count how many users have each authorization
            # Token membership, not substring: "is_admin" is a substring of
            # "is_groups_admin", so a naive ``in`` would pre-check Admin for
            # groups admins who are not admins.
            def count_with(token):
                return sum(
                    1
                    for u in selected_users
                    if token in u.get("authorizations", "").split(",")
                )

            viewer_count = count_with("is_viewer")
            contributor_count = count_with("is_contributor")
            admin_count = count_with("is_admin")
            groups_admin_count = count_with("is_groups_admin")
            total = len(selected_users)

            # Check the box if all selected users have that authorization
            if viewer_count == total:
                is_viewer_checked = "checked"
            if contributor_count == total:
                is_contributor_checked = "checked"
            if admin_count == total:
                is_admin_checked = "checked"
            if groups_admin_count == total:
                groups_admin_checked = "checked"

        form_html = f"""
        <div class="add-user-form">
            <h3>Update Authorizations</h3>
            <p>Update authorizations for: {usernames}</p>
            <form id="update-auth-form">
                <div class="form-group">
                    <label>Authorizations:</label>
                    <div class="checkbox-group">
                        <label>
                            <input type="checkbox" id="update-is-viewer" name="is_viewer" {is_viewer_checked}/>
                            Viewer
                        </label>
                        <label>
                            <input type="checkbox" id="update-is-contributor" name="is_contributor" {is_contributor_checked}/>
                            Contributor
                        </label>
                        <label>
                            <input type="checkbox" id="update-is-admin" name="is_admin" {is_admin_checked}/>
                            Admin
                        </label>
                        <label>
                            <input type="checkbox" id="update-is-groups-admin" name="is_groups_admin" {groups_admin_checked}/>
                            Groups Admin
                        </label>
                    </div>
                </div>
                <div class="form-actions">
                    <button type="submit" class="submit-btn">Update Authorizations</button>
                    <button type="button" id="cancel-update-auth" class="submit-btn" style="margin-left: 1rem;">Cancel</button>
                </div>
            </form>
        </div>
        """

        form_container.innerHTML = form_html
        self.update_auth_form_visible = True

        # Hide the Update Authorizations button
        update_auth_btn = document["update-auth-btn"]
        if update_auth_btn:
            update_auth_btn.style.display = "none"

        # Bind form events
        update_form = document["update-auth-form"]
        if update_form:
            update_form.bind("submit", lambda e: self.handle_update_auth_submit(e))

        cancel_btn = document["cancel-update-auth"]
        if cancel_btn:
            cancel_btn.bind("click", lambda e: self.hide_update_auth_form())

    def hide_update_auth_form(self):
        """Hide the update authorizations form"""
        form_container = document["add-user-form-container"]
        if form_container:
            form_container.innerHTML = ""
            self.update_auth_form_visible = False

        # Show the Update Authorizations button
        update_auth_btn = document["update-auth-btn"]
        if update_auth_btn:
            update_auth_btn.style.display = ""

    def handle_update_auth_submit(self, event):
        """Handle update authorizations form submission"""
        event.preventDefault()

        # Get selected users
        selected_users = self.get_selected_users()

        if not selected_users:
            window.alert("No users selected.")
            return

        # Get form values
        is_viewer = document["update-is-viewer"].checked
        is_contributor = document["update-is-contributor"].checked
        is_admin = document["update-is-admin"].checked
        is_groups_admin = document["update-is-groups-admin"].checked

        # Track update results
        updated_count = 0
        failed_updates = []
        total = len(selected_users)

        def update_user(user, idx):
            """Update a single user's authorizations"""
            nonlocal updated_count, failed_updates

            # Prepare data using existing POST endpoint (upsert).  The
            # authorizations apply to the selected game group only.
            user_data = {
                "email": user["email"],
                "username": user["username"],
                "is_viewer": is_viewer,
                "is_contributor": is_contributor,
                "is_admin": is_admin,
                "is_groups_admin": is_groups_admin,
            }
            if self.current_group_id:
                user_data["game_group_id"] = self.current_group_id

            def on_complete(req):
                nonlocal updated_count, failed_updates

                if req.status == 200:
                    updated_count += 1
                else:
                    try:
                        error = json.loads(req.text)
                        error_msg = f"{user['username']}: {error.get('detail', 'Unknown error')}"
                    except Exception:  # noqa: BLE001
                        error_msg = f"{user['username']}: Status {req.status}"
                    failed_updates.append(error_msg)

                # Check if all requests are complete
                if updated_count + len(failed_updates) == total:
                    # Show results if failed updates exist
                    if updated_count > 0 and len(failed_updates) > 0:
                        self.show_notification(
                            f"Updated {updated_count} user(s). Failed: {len(failed_updates)}",
                            "error",
                            5000,
                        )
                    elif updated_count == 0 and len(failed_updates) > 0:
                        self.show_notification(
                            f"Failed to update all users. {failed_updates[0] if failed_updates else ''}",
                            "error",
                            5000,
                        )
                    else:
                        self.show_notification(
                            f"Successfully updated {updated_count} user(s)", "success"
                        )

                    # Hide form and reload the user list
                    self.hide_update_auth_form()
                    self.load_users()

            req = ajax.Ajax()
            req.bind("complete", on_complete)
            req.open("POST", f"{BASE_URL}/api/v1/admin/user", True)
            req.set_header("Content-Type", "application/json")
            req.set_header(
                "Authorization", f"Bearer {storage.get('auth_token','')}"
            )
            req.send(json.dumps(user_data))

        # Update each selected user
        for idx, user in enumerate(selected_users):
            update_user(user, idx)

    def handle_add_user_submit(self, event):
        """Handle add user form submission"""
        event.preventDefault()

        # Get form values
        email = document["user-email"].value.strip()
        username = document["user-username"].value.strip()
        is_viewer = document["user-is-viewer"].checked
        is_contributor = document["user-is-contributor"].checked
        is_admin = document["user-is-admin"].checked
        is_groups_admin = document["user-is-groups-admin"].checked

        # Validate
        if not email or not username:
            self.show_notification("Email and username are required.", "error")
            return

        # Prepare data
        user_data = {
            "email": email,
            "username": username,
            "is_viewer": is_viewer,
            "is_contributor": is_contributor,
            "is_admin": is_admin,
            "is_groups_admin": is_groups_admin,
        }
        # With a group selected, the account is created directly in that group
        # with the chosen authorizations; without one it lands in Default.
        if self.current_group_id:
            user_data["game_group_id"] = self.current_group_id

        # Send request
        def on_complete(req):
            if req.status == 200:
                self.show_notification(
                    f"User '{username}' added successfully!", "success"
                )
                self.hide_add_user_form()
                self.load_game_groups()
            else:
                try:
                    error = json.loads(req.text)
                    self.show_notification(
                        f"Failed to add user: {error.get('detail', 'Unknown error')}",
                        "error",
                    )
                except Exception:  # noqa: BLE001
                    self.show_notification(
                        f"Failed to add user. Status: {req.status}", "error"
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("POST", f"{BASE_URL}/api/v1/admin/user", True)
        req.set_header("Content-Type", "application/json")
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send(json.dumps(user_data))

    def load_users(self):
        """Fetch and display all users from backend"""

        def on_complete(req):
            users_container = document["users-list-container"]
            if req.status == 200:
                response = json.loads(req.text)
                users = response.get("users", [])
                self.current_users = users

                # Create table
                table_html = """
                <table class="users-table">
                    <thead>
                        <tr>
                            <th><input type="checkbox" id="select-all-users" /></th>
                            <th>Username</th>
                            <th>Email</th>
                            <th>Authorizations</th>
                            <th>Created</th>
                        </tr>
                    </thead>
                    <tbody>
                """

                # Keep the table (and the action buttons below it) even when
                # empty, so a brand-new group can still be populated.
                if not users:
                    empty_message = (
                        "No users in this game group."
                        if self.current_group_id
                        else "No users found."
                    )
                    table_html += (
                        f'<tr><td colspan="5">{empty_message}</td></tr>'
                    )

                for user in users:
                    # Parse authorizations
                    auth_html = ""
                    if user.get("authorizations"):
                        auths = user["authorizations"].split(",")
                        for auth in auths:
                            auth_class = ""
                            if "admin" in auth.lower():
                                auth_class = "admin"
                            elif "contributor" in auth.lower():
                                auth_class = "contributor"
                            elif "viewer" in auth.lower():
                                auth_class = "viewer"
                            auth_html += f'<span class="user-auth-badge {auth_class}">{auth.strip()}</span>'
                    else:
                        auth_html = '<span style="color: #95a5a6;">None</span>'

                    # Format date
                    created_at = user.get("created_at", "Unknown")
                    if created_at and created_at != "Unknown":
                        # Parse ISO date and format it
                        try:
                            date_parts = created_at.split("T")[0]
                            created_at = date_parts
                        except Exception:  # noqa: BLE001, S110
                            pass

                    # Store authorizations in data attributes
                    authorizations = user.get("authorizations", "")

                    table_html += f"""
                        <tr>
                            <td><input type="checkbox" class="user-select-checkbox" data-email="{user.get("email", "")}" data-username="{user.get("username", "")}" data-authorizations="{authorizations}" /></td>
                            <td>{user.get("username", "")}</td>
                            <td>{user.get("email", "")}</td>
                            <td>{auth_html}</td>
                            <td>{created_at}</td>
                        </tr>
                    """

                membership_buttons = ""
                if self.current_group_id and self.has_authorization(
                    "is_groups_admin"
                ):
                    membership_buttons = """
                    <button id="add-existing-user-btn" class="submit-btn">Add Existing User to Group</button>
                    <button id="remove-from-group-btn" class="submit-btn">Remove Selected from Group</button>
"""
                table_html += """
                    </tbody>
                </table>
                <div class="user-actions">""" + membership_buttons + """
                    <button id="add-user-btn" class="submit-btn">Add User</button>
                    <button id="delete-selected-users-btn" class="submit-btn">Delete Selected</button>
                    <button id="update-auth-btn" class="submit-btn">Update Authorizations</button>
                    <button id="get-magic-link-btn" class="submit-btn">Get Login Link</button>
                </div>
                """

                users_container.innerHTML = table_html

                # Add event listeners for checkboxes
                def toggle_all(event):
                    """Toggle all user checkboxes"""
                    checkboxes = document.select(".user-select-checkbox")
                    for checkbox in checkboxes:
                        checkbox.checked = event.target.checked

                def update_select_all():
                    """Update select-all checkbox state based on individual selections"""
                    checkboxes = document.select(".user-select-checkbox")
                    select_all = document["select-all-users"]
                    if checkboxes:
                        total = len(checkboxes)
                        checked = sum(1 for cb in checkboxes if cb.checked)
                        select_all.checked = checked == total
                        select_all.indeterminate = 0 < checked < total

                # Bind select-all checkbox
                select_all_checkbox = document["select-all-users"]
                if select_all_checkbox:
                    select_all_checkbox.bind("change", toggle_all)

                # Bind individual checkboxes
                user_checkboxes = document.select(".user-select-checkbox")
                for checkbox in user_checkboxes:
                    checkbox.bind("change", lambda e: update_select_all())

                # Bind action buttons
                add_btn = document["add-user-btn"]
                if add_btn:
                    add_btn.bind("click", lambda e: self.show_add_user_form())

                delete_btn = document["delete-selected-users-btn"]
                if delete_btn:
                    delete_btn.bind("click", lambda e: self.delete_selected_users())

                update_auth_btn = document["update-auth-btn"]
                if update_auth_btn:
                    update_auth_btn.bind(
                        "click", lambda e: self.show_update_auth_form()
                    )

                get_magic_link_btn = document["get-magic-link-btn"]
                if get_magic_link_btn:
                    get_magic_link_btn.bind(
                        "click", lambda e: self.request_magic_link()
                    )

                add_existing_btn = document["add-existing-user-btn"]
                if add_existing_btn:
                    add_existing_btn.bind(
                        "click", lambda e: self.show_add_existing_user_form()
                    )

                remove_from_group_btn = document["remove-from-group-btn"]
                if remove_from_group_btn:
                    remove_from_group_btn.bind(
                        "click", lambda e: self.remove_selected_from_group()
                    )
            elif req.status == 403:
                users_container.innerHTML = "<p style='color: #e74c3c;'>Access denied. Admin privileges required.</p>"
            else:
                users_container.innerHTML = f"<p style='color: #e74c3c;'>Failed to load users. Status: {req.status}</p>"

        users_container = document["users-list-container"]
        users_container.innerHTML = "<p>Loading users...</p>"

        if self.current_group_id:
            users_url = f"{BASE_URL}/api/v1/admin/game-group/{self.current_group_id}/user"
        else:
            users_url = f"{BASE_URL}/api/v1/admin/user"

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", users_url, True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()
        self.load_vote_history()

    def load_vote_history(self):
        """Fetch and display 12 weeks of next-play vote counts for every game."""
        vote_history_container = document["vote-history-container"]
        vote_history_container.innerHTML = "<p>Loading vote history...</p>"

        def on_complete(req):
            if req.status == 200:
                response = json.loads(req.text)
                games = response.get("games", [])
                weeks = response.get("weeks", [])

                games = [
                    game
                    for game in games
                    if sum(
                        week_vote.get("vote_count", 0)
                        for week_vote in game.get("weekly_votes", [])
                    )
                    > 0
                ]

                if not games:
                    vote_history_container.innerHTML = "<p>No votes recorded in the last 12 weeks.</p>"
                    return

                vote_totals = [
                    sum(week_vote.get("vote_count", 0) for week_vote in game.get("weekly_votes", []))
                    for game in games
                ]
                maximum_vote_total = max(vote_totals) if vote_totals else 0

                table_html = """
                <table class="vote-history-table">
                    <thead>
                        <tr>
                            <th>Game</th>
                            <th class="vote-history-total-header">12-Week Total</th>
                """
                for week in weeks:
                    table_html += f"<th>{week}</th>"

                table_html += """
                        </tr>
                    </thead>
                    <tbody>
                """
                for index, game in enumerate(games):
                    vote_total = vote_totals[index]
                    bar_width = (
                        (vote_total / maximum_vote_total) * 100
                        if maximum_vote_total
                        else 0
                    )
                    table_html += f"<tr><td>{game.get('title', '')}</td>"
                    table_html += f"""
                        <td class="vote-history-total-column">
                            <div class="vote-total-bar" title="{vote_total} votes in the last 12 weeks">
                                <div class="vote-total-bar-fill" style="width: {bar_width}%;"></div>
                            </div>
                            <span class="vote-total-value">{vote_total}</span>
                        </td>
                    """
                    for week_vote in game.get("weekly_votes", []):
                        table_html += f"<td>{week_vote.get('vote_count', 0)}</td>"
                    table_html += "</tr>"

                table_html += """
                    </tbody>
                </table>
                """
                vote_history_container.innerHTML = table_html
            elif req.status == 403:
                vote_history_container.innerHTML = "<p style='color: #e74c3c;'>Access denied. Admin privileges required.</p>"
            else:
                vote_history_container.innerHTML = f"<p style='color: #e74c3c;'>Failed to load vote history. Status: {req.status}</p>"

        vote_history_url = f"{BASE_URL}/api/v1/admin/vote-history"
        if self.current_group_id:
            vote_history_url += f"?game_group_id={self.current_group_id}"

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", vote_history_url, True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def get_selected_users(self):
        """Get list of selected users from checkboxes"""
        selected_users = []
        checkboxes = document.select(".user-select-checkbox")
        for checkbox in checkboxes:
            if checkbox.checked:
                selected_users.append(
                    {
                        "email": checkbox.attrs.get("data-email", ""),
                        "username": checkbox.attrs.get("data-username", ""),
                        "authorizations": checkbox.attrs.get("data-authorizations", ""),
                    }
                )
        return selected_users

    def delete_selected_users(self):
        """Delete selected users after confirmation"""
        selected_users = self.get_selected_users()

        if not selected_users:
            self.show_notification(
                "Please select at least one user to delete.", "error"
            )
            return

        # Confirm deletion
        usernames = ", ".join([u["username"] for u in selected_users])
        count = len(selected_users)
        confirm_msg = (
            f"Are you sure you want to delete {count} user(s)?\n\nUsers: {usernames}"
        )

        if not window.confirm(confirm_msg):
            return

        # Track deletion results
        deleted_count = 0
        failed_deletions = []
        total = len(selected_users)

        def delete_user(username, idx):
            """Delete a single user"""
            nonlocal deleted_count, failed_deletions

            def on_complete(req):
                nonlocal deleted_count, failed_deletions

                if req.status == 200:
                    deleted_count += 1
                else:
                    error_msg = f"{username}: {req.text}"
                    failed_deletions.append(error_msg)

                # Check if all requests are complete
                if deleted_count + len(failed_deletions) == total:
                    # Show results
                    if deleted_count > 0 and len(failed_deletions) == 0:
                        self.show_notification(
                            f"Successfully deleted {deleted_count} user(s).", "success"
                        )
                    elif deleted_count > 0:
                        self.show_notification(
                            f"Deleted {deleted_count} user(s). Failed: {len(failed_deletions)}",
                            "error",
                            5000,
                        )
                    else:
                        self.show_notification(
                            f"Failed to delete all users. {failed_deletions[0] if failed_deletions else ''}",
                            "error",
                            5000,
                        )

                    # Reload the user list
                    self.load_users()

            req = ajax.Ajax()
            req.bind("complete", on_complete)
            req.open("DELETE", f"{BASE_URL}/api/v1/admin/user/{username}", True)
            req.set_header(
                "Authorization", f"Bearer {storage.get('auth_token','')}"
            )
            req.send()

        # Delete each selected user
        for idx, user in enumerate(selected_users):
            delete_user(user["username"], idx)

    def request_magic_link(self):
        """Request a reusable (non-one-time) magic link for the selected user"""
        selected_users = self.get_selected_users()

        if len(selected_users) != 1:
            self.show_notification(
                "Please select exactly one user to generate a login link.", "error"
            )
            return

        email = selected_users[0]["email"]

        def on_complete(req):
            if req.status == 200:
                response = json.loads(req.text)
                magic_link = response.get("magic_link")
                if magic_link:
                    self.show_magic_link(magic_link, email)
                else:
                    self.show_notification(
                        "No magic link returned from server.", "error"
                    )
            else:
                try:
                    error = json.loads(req.text)
                    self.show_notification(
                        f"Failed to generate link: {error.get('detail', 'Unknown error')}",
                        "error",
                    )
                except Exception:  # noqa: BLE001
                    self.show_notification(
                        f"Failed to generate link. Status: {req.status}", "error"
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("POST", f"{BASE_URL}/api/v1/auth/action/request-link", True)
        req.set_header("Content-Type", "application/json")
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send(json.dumps({"email": email, "one_time_link": False}))

    def show_magic_link(self, magic_link, email):
        """Display the generated magic link to the admin"""
        form_container = document["add-user-form-container"]
        if not form_container:
            return

        form_html = f"""
        <div class="add-user-form">
            <h3>Login Link</h3>
            <p>Reusable login link for <strong>{email}</strong>. This link remains valid until 24&nbsp;hours after creation. Share it securely.</p>
            <div class="form-group">
                <label for="magic-link-display">Magic Link:</label>
                <div style="display: flex; gap: 0.5rem; align-items: stretch;">
                    <input type="text" id="magic-link-display" value="{magic_link}" readonly
                           style="flex: 1; background: #f8f9fa; cursor: text; font-size: 0.9rem; font-family: monospace;" />
                    <button id="copy-magic-link-btn" class="submit-btn" style="white-space: nowrap;">Copy</button>
                </div>
            </div>
            <div class="form-actions">
                <button type="button" id="close-magic-link" class="submit-btn">Close</button>
            </div>
        </div>
        """

        form_container.innerHTML = form_html

        # Hide the Get Login Link button while the panel is open
        link_btn = document["get-magic-link-btn"]
        if link_btn:
            link_btn.style.display = "none"

        copy_btn = document["copy-magic-link-btn"]
        if copy_btn:

            def do_copy(e):
                window.navigator.clipboard.writeText(magic_link)
                copy_btn.textContent = "Copied!"
                timer.set_timeout(
                    lambda: setattr(copy_btn, "textContent", "Copy"), 2000
                )

            copy_btn.bind("click", do_copy)

        close_btn = document["close-magic-link"]
        if close_btn:

            def do_close(e):
                form_container.innerHTML = ""
                btn = document["get-magic-link-btn"]
                if btn:
                    btn.style.display = ""

            close_btn.bind("click", do_close)

    # ------------------------------------------------------------------
    # Game group administration
    # ------------------------------------------------------------------

    def load_game_groups(self):
        """Fetch game groups, populate the selector, then load the selected group's users."""

        def on_complete(req):
            if req.status == 200:
                response = json.loads(req.text)
                self.game_groups = response.get("game_groups", [])

                # Keep the current selection when it still exists; otherwise
                # fall back to the Default group (or the first group).
                still_exists = any(
                    g.get("external_id") == self.current_group_id
                    for g in self.game_groups
                )
                if not still_exists:
                    default_group = next(
                        (g for g in self.game_groups if g.get("name") == "Default"),
                        None,
                    )
                    chosen = default_group or (
                        self.game_groups[0] if self.game_groups else None
                    )
                    self.current_group_id = (
                        chosen.get("external_id") if chosen else None
                    )

                self.render_group_selector()
            else:
                self.show_notification("Failed to load game groups.", "error")
            self.load_users()

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/admin/game-group", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def render_group_selector(self):
        """Fill the group <select> and bind the selector controls once."""
        select_el = document["group-select"]
        if not select_el:
            return

        options_html = ""
        for group in self.game_groups:
            name = group.get("name", "")
            member_count = group.get("member_count", 0)
            options_html += (
                f'<option value="{group.get("external_id", "")}">'
                f"{name} ({member_count})</option>"
            )
        select_el.innerHTML = options_html
        if self.current_group_id:
            select_el.value = self.current_group_id

        # Only groups admins may create/edit/delete groups; other admins keep
        # the read-only selector (the backend enforces the same rule).
        can_manage_groups = self.has_authorization("is_groups_admin")
        for btn_id in ("new-group-btn", "edit-group-btn", "delete-group-btn"):
            btn = document[btn_id]
            if btn:
                btn.style.display = "" if can_manage_groups else "none"

        if not self._group_ui_bound:
            self._group_ui_bound = True
            select_el.bind("change", lambda e: self.handle_group_select(e))

            new_group_btn = document["new-group-btn"]
            if new_group_btn:
                new_group_btn.bind("click", lambda e: self.show_group_form("new"))

            edit_group_btn = document["edit-group-btn"]
            if edit_group_btn:
                edit_group_btn.bind(
                    "click", lambda e: self.show_group_form("edit")
                )

            delete_group_btn = document["delete-group-btn"]
            if delete_group_btn:
                delete_group_btn.bind(
                    "click", lambda e: self.delete_selected_group()
                )

    def handle_group_select(self, event):
        """Switch the admin panel to the group chosen in the selector."""
        select_el = document["group-select"]
        if select_el:
            self.current_group_id = select_el.value
        self.load_users()

    def get_current_group(self):
        """The game_groups entry for the selected group, if loaded."""
        return next(
            (
                g
                for g in self.game_groups
                if g.get("external_id") == self.current_group_id
            ),
            None,
        )

    def show_group_form(self, mode):
        """Display the create/edit game group form (below the selector bar)"""
        form_container = document["group-form-container"]
        if not form_container:
            return

        title = "New Game Group"
        submit_label = "Create Group"
        name_value = ""
        description_value = ""

        if mode == "edit":
            current = self.get_current_group()
            if not current:
                self.show_notification(
                    "Select a game group to edit first.", "error"
                )
                return
            name_value = current.get("name", "")
            description_value = current.get("description") or ""
            title = f"Edit Game Group: {name_value}"
            submit_label = "Save Group"

        preview_html = ""
        if mode == "edit" and current and current.get("has_image"):
            preview_html = f"""
                <div class="form-group">
                    <label>Current logo:</label>
                    <img src="{BASE_URL}/api/v1/auth/game-group/{self.current_group_id}/image"
                         style="max-height: 64px; display: block;" alt="Current group logo" />
                </div>
            """

        form_html = f"""
        <div class="add-user-form">
            <h3>{title}</h3>
            <form id="group-form">
                <div class="form-group">
                    <label for="group-name">Name:</label>
                    <input type="text" id="group-name" name="name" value="{name_value}" required />
                </div>
                <div class="form-group">
                    <label for="group-description">Description:</label>
                    <input type="text" id="group-description" name="description" value="{description_value}" />
                </div>
                {preview_html}
                <div class="form-group">
                    <label for="group-image">Logo image (PNG/JPEG/WebP/GIF, max 5 MB):</label>
                    <input type="file" id="group-image" accept="image/png,image/jpeg,image/webp,image/gif" />
                </div>
                <div class="form-actions">
                    <button type="submit" class="submit-btn">{submit_label}</button>
                    <button type="button" id="cancel-group-form" class="submit-btn" style="margin-left: 1rem;">Cancel</button>
                </div>
            </form>
        </div>
        """

        form_container.innerHTML = form_html
        self.group_form_mode = mode

        group_form = document["group-form"]
        if group_form:
            group_form.bind("submit", lambda e: self.handle_group_form_submit(e))

        cancel_btn = document["cancel-group-form"]
        if cancel_btn:
            cancel_btn.bind("click", lambda e: self.hide_group_form())

    def hide_group_form(self):
        """Hide the game group form"""
        form_container = document["group-form-container"]
        if form_container:
            form_container.innerHTML = ""
        self.group_form_mode = None

    def hide_add_existing_user_form(self):
        """Hide the add-existing-user-to-group form"""
        form_container = document["add-user-form-container"]
        if form_container:
            form_container.innerHTML = ""

    def handle_group_form_submit(self, event):
        """Handle game group form submission (create or update), then upload
        the chosen logo image if one was picked in the form."""
        event.preventDefault()

        name = document["group-name"].value.strip()
        description = document["group-description"].value.strip()

        if not name:
            self.show_notification("Group name is required.", "error")
            return

        file_obj = None
        file_input = document["group-image"]
        if file_input and file_input.files and len(file_input.files) > 0:
            file_obj = file_input.files[0]
            if file_obj.size > 5 * 1024 * 1024:
                self.show_notification(
                    "Image exceeds the 5 MB limit.", "error", 5000
                )
                return
            if not (file_obj.type or "").startswith("image/"):
                self.show_notification(
                    "Please choose an image file.", "error", 5000
                )
                return

        group_data = {"name": name, "description": description}
        if self.group_form_mode == "edit":
            group_data["external_id"] = self.current_group_id

        def upload_chosen_image(group_external_id):
            """Read the picked file as base64 and POST it to the image endpoint."""

            def on_file_loaded(evt):
                data_url = reader.result or ""
                image_base64 = (
                    data_url.split(",", 1)[1] if "," in data_url else data_url
                )
                self._upload_group_image(
                    group_external_id, image_base64, file_obj.type
                )

            # Brython 3.14 cannot call FileReader as a function
            # (window.FileReader() raises "Please use the 'new' operator"),
            # so construct it through JS.
            reader = window.eval("new FileReader()")
            reader.onload = on_file_loaded
            reader.onerror = lambda e: self.show_notification(
                "Failed to read the image file.", "error", 5000
            )
            reader.readAsDataURL(file_obj)

        def on_complete(req):
            if req.status == 200:
                if file_obj is None:
                    self.show_notification(
                        f"Game group '{name}' saved successfully!", "success"
                    )
                    self.hide_group_form()
                    self.load_game_groups()
                    return
                # The upsert response carries the group's external id, which
                # a create needs for the follow-up image upload.
                group_external_id = self.current_group_id
                try:
                    group_external_id = json.loads(req.text).get(
                        "group_id", group_external_id
                    )
                except Exception:  # noqa: BLE001, S110
                    pass
                upload_chosen_image(group_external_id)
            else:
                try:
                    error = json.loads(req.text)
                    self.show_notification(
                        f"Failed to save game group: {error.get('detail', 'Unknown error')}",
                        "error",
                        5000,
                    )
                except Exception:  # noqa: BLE001
                    self.show_notification(
                        f"Failed to save game group. Status: {req.status}",
                        "error",
                        5000,
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("POST", f"{BASE_URL}/api/v1/admin/game-group", True)
        req.set_header("Content-Type", "application/json")
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send(json.dumps(group_data))

    def _upload_group_image(self, group_external_id, image_base64, content_type):
        """POST the base64-encoded logo to the group image endpoint."""

        def on_complete(req):
            if req.status == 200:
                self.show_notification("Group image uploaded!", "success")
                # Tell the nav to refresh its logo, and re-read the admin
                # group list so the preview/has_image state stays current.
                window.dispatchEvent(window.CustomEvent("group-image-updated"))
                self.hide_group_form()
                self.load_game_groups()
            else:
                try:
                    error = json.loads(req.text)
                    detail = error.get("detail", "Unknown error")
                except Exception:  # noqa: BLE001
                    detail = f"Status: {req.status}"
                self.show_notification(
                    f"Failed to upload group image: {detail}", "error", 5000
                )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open(
            "POST",
            f"{BASE_URL}/api/v1/admin/game-group/{group_external_id}/image",
            True,
        )
        req.set_header("Content-Type", "application/json")
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send(
            json.dumps(
                {
                    "image_base64": image_base64,
                    "content_type": content_type or "image/png",
                }
            )
        )

    def delete_selected_group(self):
        """Delete the selected game group after confirmation"""
        if not self.current_group_id:
            self.show_notification("Select a game group to delete first.", "error")
            return

        current = self.get_current_group()
        name = current.get("name", "") if current else ""
        if name == "Default":
            self.show_notification(
                "The Default game group cannot be deleted.", "error"
            )
            return

        confirm_msg = (
            f"Are you sure you want to delete game group '{name}'?\n\n"
            "Its memberships will be removed. Groups with recorded "
            "activity cannot be deleted."
        )
        if not window.confirm(confirm_msg):
            return

        def on_complete(req):
            if req.status == 200:
                self.show_notification(
                    f"Game group '{name}' deleted successfully!", "success"
                )
                self.current_group_id = None
                self.load_game_groups()
            else:
                try:
                    error = json.loads(req.text)
                    self.show_notification(
                        f"Failed to delete game group: {error.get('detail', 'Unknown error')}",
                        "error",
                        5000,
                    )
                except Exception:  # noqa: BLE001
                    self.show_notification(
                        f"Failed to delete game group. Status: {req.status}",
                        "error",
                        5000,
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open(
            "DELETE",
            f"{BASE_URL}/api/v1/admin/game-group/{self.current_group_id}",
            True,
        )
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def show_add_existing_user_form(self):
        """Display the add-existing-user-to-group form"""
        if not self.current_group_id:
            self.show_notification("Select a game group first.", "error")
            return

        form_container = document["add-user-form-container"]
        if not form_container:
            return

        current = self.get_current_group()
        group_name = current.get("name", "") if current else ""

        # Populate the dropdown with accounts that are not already members.
        form_container.innerHTML = "<p>Loading users...</p>"

        def on_complete(req):
            if req.status != 200:
                form_container.innerHTML = ""
                self.show_notification("Failed to load users.", "error")
                return

            response = json.loads(req.text)
            all_users = response.get("users", [])
            member_emails = {u.get("email") for u in self.current_users}
            candidates = [
                u for u in all_users if u.get("email") not in member_emails
            ]

            if not candidates:
                form_container.innerHTML = (
                    "<p>All existing users are already members of this "
                    "group.</p>"
                )
                return

            options_html = ""
            for user in candidates:
                options_html += (
                    f'<option value="{user.get("email", "")}">'
                    f"{user.get('username', '')} ({user.get('email', '')})"
                    "</option>"
                )

            form_html = f"""
            <div class="add-user-form">
                <h3>Add Existing User to Group: {group_name}</h3>
                <p>The user must already have an account; this only grants membership.</p>
                <form id="add-existing-user-form">
                    <div class="form-group">
                        <label for="existing-user-select">User:</label>
                        <select id="existing-user-select" name="email">{options_html}</select>
                    </div>
                    <div class="form-actions">
                        <button type="submit" class="submit-btn">Add to Group</button>
                        <button type="button" id="cancel-add-existing-user" class="submit-btn" style="margin-left: 1rem;">Cancel</button>
                    </div>
                </form>
            </div>
            """

            form_container.innerHTML = form_html

            bind_add_existing_user_form()

        def bind_add_existing_user_form():
            add_form = document["add-existing-user-form"]
            if add_form:
                add_form.bind(
                    "submit", lambda e: self.handle_add_existing_user_submit(e)
                )

            cancel_btn = document["cancel-add-existing-user"]
            if cancel_btn:
                cancel_btn.bind(
                    "click", lambda e: self.hide_add_existing_user_form()
                )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/admin/user?limit=1000", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def handle_add_existing_user_submit(self, event):
        """Handle add-existing-user-to-group form submission"""
        event.preventDefault()

        email = document["existing-user-select"].value.strip()
        if not email:
            self.show_notification("Please choose a user.", "error")
            return

        def on_complete(req):
            if req.status == 200:
                self.show_notification(
                    f"User '{email}' added to the group!", "success"
                )
                self.hide_add_existing_user_form()
                self.load_game_groups()
            else:
                try:
                    error = json.loads(req.text)
                    self.show_notification(
                        f"Failed to add user to group: {error.get('detail', 'Unknown error')}",
                        "error",
                        5000,
                    )
                except Exception:  # noqa: BLE001
                    self.show_notification(
                        f"Failed to add user to group. Status: {req.status}",
                        "error",
                        5000,
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open(
            "POST",
            f"{BASE_URL}/api/v1/admin/game-group/{self.current_group_id}/user",
            True,
        )
        req.set_header("Content-Type", "application/json")
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send(json.dumps({"email": email}))

    def remove_selected_from_group(self):
        """Remove selected users from the current group (accounts are kept)"""
        if not self.current_group_id:
            self.show_notification("Select a game group first.", "error")
            return

        selected_users = self.get_selected_users()
        if not selected_users:
            self.show_notification(
                "Please select at least one user to remove from the group.",
                "error",
            )
            return

        current = self.get_current_group()
        group_name = current.get("name", "") if current else ""
        usernames = ", ".join([u["username"] for u in selected_users])
        count = len(selected_users)
        confirm_msg = (
            f"Remove {count} user(s) from game group '{group_name}'?\n\n"
            f"Users: {usernames}\n\nTheir accounts are kept."
        )
        if not window.confirm(confirm_msg):
            return

        removed_count = 0
        failed_removals = []
        total = len(selected_users)

        def remove_user(email):
            nonlocal removed_count, failed_removals

            def on_complete(req):
                nonlocal removed_count, failed_removals

                if req.status == 200:
                    removed_count += 1
                else:
                    failed_removals.append(f"{email}: Status {req.status}")

                if removed_count + len(failed_removals) == total:
                    if removed_count > 0 and not failed_removals:
                        self.show_notification(
                            f"Removed {removed_count} user(s) from the group.",
                            "success",
                        )
                    elif removed_count > 0:
                        self.show_notification(
                            f"Removed {removed_count} user(s). Failed: {len(failed_removals)}",
                            "error",
                            5000,
                        )
                    else:
                        self.show_notification(
                            f"Failed to remove users from the group. {failed_removals[0] if failed_removals else ''}",
                            "error",
                            5000,
                        )
                    self.load_game_groups()

            req = ajax.Ajax()
            req.bind("complete", on_complete)
            req.open(
                "DELETE",
                f"{BASE_URL}/api/v1/admin/game-group/{self.current_group_id}/user/{email}",
                True,
            )
            req.set_header(
                "Authorization", f"Bearer {storage.get('auth_token','')}"
            )
            req.send()

        for user in selected_users:
            remove_user(user["email"])
