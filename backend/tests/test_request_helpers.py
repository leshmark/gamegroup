"""Unit tests for RequestHelpers (Decimal coercion, email-field stripping,
base-URL extraction)."""

from decimal import Decimal

from starlette.requests import Request

from routers.request_helpers import RequestHelpers


class TestRowsDecimalsToFloat:
    def setup_method(self):
        self.helpers = RequestHelpers()

    def test_decimal_becomes_float(self):
        rows = [{"title": "Cat Cafe", "bgg_rating": Decimal("5.4"), "plays": 3}]
        out = self.helpers.rows_decimals_to_float(rows)
        assert out[0]["bgg_rating"] == 5.4
        assert isinstance(out[0]["bgg_rating"], float)
        assert out[0]["plays"] == 3

    def test_returns_copy_and_leaves_original(self):
        rows = [{"bgg_rating": Decimal("8.1")}]
        out = self.helpers.rows_decimals_to_float(rows)
        assert isinstance(rows[0]["bgg_rating"], Decimal)
        assert isinstance(out[0]["bgg_rating"], float)

    def test_non_decimal_rows_pass_through(self):
        rows = [{"title": "X", "tags": ["a"], "image": None}]
        assert self.helpers.rows_decimals_to_float(rows) == rows


class TestStripEmailFields:
    def setup_method(self):
        self.helpers = RequestHelpers()

    def test_default_field_set_is_stripped(self):
        rows = [
            {
                "external_id": "g-1",
                "owner": "Owner User",
                "owner_email": "o@example.com",
                "contributor_email": "c@example.com",
            }
        ]
        out = self.helpers.strip_email_fields(rows)
        assert out == [{"external_id": "g-1", "owner": "Owner User"}]

    def test_explicit_fields(self):
        rows = [{"attendees": ["a@example.com"], "logged_by": "b@example.com", "location": "Hall"}]
        out = self.helpers.strip_email_fields(rows, fields=("attendees", "logged_by"))
        assert out == [{"location": "Hall"}]

    def test_returns_copy_and_leaves_original(self):
        # The route still needs the emails for its own server-side joins, so
        # stripping must not mutate the rows it read.
        rows = [{"owner_email": "o@example.com"}]
        out = self.helpers.strip_email_fields(rows)
        assert rows[0]["owner_email"] == "o@example.com"
        assert "owner_email" not in out[0]

    def test_absent_fields_are_noops(self):
        rows = [{"title": "Cat Cafe"}]
        assert self.helpers.strip_email_fields(rows) == [{"title": "Cat Cafe"}]


class TestExtractBaseUrl:
    @staticmethod
    def _request(headers=None, scheme="https", hostname="gamegroup.example"):
        raw_headers = [
            (k.lower().encode("ascii"), v.encode("ascii"))
            for k, v in (headers or {}).items()
        ]
        raw_headers.append((b"host", hostname.encode("ascii")))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "path": "/api/v1/auth/action/request-link",
            "raw_path": b"/api/v1/auth/action/request-link",
            "query_string": b"",
            "root_path": "",
            "scheme": scheme,
            "server": (hostname, 443),
            "client": ("10.0.0.1", 54321),
            "headers": raw_headers,
        }
        return Request(scope)

    def setup_method(self):
        self.helpers = RequestHelpers()

    def test_no_forwarded_headers_uses_request_url(self):
        request = self._request(hostname="gamegroup.example", scheme="https")
        assert self.helpers.extract_base_url(request) == "https://gamegroup.example"

    def test_forwarded_host_and_proto_win(self):
        request = self._request(
            headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "gamegroup.marklesh.com",
            }
        )
        assert self.helpers.extract_base_url(request) == "https://gamegroup.marklesh.com"

    def test_forwarded_localhost_falls_back_to_request_host_with_port(self):
        # dev shape: nginx forwards Host: localhost and the public port.
        request = self._request(
            hostname="localhost",
            scheme="http",
            headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "localhost",
                "x-forwarded-port": "8444",
            },
        )
        assert self.helpers.extract_base_url(request) == "https://localhost:8444"
