"""Shared helpers used across frontend modules.

Public module-level functions (not bound to a class) are deliberate here:
they take no state (or only the object passed in) and are used by more than
one module — the same convention the backend accepts for ``extract_base_url``.
"""

from browser import document, timer
from browser.local_storage import storage


def rulespal_url(title):
    """Build a rulespal.com rulebook URL from a game title.

    The slug is the lowercased title with runs of non-alphanumeric characters
    collapsed into single hyphens, e.g. "The Quest for El Dorado" becomes
    https://www.rulespal.com/the-quest-for-el-dorado/rulebook
    """
    slug_chars = []
    for ch in str(title).lower():
        slug_chars.append(ch if ch.isalnum() else "-")
    slug = "".join(slug_chars)
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")
    if not slug:
        return ""
    return f"https://www.rulespal.com/{slug}/rulebook"


def show_inline_notification(element_id, message, message_type="success", duration=4000):
    """Display an inline notification in the message div with *element_id*.

    The div is styled ``message <message_type>`` and reset after *duration*
    milliseconds.  Silently does nothing when the div is absent (each page
    only carries its own message div).
    """
    message_div = document[element_id]
    if not message_div:
        return

    message_div.text = message
    message_div.className = f"message {message_type}"

    def hide_message():
        message_div.text = ""
        message_div.className = "message"

    timer.set_timeout(hide_message, duration)


def authorizations_of(current_user):
    """Flat cross-group authorization list for *current_user* ([] if logged out)."""
    if not current_user or not current_user.current_user_info:
        return []
    return current_user.current_user_info.get("authorizations", [])


def has_authorization(current_user, permission):
    """Whether *current_user* carries *permission* (safe when logged out)."""
    return permission in authorizations_of(current_user)


def group_suffix(sep="&"):
    """Query-string suffix scoping a request to the nav-selected game group
    (persisted in localStorage by the nav group switcher).  Empty string when
    no group is selected; *sep* must be ``?`` for the first query param and
    ``&`` for later ones."""
    gid = storage.get("game_group_id", "")
    return f"{sep}game_group_id={gid}" if gid else ""
