import html
import json

from fastapi.responses import JSONResponse


class EscapingJSONResponse(JSONResponse):
    """JSONResponse that escapes HTML-significant characters in all strings.

    The Brython frontend interpolates API values into f-string HTML
    templates and assigns innerHTML; escaping at the API boundary makes
    that markup inert (&lt;script&gt; renders as text) without touching
    any template.  The database keeps the raw text — escaping happens
    only on the way out.  Where the UI needs the original characters
    (usernames in edit forms, copy-to-clipboard links), it unescapes
    case by case.

    Routes that return Response/FileResponse directly (group logo image,
    CSV export) bypass this class entirely.
    """

    def escape_strings(self, value):
        """Recursively HTML-escape every string in a JSON-serializable value.

        Dict keys are left alone (they are code-controlled); only values — the
        ones that can carry user text — are escaped.  quote=True escapes " and '
        as well, which covers the single-quoted attribute contexts used in the
        generated HTML (e.g. data-favorited-by='...').

        A method (not a module-level function) per the project policy that
        every function is a method on a class (owner rule 2026-12-07).
        """
        if isinstance(value, str):
            return html.escape(value, quote=True)
        if isinstance(value, dict):
            return {k: self.escape_strings(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.escape_strings(v) for v in value]
        return value

    def render(self, content) -> bytes:
        return json.dumps(
            self.escape_strings(content),
            ensure_ascii=False,
            allow_nan=False,
            indent=None,
            separators=(",", ":"),
        ).encode("utf-8")
