"""Shared scaffolding for the frontend tests: a static page fixture that
mirrors the element ids/selectors in ``frontend/index.html``, plus a
``Harness`` that resets the fake browser singletons per test and drives
clicks/submit/changes and Ajax responses.
"""

import json

from fake_browser import BROWSER, FakeDate, FakeEvent, FakeFile, FakeStorage


class FakeUser:
    """Stand-in for ``CurrentUser`` (only the attributes components read)."""

    def __init__(
        self,
        authorizations=None,
        username="Test User",
        email="tester@example.com",
        logged_in=True,
        info=None,
    ):
        if info is not None:
            self.current_user_info = info
        else:
            self.current_user_info = {
                "username": username,
                "email": email,
                "authorizations": list(authorizations or []),
            }
        self.logged_in = logged_in
        self.update_navigation = None
        self.navigation_calls = 0


class Page:
    """Element skeleton matching what the SPA expects at load time.

    Only the ids/selectors the components query are present — enough for
    ``document[...]`` lookups to find their targets without an index.html.
    """

    STANDARD = """
    <div class="nav">
      <img id="nav-logo" src="logo.png">
      <a href="#login">Login</a>
      <div class="login-container"><span id="login_nav"></span></div>
      <div class="logout-container" style="display:none">
        <button id="logout-btn">Logout</button>
      </div>
      <span id="admin_nav"><a href="#admin">Admin</a></span>
      <span id="games_nav"><a href="#games">Games</a></span>
      <span id="game_night_nav"><a href="#game-night">Game Night</a></span>
      <select id="nav-group-select" style="display:none"></select>
    </div>

    <section id="about" class="content-section"></section>
    <section id="login" class="content-section">
      <div id="login-form">
        <input id="email" type="email">
        <input id="remember-email" type="checkbox">
        <button class="submit-btn">Send Login Link</button>
      </div>
      <div id="pin-login-form" style="display:none">
        <input id="pin-email" type="email">
        <input id="pin-input" type="password">
        <button class="submit-btn">Login with PIN</button>
      </div>
      <button id="tab-magic-link">Magic link</button>
      <button id="tab-pin">PIN</button>
      <div id="login-message" class="message"></div>
      <div id="user-info"></div>
      <div id="guest" style="display:none"></div>
    </section>
    <section id="admin" class="content-section">
      <div id="admin-message" class="message"></div>
      <select id="group-select"></select>
      <button id="new-group-btn">New</button>
      <button id="edit-group-btn">Edit</button>
      <button id="delete-group-btn">Delete</button>
      <div id="group-form-container"></div>
      <div id="users-list-container"></div>
      <div id="add-user-form-container"></div>
      <div id="vote-history-container"></div>
    </section>
    <section id="games" class="content-section">
      <div id="games-grid-container">
        <input id="games-search-input">
        <div id="sort-rows-container"></div>
        <button id="add-sort-btn">Add sort</button>
        <div id="games-pagination-top"></div>
        <div id="games-count-text"></div>
        <div id="games-grid"></div>
        <div id="games-pagination-bottom"></div>
        <div id="games-grid-message" class="message"></div>
      </div>
      <div id="add-game-container" style="display:none">
        <button id="add-game-btn">Add Game</button>
        <div id="add-game-form-container"></div>
      </div>
      <div id="add-game-by-bgg-container" style="display:none">
        <button id="add-game-by-bgg-btn">Add from BGG</button>
        <div id="add-game-by-bgg-form-container"></div>
      </div>
      <div id="csv-upload-container" style="display:none">
        <button id="upload-csv-btn">Upload CSV</button>
        <div id="csv-upload-form-container"></div>
      </div>
      <button id="refresh-game-data-btn">Refresh Game Data</button>
      <input id="refresh-use-cached-info" type="checkbox">
      <div id="refresh-game-data-status" class="message"></div>
      <div id="refresh-game-data-results"></div>
    </section>
    <section id="game-night" class="content-section">
      <div id="game-night-form-panel">
        <button id="log-a-play-btn">Log a play</button>
        <div id="game-night-form-container"></div>
      </div>
      <div id="requested-games-voters"></div>
      <table>
        <thead><tr>
          <th><input type="checkbox" id="requested-games-select-all"></th>
          <th></th><th>Players</th><th>BGG Rating</th><th>Votes</th>
        </tr></thead>
        <tbody id="requested-games-body"></tbody>
      </table>
      <div id="quick-vote-row">
        <select id="quick-vote-select"></select>
        <button id="quick-vote-btn">Vote +/-</button>
      </div>
      <div id="game-night-sessions-list"></div>
      <div id="game-night-sessions-pagination"></div>
      <div id="game-night-discussion-list"></div>
      <div id="game-night-discussion-form"></div>
    </section>
    """

    EMPTY = ""


