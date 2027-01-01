"""Tests for the BGG scraper's fetch-fallback policy (owner directive
2026-12-31): FlareSolverr is the supported path; the direct-fetch and Wayback
rescues exist only behind default-off feature flags."""

import pytest

from routers.game.bgg_scraper import BGGScraper
from curl_cffi import requests


class TestFallbackFlags:
    def setup_method(self):
        self.scraper = BGGScraper()
        self.scraper._flaresolverr_enabled = True
        self.scraper._flaresolverr_url = "http://flaresolverr.invalid:8191/v1"

    def _fail_flaresolverr(self):
        self.scraper._fetch_via_flaresolverr = lambda url: None

    def _explode_webarchive(self):
        def boom(url):
            raise AssertionError("Wayback rescue must not run when the flag is off")

        self.scraper._get_game_data_webarchive = boom

    def test_defaults_are_off(self, monkeypatch):
        monkeypatch.delenv("FEATURE_BGG_DIRECT_FETCH", raising=False)
        monkeypatch.delenv("FEATURE_BGG_WAYBACK_FALLBACK", raising=False)
        from feature_flags import FeatureFlags

        assert FeatureFlags.bgg_direct_fetch_enabled() is False
        assert FeatureFlags.bgg_wayback_fallback_enabled() is False

    def test_failing_solver_without_flags_returns_none_not_500(self, monkeypatch):
        # FlareSolverr fails; both flags off -> clean None (route answers 404),
        # no direct fetch, no Wayback — and crucially no TypeError/500 class.
        monkeypatch.delenv("FEATURE_BGG_DIRECT_FETCH", raising=False)
        monkeypatch.delenv("FEATURE_BGG_WAYBACK_FALLBACK", raising=False)
        self._fail_flaresolverr()
        self._explode_webarchive()
        assert self.scraper.get_game_data("https://boardgamegeek.com/boardgame/215521") is None

    def test_direct_fetch_flag_restores_fallback(self, monkeypatch):
        monkeypatch.setenv("FEATURE_BGG_DIRECT_FETCH", "true")
        self._fail_flaresolverr()
        calls = []

        class Resp:
            status_code = 200
            text = "<html>nope</html>"

            def raise_for_status(self):
                return None

        def fake_get(url, timeout=None):
            calls.append(url)
            return Resp()

        self.scraper._session.get = fake_get
        html = self.scraper._fetch_web_page("https://boardgamegeek.com/boardgame/215521")
        assert html == "<html>nope</html>" and calls == ["https://boardgamegeek.com/boardgame/215521"]

    def test_wayback_flag_routes_to_rescue(self, monkeypatch):
        monkeypatch.delenv("FEATURE_BGG_DIRECT_FETCH", raising=False)
        monkeypatch.setenv("FEATURE_BGG_WAYBACK_FALLBACK", "yes")
        self._fail_flaresolverr()
        seen = []

        def fake_webarchive(url):
            seen.append(url)
            return {"item": {"id": 1, "name": "X"}}

        self.scraper._get_game_data_webarchive = fake_webarchive
        data = self.scraper.get_game_data("https://boardgamegeek.com/boardgame/215521")
        assert data == {"item": {"id": 1, "name": "X"}}
        assert seen == ["https://boardgamegeek.com/boardgame/215521"]
