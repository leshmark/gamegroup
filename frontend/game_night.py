import json
from datetime import UTC, datetime, timedelta

from browser import ajax, document, timer, window
from browser.local_storage import storage

from config import BASE_URL
from utils import Utils
from vote_mixin import VoteMixin


class GameNight(VoteMixin):
    """Handles the Game Night section: requested games, log-entry form, and past sessions"""

    SESSIONS_PER_PAGE = 5

    def __init__(self, current_user=None):
        self.current_user = current_user
        self.utils = Utils()
        self._current_page = 1
        self._all_games = []  # populated when section is shown
        self._group_members = []  # populated when section is shown (attendee picker)
        self._quick_vote_bound = False  # static quick-vote widgets bind once
        self._select_all_bound = False  # static header checkbox binds once
        # Game ids whose "played" checkbox is ticked; survives every table
        # rebuild and clears only on a full page refresh (new instance) or when
        # Populate from Votes consumes the selection.
        self._checked_game_ids = set()

    @staticmethod
    def _utc_string_to_local(dt_string):
        """Convert a UTC ISO-8601 timestamp string from the backend into a naive
        datetime in the browser's local timezone, for display purposes."""
        dt_utc = datetime.fromisoformat(str(dt_string))
        if dt_utc.tzinfo is None:
            dt_utc = dt_utc.replace(tzinfo=UTC)
        js_date = window.Date.new(dt_utc.timestamp() * 1000)
        offset_minutes = js_date.getTimezoneOffset()
        return dt_utc.replace(tzinfo=None) - timedelta(minutes=offset_minutes)

    @staticmethod
    def _local_input_to_utc_iso(local_value):
        """Convert a <input type="datetime-local"> value (local wall-clock, no
        offset) into a UTC ISO-8601 string suitable for sending to the backend."""
        return str(window.Date.new(local_value).toISOString())

    def _next_tuesday_6pm(self):
        """Return the next Tuesday at 18:00 as a datetime string for an input[type=datetime-local].
        If today is Tuesday, returns today."""
        today = datetime.now()
        # weekday(): Monday=0 … Sunday=6; Tuesday=1
        days_ahead = (1 - today.weekday()) % 7
        next_tuesday = today + timedelta(days=days_ahead)
        dt = next_tuesday.replace(hour=18, minute=0, second=0, microsecond=0)
        return dt.strftime("%Y-%m-%dT%H:%M")

    # ------------------------------------------------------------------ #
    # Public entry point                                                   #
    # ------------------------------------------------------------------ #

    def load(self):
        """Load all three sub-sections of the game night page"""
        self._load_requested_games()
        self._load_voters()
        self._bind_log_form_btn()
        self._load_sessions(page=1)
        self._load_all_games_for_dropdown()
        self._load_group_members()
        self._show_hide_log_play_button()
        self._load_discussion()
        self._bind_quick_vote()
        self._bind_select_all()

    def _show_hide_log_play_button(self):
        section = document.get(selector="#game-night-form-panel")
        if section:
            if self._has_contributor_or_admin():
                section[0].style.display = "block"
            else:
                section[0].style.display = "none"

    def _has_contributor_or_admin(self):
        return self.utils.has_authorization(self.current_user, "is_contributor") or self.utils.has_authorization(
            self.current_user, "is_admin"
        )

    def _bind_log_form_btn(self):
        btn = document.get(selector="#log-a-play-btn")
        if btn:
            if self._has_contributor_or_admin():
                btn[0].bind("click", lambda e: self._show_log_form())
            else:
                btn[0].style.display = "none"

    def _show_log_form(self):
        btn = document.get(selector="#log-a-play-btn")
        if btn:
            btn[0].style.display = "none"
        self._render_log_form()
        self.load()

    def _hide_log_form(self):
        container = document.get(selector="#game-night-form-container")
        if container:
            container[0].innerHTML = ""
        btn = document.get(selector="#log-a-play-btn")
        if btn:
            btn[0].style.display = ""

    # ------------------------------------------------------------------ #
    # Section 1 – Requested Games                                         #
    # ------------------------------------------------------------------ #

    def _load_requested_games(self):
        container = document.get(selector="#requested-games-body")
        if not container:
            return
        container[0].innerHTML = "<tr><td colspan='5'>Loading…</td></tr>"
        is_contributor = self._has_contributor_or_admin()

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                games = data.get("games", [])
                if not games:
                    container[
                        0
                    ].innerHTML = "<tr><td colspan='5'>No votes yet.</td></tr>"
                    self._sync_select_all()
                    return
                rows = ""
                for g in games:
                    bgg_link = g.get("bgg_link") or ""
                    rulespal_link = g.get("rules_link") or self.utils.rulespal_url(
                        g.get("title", "")
                    )
                    rules_link_html = (
                        f'<br><a class="requested-game-rules-link" href="{rulespal_link}" '
                        f'target="_blank" rel="noopener noreferrer">View Rules</a>'
                        if rulespal_link
                        else ""
                    )
                    img = (
                        f'<img src="{g["image_url"]}" alt="">'
                        if g.get("image_url")
                        else ""
                    )
                    rating = g.get("bgg_rating") or "—"
                    short_desc = g.get("short_description") or ""
                    desc_row = (
                        f'<tr><td colspan="5" class="short-desc-cell">{short_desc}</td></tr>'
                        if short_desc
                        else ""
                    )
                    if is_contributor:
                        vote_cell = (
                            f'<button class="game-card-next-play-vote-btn requested-game-vote-btn"'
                            f' data-game-id="{g["external_id"]}">'
                            f"Vote +/- {g['next_play_vote_count']}"
                            f"</button>"
                        )
                    else:
                        vote_cell = f"<strong>{g['next_play_vote_count']}</strong>"
                    min_p = g.get("min_players") or ""
                    max_p = g.get("max_players") or ""
                    if min_p and max_p:
                        players = f"{min_p}–{max_p}" if min_p != max_p else str(min_p)
                    elif min_p or max_p:
                        players = str(min_p or max_p)
                    else:
                        players = "—"
                    rows += (
                        f"<tr>"
                        f'<td><input type="checkbox" class="requested-game-check" data-game-id="{g["external_id"]}" data-game-title="{g["title"]}"></td>'
                        f'<td class="requested-game-image-cell"><a href="{bgg_link}" target="_blank" rel="noopener noreferrer">{img}<br>{g["title"]}</a>{rules_link_html}</td>'
                        f"<td>{players}</td>"
                        f"<td>{rating}</td>"
                        f"<td>{vote_cell}</td>"
                        f"</tr>"
                        f"{desc_row}"
                    )
                container[0].innerHTML = rows
                if is_contributor:
                    for btn in document.select(".requested-game-vote-btn"):
                        btn.bind("click", self.toggle_vote)
                self._restore_requested_checks()
            else:
                container[
                    0
                ].innerHTML = (
                    "<tr><td colspan='5'>Failed to load requested games.</td></tr>"
                )
                self._sync_select_all()

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/game-night/requested-games?limit=10{self._group_suffix()}", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def on_votes_changed(self):
        """Refresh the voters line and the requested-games table after a vote
        toggle succeeds (VoteMixin hook) — counts and table ordering change
        with every vote, cast from a row button or the quick-vote button."""
        self._load_voters()
        self._load_requested_games()

    # ---- checkbox persistence + select all/clear all ---------------------- #

    def _bind_select_all(self):
        """Wire the header select all/clear all checkbox. load() runs
        repeatedly; the static header element must not accumulate handlers."""
        select_all = document.get(selector="#requested-games-select-all")
        if not select_all or self._select_all_bound:
            return
        select_all[0].bind("change", self._handle_select_all)
        self._select_all_bound = True

    def _restore_requested_checks(self):
        """After a table rebuild, re-tick the rows saved in _checked_game_ids
        and bind each row's change handler so ticks persist across rebuilds."""
        for cb in document.select(".requested-game-check"):
            cb.checked = cb.attrs["data-game-id"] in self._checked_game_ids
            cb.bind("change", self._handle_requested_check)
        self._sync_select_all()

    def _handle_requested_check(self, event):
        game_id = event.target.attrs["data-game-id"]
        if event.target.checked:
            self._checked_game_ids.add(game_id)
        else:
            self._checked_game_ids.discard(game_id)
        self._sync_select_all()

    def _handle_select_all(self, event):
        checked = event.target.checked
        for cb in document.select(".requested-game-check"):
            cb.checked = checked
            game_id = cb.attrs["data-game-id"]
            if checked:
                self._checked_game_ids.add(game_id)
            else:
                self._checked_game_ids.discard(game_id)

    def _sync_select_all(self):
        """Header checkbox reflects the rows: checked only when the table has
        rows and every one of them is ticked."""
        select_all = document.get(selector="#requested-games-select-all")
        if not select_all:
            return
        boxes = document.select(".requested-game-check")
        select_all[0].checked = bool(boxes) and all(cb.checked for cb in boxes)

    # ------------------------------------------------------------------ #
    # Quick vote – dropdown + toggle button below the Requested Games     #
    # header; toggling reuses VoteMixin against the group-scoped library  #
    # ------------------------------------------------------------------ #

    def _bind_quick_vote(self):
        """Wire the quick-vote dropdown and toggle button. The row is
        contributor/admin-only, matching the vote buttons elsewhere."""
        row = document.get(selector="#quick-vote-row")
        select_el = document.get(selector="#quick-vote-select")
        btn = document.get(selector="#quick-vote-btn")
        if not row or not select_el or not btn:
            return
        if not self._has_contributor_or_admin():
            row[0].style.display = "none"
            return
        row[0].style.display = ""
        if not self._quick_vote_bound:
            # load() runs repeatedly (section shown, log form opened); these
            # static elements would otherwise accumulate duplicate handlers.
            select_el[0].bind("change", self._handle_quick_vote_change)
            btn[0].bind("click", self.toggle_vote)
            self._quick_vote_bound = True

    def _render_quick_vote_select(self):
        """Fill the quick-vote dropdown from the group-scoped library list
        (the same fetch that feeds the log-form game picker)."""
        select_el = document.get(selector="#quick-vote-select")
        if not select_el:
            return
        options_html = "".join(
            f'<option value="{g["external_id"]}">{g["title"]}</option>'
            for g in sorted(self._all_games, key=lambda g: g["title"].lower())
        )
        if not options_html:
            select_el[0].innerHTML = '<option value="" disabled selected>No games found</option>'
        else:
            select_el[0].innerHTML = (
                '<option value="" disabled selected>Choose a game to vote on…</option>'
                + options_html
            )
        # The rebuilt list drops the selection; clear the button to match
        self._reset_quick_vote_button()

    def _reset_quick_vote_button(self):
        btn = document.get(selector="#quick-vote-btn")
        if not btn:
            return
        button = btn[0]
        button.disabled = True
        button.textContent = "Vote +/-"
        button.classList.remove("voted")
        button.removeAttribute("data-game-id")

    def _handle_quick_vote_change(self, event):
        """Point the toggle button at the selected game and show its current
        vote state (count + whether the current user has already voted)."""
        select_el = document.get(selector="#quick-vote-select")
        btn = document.get(selector="#quick-vote-btn")
        if not select_el or not btn:
            return
        game_id = select_el[0].value
        if not game_id:
            self._reset_quick_vote_button()
            return
        button = btn[0]
        button.setAttribute("data-game-id", game_id)
        button.disabled = True
        button.textContent = "..."
        self._refresh_quick_vote_state(game_id, button)

    def _refresh_quick_vote_state(self, game_id, button):
        """GET the selected game's vote info and render it on the quick-vote
        button (success path reuses VoteMixin._update_vote_button)."""

        def on_complete(req):
            if req.status == 200:
                response = json.loads(req.text)
                self._update_vote_button(
                    button,
                    response.get("total_votes", 0),
                    response.get("user_has_voted", False),
                )
            else:
                button.textContent = "Vote +/-"
                button.disabled = False

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/game/{game_id}/vote{self._group_suffix(sep='?')}", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def _load_voters(self):
        """Show which members have cast a next-play vote — names only, not what
        they voted for — so it is visible who has not weighed in yet."""
        container = document.get(selector="#requested-games-voters")
        if not container:
            return
        container[0].innerHTML = "Loading…"

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                voters = data.get("voters", [])
                if voters:
                    container[0].innerHTML = "Voted: " + ", ".join(voters)
                else:
                    container[0].innerHTML = "No one has voted yet."
            else:
                container[0].innerHTML = ""

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/game-night/voters{self._group_suffix(sep='?')}", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    # ------------------------------------------------------------------ #
    # Section 2 – Log-entry form                                          #
    # ------------------------------------------------------------------ #

    def _render_log_form(self):
        container = document.get(selector="#game-night-form-container")
        if not container:
            return

        default_dt = self._next_tuesday_6pm()

        form_html = f"""
        <form id="game-night-form">
            <div class="form-group">
                <label for="session-date">Date &amp; Time:</label>
                <input type="datetime-local" id="session-date" name="session_date"
                       value="{default_dt}" required>
            </div>
            <div class="form-group">
                <label for="session-location">Location:</label>
                <input type="text" id="session-location" name="location"
                       placeholder="e.g. Mark's place" maxlength="500">
            </div>
            <div class="form-group">
                <label>Games Played:</label>
                <div class="game-night-picker-row">
                    <input type="text" id="games-played-search" placeholder="Search games\u2026"
                           autocomplete="off">
                    <button type="button" id="add-play-game-btn" class="submit-btn secondary-btn">Add</button>
                </div>
                <select id="games-played-select" size="5" class="game-night-select">
                    <option value="" disabled>Loading games\u2026</option>
                </select>
                <input type="hidden" id="pending-game-id" value="">
                <div id="games-played-selected" class="game-night-selected-games"></div>
                <input type="hidden" id="games-played-data" name="games_played" value="[]">
            </div>
            <div class="form-group">
                <label>Attendees:</label>
                <div id="session-attendees" class="game-night-attendee-list">Loading members…</div>
            </div>
            <div class="form-group">
                <button type="button" id="populate-from-votes-btn" class="submit-btn secondary-btn">
                    Populate from Votes
                </button>
            </div>
            <div class="form-group">
                <label for="session-notes">Notes:</label>
                <textarea id="session-notes" name="notes" rows="10"
                          placeholder="How did it go? Who won? Any highlights or misses?"></textarea>
            </div>
            <div class="form-actions">
                <button type="submit" class="submit-btn">Submit Game Night</button>
                <button type="button" id="cancel-log-play-btn" class="submit-btn">Cancel</button>
            </div>
        </form>
        <div id="game-night-message" class="message"></div>
        """
        container[0].innerHTML = form_html

        search_input = document.get(selector="#games-played-search")
        if search_input:
            search_input[0].bind("input", self._handle_game_search)

        select_el = document.get(selector="#games-played-select")
        if select_el:
            select_el[0].bind("change", self._handle_select_change)

        populate_btn = document.get(selector="#populate-from-votes-btn")
        if populate_btn:
            populate_btn[0].bind("click", self._populate_from_votes)

        add_play_game_btn = document.get(selector="#add-play-game-btn")
        if add_play_game_btn:
            add_play_game_btn[0].bind("click", self._handle_add_play_game_btn)

        form = document.get(selector="#game-night-form")
        if form:
            form[0].bind("submit", self._handle_submit)

        cancel_btn = document.get(selector="#cancel-log-play-btn")
        if cancel_btn:
            cancel_btn[0].bind("click", lambda e: self._hide_log_form())

        self._render_attendee_list()

    def _load_group_members(self):
        """Fetch the current game group's members for the attendee multi-select"""

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                self._group_members = data.get("members", [])
                # Refresh the picker if the form happens to be open already
                self._render_attendee_list()

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/game-night/group-members{self._group_suffix(sep='?')}", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def _render_attendee_list(self):
        """Render the group members as checkboxes in the open form (if any)"""
        container = document.get(selector="#session-attendees")
        if not container:
            return
        if not self._group_members:
            container[0].innerHTML = "<span class='game-night-attendee-empty'>No group members found.</span>"
            return
        html = ""
        for m in self._group_members:
            # Usernames end to end (owner rule 2026-12-29): /group-members
            # returns no emails at all, and the session POST sends the
            # username; the backend resolves it to the data-layer email.
            username = m.get("username") or ""
            html += (
                f'<label class="game-night-attendee-option">'
                f'<input type="checkbox" class="session-attendee-check" data-username="{username}">'
                f"{username}</label>"
            )
        container[0].innerHTML = html

    def _load_all_games_for_dropdown(self):
        """Fetch a full game list (id + title) for the game picker"""

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                self._all_games = data.get("games", [])
                # Populate the select with all games initially
                self._update_game_select("")
                self._render_quick_vote_select()

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        # The library read is group-scoped (game_group_id is required); use the
        # nav-selected group persisted by the group switcher.
        req.open(
            "GET",
            f"{BASE_URL}/api/v1/game?limit=1000&offset=0{self.utils.group_suffix()}",
            True,
        )
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def _update_game_select(self, query: str):
        """Rebuild the <select> options filtered by query, excluding already-selected games"""
        select_el = document.get(selector="#games-played-select")
        if not select_el:
            return
        selected_ids = [g["id"] for g in self._get_selected_games()]
        q = query.strip().lower()
        matches = sorted(
            [
                g
                for g in self._all_games
                if (not q or q in g["title"].lower()) and g["external_id"] not in selected_ids
            ],
            key=lambda g: g["title"].lower(),
        )
        options_html = "".join(
            f'<option value="{g["external_id"]}">{g["title"]}</option>' for g in matches
        )
        if not options_html:
            options_html = '<option value="" disabled>No matches</option>'
        select_el[0].innerHTML = options_html

    def _handle_game_search(self, event):
        search_input = document.get(selector="#games-played-search")
        query = search_input[0].value if search_input else ""
        self._update_game_select(query)

    def _handle_select_change(self, event):
        """Cache the highlighted game id in a hidden input and fill the search box"""
        select_el = document.get(selector="#games-played-select")
        search_input = document.get(selector="#games-played-search")
        pending_input = document.get(selector="#pending-game-id")
        if not select_el:
            return
        game_id_str = select_el[0].value
        if not game_id_str:
            return
        game_id = game_id_str  # external GUID7 id (string)
        id_to_title = {g["external_id"]: g["title"] for g in self._all_games}
        game_title = id_to_title.get(game_id, "")
        if pending_input:
            pending_input[0].value = game_id_str
        if search_input and game_title:
            search_input[0].value = game_title

    def _handle_add_play_game_btn(self, event):
        """Add the pending game (from hidden input) to the selected games list"""
        pending_input = document.get(selector="#pending-game-id")
        if not pending_input or not pending_input[0].value:
            return
        pending_val = pending_input[0].value
        game_id = pending_val  # external GUID7 id (string)
        id_to_title = {g["external_id"]: g["title"] for g in self._all_games}
        game_title = id_to_title.get(game_id, "")
        if not game_title:
            return
        self._add_selected_game(game_id, game_title)
        pending_input[0].value = ""
        search_input = document.get(selector="#games-played-search")
        if search_input:
            search_input[0].value = ""
        self._update_game_select("")

    def _add_selected_game(self, game_id: str, game_title: str):
        selected = self._get_selected_games()
        if any(g["id"] == game_id for g in selected):
            return
        selected.append({"id": game_id, "title": game_title})
        self._set_selected_games(selected)
        self._render_selected_games()

    def _remove_selected_game(self, event):
        game_id = event.target.attrs["data-game-id"]
        selected = [g for g in self._get_selected_games() if g["id"] != game_id]
        self._set_selected_games(selected)
        self._render_selected_games()
        search_el = document.get(selector="#games-played-search")
        self._update_game_select(search_el[0].value if search_el else "")

    def _get_selected_games(self):
        """Return list of {id, title} dicts from the hidden input"""
        hidden = document.get(selector="#games-played-data")
        if hidden:
            return json.loads(hidden[0].value or "[]")
        return []

    def _set_selected_games(self, games: list):
        hidden = document.get(selector="#games-played-data")
        if hidden:
            hidden[0].value = json.dumps(games)

    def _render_selected_games(self):
        container = document.get(selector="#games-played-selected")
        if not container:
            return
        selected = self._get_selected_games()
        tags_html = "".join(
            f'<span class="game-night-game-tag">'
            f"{g['title']}"
            f'<button type="button" class="game-night-remove-game" data-game-id="{g["id"]}">×</button>'
            f"</span>"
            for g in selected
        )
        container[0].innerHTML = tags_html
        for btn in document.select(".game-night-remove-game"):
            btn.bind("click", self._remove_selected_game)

    def _populate_from_votes(self, event):
        """Pre-select all games that have votes from the requested-games table"""
        checkboxes = document.select(".requested-game-check:checked")
        if checkboxes:
            for cb in checkboxes:
                game_id = cb.attrs["data-game-id"]
                game_title = cb.attrs["data-game-title"]
                self._add_selected_game(game_id, game_title)
        else:
            for cb in document.select(".requested-game-check"):
                game_id = cb.attrs["data-game-id"]
                game_title = cb.attrs["data-game-title"]
                self._add_selected_game(game_id, game_title)
        self._update_game_select("")
        # The checked state has been consumed by the form — clear it (the only
        # other reset is a full page refresh, which builds a new GameNight).
        self._checked_game_ids.clear()
        for cb in document.select(".requested-game-check"):
            cb.checked = False
        self._sync_select_all()

    def _handle_submit(self, event):
        event.preventDefault()
        message_div = document.get(selector="#game-night-message")

        session_date_el = document.get(selector="#session-date")
        location_el = document.get(selector="#session-location")
        notes_el = document.get(selector="#session-notes")

        if not session_date_el or not session_date_el[0].value:
            if message_div:
                message_div[0].text = "Please select a session date."
                message_div[0].className = "message error"
            return

        payload = {
            "session_date": self._local_input_to_utc_iso(session_date_el[0].value),
            "location": location_el[0].value if location_el else "",
            "games_played": [g["id"] for g in self._get_selected_games()],
            "notes": notes_el[0].value if notes_el else "",
            "attendees": [
                cb.attrs["data-username"]
                for cb in document.select(".session-attendee-check:checked")
            ],
        }
        gid = storage.get("game_group_id", "")
        if gid:
            payload["game_group_id"] = gid

        def on_complete(req):
            if message_div:
                # 201 on create since the response-models change (200 tolerated
                # for rollout safety).
                if req.status in (200, 201):
                    message_div[0].text = "Game night session saved!"
                    message_div[0].className = "message success"
                    # Reset form
                    form = document.get(selector="#game-night-form")
                    if form:
                        form[0].reset()
                    self._hide_log_form()
                    self._load_sessions(page=1)
                    timer.set_timeout(lambda: self._clear_message(message_div[0]), 4000)
                else:
                    message_div[
                        0
                    ].text = f"Failed to save session. Status: {req.status}"
                    message_div[0].className = "message error"

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("POST", f"{BASE_URL}/api/v1/game-night", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.set_header("Content-Type", "application/json")
        req.send(json.dumps(payload))

    def _clear_message(self, el):
        el.text = ""
        el.className = "message"

    # ------------------------------------------------------------------ #
    # Section 3 – Past sessions                                           #
    # ------------------------------------------------------------------ #

    def _load_sessions(self, page: int = 1):
        self._current_page = page
        offset = (page - 1) * self.SESSIONS_PER_PAGE
        container = document.get(selector="#game-night-sessions-list")
        pagination = document.get(selector="#game-night-sessions-pagination")

        if not container:
            return
        container[0].innerHTML = "<p>Loading sessions…</p>"

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                sessions = data.get("sessions", [])
                total = data.get("total", 0)

                if not sessions:
                    container[0].innerHTML = "<p>No play sessions recorded yet.</p>"
                    if pagination:
                        pagination[0].innerHTML = ""
                    return

                html = ""
                for s in sessions:
                    session_date = s.get("session_date", "")
                    if session_date:
                        try:
                            dt = self._utc_string_to_local(session_date)
                            hour12 = int(dt.strftime("%I"))  # 1-12, no leading zero
                            session_date = f"{dt.strftime('%B')} {dt.day}, {dt.year} at {hour12}:{dt.strftime('%M')} {dt.strftime('%p')}"
                        except Exception:  # noqa: BLE001, S110
                            pass
                    location = s.get("location") or "No location specified"
                    notes = s.get("notes") or ""
                    game_details = s.get("games_played_details", [])
                    games_html = (
                        ", ".join(g["title"] for g in game_details)
                        if game_details
                        else "No games recorded"
                    )
                    session_id = s.get("external_id", "")
                    # Backend resolves attendee emails to usernames; the view
                    # shows names only, never emails.
                    attendee_names = s.get("attendee_names") or []
                    attendees_html = ", ".join(attendee_names)

                    is_admin = self.utils.has_authorization(self.current_user, "is_admin")
                    delete_btn = (
                        f'<button type="button" class="game-night-delete-session-btn" '
                        f'data-session-id="{session_id}">Delete</button>'
                        if is_admin
                        else ""
                    )

                    html += f"""
                    <div class="game-night-session-card" data-session-id="{session_id}">
                        <div class="game-night-session-header">
                            <span class="game-night-session-date">{session_date}</span>
                            <span class="game-night-session-location">{location}</span>
                            {delete_btn}
                        </div>
                        <div class="game-night-session-games"><strong>Games:</strong> {games_html}</div>
                        {f'<div class="game-night-session-attendees"><strong>Attendees:</strong> {attendees_html}</div>' if attendees_html else ""}
                        {f'<div class="game-night-session-notes"><strong>Notes:</strong><br>{notes}</div>' if notes else ""}
                    </div>
                    """
                container[0].innerHTML = html

                for btn in document.select(".game-night-delete-session-btn"):
                    btn.bind("click", self._handle_delete_session)

                # Pagination
                if pagination:
                    total_pages = (
                        total + self.SESSIONS_PER_PAGE - 1
                    ) // self.SESSIONS_PER_PAGE
                    self._render_sessions_pagination(total_pages, page, pagination[0])
            else:
                container[
                    0
                ].innerHTML = f"<p>Failed to load sessions. Status: {req.status}</p>"

        # No session_date filter: a session logged with the form's default
        # (next Tuesday 18:00) can be in the future, and hiding it made the
        # save look like it had failed.
        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open(
            "GET",
            f"{BASE_URL}/api/v1/game-night?limit={self.SESSIONS_PER_PAGE}&offset={offset}{self._group_suffix()}",
            True,
        )
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def _handle_delete_session(self, event):
        session_id = event.target.attrs["data-session-id"]

        def on_complete(req):
            if req.status == 200:
                self._load_sessions(self._current_page)
            else:
                container = document.get(selector="#game-night-sessions-list")
                if container:
                    container[0].insertAdjacentHTML(
                        "afterbegin",
                        f'<p style="color:#e74c3c;">Failed to delete session. Status: {req.status}</p>',
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("DELETE", f"{BASE_URL}/api/v1/game-night/{session_id}", True)
        req.set_header(
            "Authorization", f"Bearer {storage.get('auth_token','')}"
        )
        req.send()

    def _render_sessions_pagination(
        self, total_pages: int, current_page: int, container
    ):
        if total_pages <= 1:
            container.innerHTML = ""
            return

        html = '<div class="pagination-controls">'
        if current_page > 1:
            html += f'<button class="page-btn" data-page="{current_page - 1}">‹ Prev</button>'
        for p in range(1, total_pages + 1):
            active = " active" if p == current_page else ""
            html += f'<button class="page-btn{active}" data-page="{p}">{p}</button>'
        if current_page < total_pages:
            html += f'<button class="page-btn" data-page="{current_page + 1}">Next ›</button>'
        html += "</div>"
        container.innerHTML = html

        for btn in container.select(".page-btn"):
            btn.bind("click", self._handle_pagination_click)

    def _handle_pagination_click(self, event):
        event.stopPropagation()
        page = int(event.target.attrs["data-page"])
        self._load_sessions(page)

    # ------------------------------------------------------------------ #
    # Section 4 – Upcoming Session Discussion                             #
    # ------------------------------------------------------------------ #

    def _is_guest(self):
        if not self.current_user or not self.current_user.current_user_info:
            return False
        username = self.current_user.current_user_info.get("username", "")
        return "gamegroupguest" in username.lower()

    def _load_discussion(self):
        list_container = document.get(selector="#game-night-discussion-list")
        form_container = document.get(selector="#game-night-discussion-form")
        if not list_container:
            return

        list_container[0].innerHTML = "<p>Loading comments&hellip;</p>"

        def on_complete(req):
            if req.status == 200:
                data = json.loads(req.text)
                comments = data.get("comments", [])
                self._render_discussion_comments(comments, list_container[0])
            else:
                list_container[0].innerHTML = "<p>Failed to load comments.</p>"
            # Collapsed Post-a-Comment button after loading comments
            # (contributors and above only), mirroring the other forms'
            # show/hide pattern — the form swaps in only on click.
            if form_container:
                if self._has_contributor_or_admin():
                    self._render_discussion_post_button(form_container[0])
                else:
                    form_container[0].innerHTML = (
                        "<p class='discussion-empty'>Only contributors can post in the discussion.</p>"
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("GET", f"{BASE_URL}/api/v1/game-night/discussion{self._group_suffix(sep='?')}", True)
        req.set_header("Authorization", f"Bearer {storage.get('auth_token', '')}")
        req.send()

    def _render_discussion_comments(self, comments, container):
        is_admin = self.utils.has_authorization(self.current_user, "is_admin")
        if not comments:
            container.innerHTML = "<p class='discussion-empty'>No comments yet. Be the first to post!</p>"
            return

        html = '<div class="discussion-comments">'
        for c in comments:
            comment_id = c.get("external_id", "")
            display_name = c.get("display_name", "Anonymous")
            created_at = c.get("created_at", "")
            if created_at:
                try:
                    dt = self._utc_string_to_local(created_at)
                    created_at = f"{dt.strftime('%b')} {dt.day}, {dt.year} {dt.strftime('%H:%M')}"
                except Exception:  # noqa: BLE001, S110
                    pass
            comment_text = c.get("comment_text", "")
            delete_btn = (
                f'<button type="button" class="discussion-delete-btn" data-comment-id="{comment_id}" title="Delete comment">&#x2715;</button>'
                if is_admin
                else ""
            )
            html += (
                f'<div class="discussion-comment" data-comment-id="{comment_id}">'
                f'<div class="discussion-comment-header">'
                f'<span class="discussion-author">{display_name}</span>'
                f'<span class="discussion-timestamp">{created_at}</span>'
                f'{delete_btn}'
                f'</div>'
                f'<div class="discussion-comment-body">{comment_text}</div>'
                f'</div>'
            )
        html += '</div>'
        container.innerHTML = html

        if is_admin:
            for btn in document.select(".discussion-delete-btn"):
                btn.bind("click", self._handle_delete_comment)

    def _render_discussion_post_button(self, container):
        """Collapsed state: a Post a Comment button that swaps in the form."""
        container.innerHTML = (
            '<button type="button" id="discussion-post-btn" class="submit-btn">'
            "Post a Comment</button>"
        )
        btn = document.get(selector="#discussion-post-btn")
        if btn:
            btn[0].bind("click", lambda e: self._show_discussion_form())

    def _show_discussion_form(self):
        container = document.get(selector="#game-night-discussion-form")
        if container:
            self._render_discussion_form(container[0])

    def _hide_discussion_form(self):
        container = document.get(selector="#game-night-discussion-form")
        if container:
            self._render_discussion_post_button(container[0])

    def _render_discussion_form(self, container):
        is_guest = self._is_guest()
        guest_name_field = ""
        if is_guest:
            guest_name_field = """
            <div class="form-group">
                <label for="discussion-contributor-name">Your name (optional):</label>
                <input type="text" id="discussion-contributor-name" maxlength="255"
                       placeholder="Leave blank to post as Anonymous Coward">
            </div>
            """

        form_html = f"""
        <form id="discussion-form">
            {guest_name_field}
            <div class="form-group">
                <label for="discussion-comment-text">Comment:</label>
                <textarea id="discussion-comment-text" rows="3" maxlength="5000"
                          placeholder="What's on your mind for the next game night?"
                          required></textarea>
            </div>
            <div class="form-actions">
                <button type="submit" class="submit-btn">Post Comment</button>
                <button type="button" id="discussion-cancel-btn" class="submit-btn">Cancel</button>
            </div>
        </form>
        <div id="discussion-message" class="message"></div>
        """
        container.innerHTML = form_html

        form = document.get(selector="#discussion-form")
        if form:
            form[0].bind("submit", self._handle_post_comment)
        cancel_btn = document.get(selector="#discussion-cancel-btn")
        if cancel_btn:
            cancel_btn[0].bind("click", lambda e: self._hide_discussion_form())

    def _handle_post_comment(self, event):
        event.preventDefault()
        message_div = document.get(selector="#discussion-message")

        text_el = document.get(selector="#discussion-comment-text")
        if not text_el or not text_el[0].value.strip():
            if message_div:
                message_div[0].text = "Please enter a comment."
                message_div[0].className = "message error"
            return

        payload = {"comment_text": text_el[0].value.strip()}

        gid = storage.get("game_group_id", "")
        if gid:
            payload["game_group_id"] = gid

        if self._is_guest():
            name_el = document.get(selector="#discussion-contributor-name")
            if name_el:
                payload["contributor_name"] = name_el[0].value.strip()

        def on_complete(req):
            # 201 on create since the response-models change (200 tolerated
            # for rollout safety).
            if req.status in (200, 201):
                # Collapse like the log-play form: the form is replaced by
                # the Post a Comment button when the thread reload completes
                # (the posted comment appearing in the list is the feedback).
                self._load_discussion()
            else:
                if message_div:
                    message_div[0].text = f"Failed to post comment. Status: {req.status}"
                    message_div[0].className = "message error"

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("POST", f"{BASE_URL}/api/v1/game-night/discussion", True)
        req.set_header("Authorization", f"Bearer {storage.get('auth_token', '')}")
        req.set_header("Content-Type", "application/json")
        req.send(json.dumps(payload))

    def _handle_delete_comment(self, event):
        comment_id = event.target.attrs["data-comment-id"]

        def on_complete(req):
            if req.status == 200:
                self._load_discussion()
            else:
                list_container = document.get(selector="#game-night-discussion-list")
                if list_container:
                    list_container[0].insertAdjacentHTML(
                        "afterbegin",
                        f'<p style="color:#e74c3c;">Failed to delete comment. Status: {req.status}</p>',
                    )

        req = ajax.Ajax()
        req.bind("complete", on_complete)
        req.open("DELETE", f"{BASE_URL}/api/v1/game-night/discussion/{comment_id}", True)
        req.set_header("Authorization", f"Bearer {storage.get('auth_token', '')}")
        req.send()