class Harness:
    """Per-test reset + driving helpers over the fake-browser singletons."""

    def setup(self, page_html=None):
        FakeDate.set_offset(0)
        BROWSER.reset(page_html if page_html is not None else Page.STANDARD)
        self.doc = BROWSER.document
        self.window = BROWSER.window
        self.ajax = BROWSER.ajax
        self.timer = BROWSER.timer
        self.storage = BROWSER.storage

    # -- element access ----------------------------------------------------

    def get(self, selector):
        found = self.doc.select(selector)
        return found[0] if found else None

    def all(self, selector):
        return self.doc.select(selector)

    def text(self, selector):
        element = self.get(selector)
        return None if element is None else element.text

    def value(self, selector):
        element = self.get(selector)
        return None if element is None else element.value

    def style(self, selector, prop="display"):
        element = self.get(selector)
        return None if element is None else getattr(element.style, prop)

    def set_value(self, selector, value):
        self.get(selector).value = value

    def set_checked(self, selector, state=True):
        self.get(selector).checked = state

    # -- events --------------------------------------------------------------

    def fire(self, selector, event="click", target=None, current_target=None):
        """Dispatch ``event`` on the element (or override the event payload)."""
        element = self.get(selector) if isinstance(selector, str) else selector
        if element is None:
            raise AssertionError(f"no element for selector {selector!r}")
        handlers = element.handlers_for(event)
        if not handlers:
            raise AssertionError(f"no {event!r} handler bound on {selector!r}")
        event_obj = FakeEvent(
            target=target if target is not None else element,
            current_target=current_target if current_target is not None else element,
        )
        for handler in handlers:
            handler(event_obj)
        return event_obj

    def click(self, selector):
        return self.fire(selector, "click")

    def submit(self, selector):
        return self.fire(selector, "submit")

    def change(self, selector):
        return self.fire(selector, "change")

    def input(self, selector):
        return self.fire(selector, "input")

    # -- ajax -----------------------------------------------------------------

    def request(self, index=-1):
        return self.ajax.sent[index]

    @property
    def requests(self):
        return self.ajax.sent

    def respond(self, status=200, payload=None, text=None, index=-1):
        """Fire the ``complete`` callbacks of a recorded request."""
        req = self.request(index)
        req.status = status
        req.text = text if text is not None else json.dumps(payload if payload is not None else {})
        req.fire("complete")
        return req

    def network_error(self, index=-1):
        req = self.request(index)
        req.status = 0
        req.text = ""
        req.fire("error")
        return req

    def request_body_json(self, index=-1):
        return json.loads(self.request(index).body)

    # -- misc ------------------------------------------------------------------

    def set_group(self, group_id):
        self.storage["game_group_id"] = group_id

    def set_token(self, token="fake-jwt"):
        self.storage["auth_token"] = token

    def fire_timeouts(self):
        self.timer.fire_timeouts()

    def make_file(self, name, content=b"", content_type="image/png"):
        return FakeFile(name, content, content_type)

    def alerts(self):
        return self.window.alerts

    def window_events(self):
        return self.window.events
