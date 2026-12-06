"""Shared pure helpers used across frontend modules.

Public module-level functions (not bound to a class) are deliberate here:
they take no state and are used by more than one module — the same
convention the backend accepts for ``extract_base_url``.
"""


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
