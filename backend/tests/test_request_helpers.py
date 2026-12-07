"""Unit tests for RequestHelpers (Decimal coercion, base-URL extraction)."""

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
