"""Offline checks: no public leakage, wrong-site counter or fake success."""
import datetime as dt
import os
import unittest
from unittest.mock import patch

from scripts.yandex_analytics_collect import (
    AnalyticsError, GITHUB_API, PRIVATE_REPO, SITE,
    canonical_host, collect, date_window, ensure_private_repo,
    main, parse_metrika_report, pick_metrika_counter, request_json,
    save_private_json, choose_webmaster_host, build_daily_archive, owner_filter_status, metrika_stats, extend_daily_archive, read_private_snapshot,
)


class YandexCollectorSafetyTests(unittest.TestCase):
    def test_dates_are_yekaterinburg_and_do_not_include_incomplete_today(self):
        # 18:15 UTC is 23:15 in Ust-Katav.
        thirty, seven, end = date_window(dt.datetime(2026, 11, 7, 18, 15, tzinfo=dt.timezone.utc))
        self.assertEqual((thirty, seven, end), ("2026-10-08", "2026-10-31", "2026-11-06"))

    def test_domain_matching_requires_exact_host(self):
        self.assertEqual(canonical_host("https://iipike.ru/articles/a"), SITE)
        self.assertEqual(canonical_host("iipike.ru"), SITE)
        self.assertNotEqual(canonical_host("not-iipike.ru"), SITE)
        self.assertNotEqual(canonical_host("iipike.ru.attacker.net"), SITE)

    def test_counter_never_pulls_other_yandex_properties(self):
        counters = {"counters": [
            {"id": 12, "status": "Active", "site2": {"site": "not-iipike.ru"}},
            {"id": 13, "status": "Active", "site2": {"site": "https://iipike.ru/"}}]}
        self.assertEqual(pick_metrika_counter(counters), "13")
        with self.assertRaisesRegex(AnalyticsError, "exactly one"):
            pick_metrika_counter(counters, "12")
        with self.assertRaisesRegex(AnalyticsError, "exactly one"):
            pick_metrika_counter({"counters": counters["counters"] * 2})

    def test_webmaster_requires_verified_host(self):
        data = {"hosts": [
            {"host_id": "http:wrong.ru:80", "ascii_host_url": "https://wrong.ru", "verified": True},
            {"host_id": "https:iipike.ru:443", "ascii_host_url": "https://iipike.ru/", "verified": True},
            {"host_id": "http:iipike.ru:80", "ascii_host_url": "http://iipike.ru/", "verified": False},
        ]}
        self.assertEqual(choose_webmaster_host(data), "https:iipike.ru:443")
        with self.assertRaisesRegex(AnalyticsError, "VERIFIED"):
            choose_webmaster_host({"hosts": data["hosts"][:1]})

    @patch("scripts.yandex_analytics_collect.request_json")
    def test_private_destination_is_mandatory(self, getter):
        for response in (
            {"full_name": PRIVATE_REPO, "private": False},
            {"full_name": "AfterDark1000/kot-bayun-wp", "private": True},
            {"full_name": PRIVATE_REPO, "private": True, "archived": True},
        ):
            getter.return_value = response
            with self.assertRaises(AnalyticsError):
                ensure_private_repo("opaque")
        getter.return_value = {"full_name": PRIVATE_REPO, "private": True}
        ensure_private_repo("opaque")
        self.assertEqual(getter.call_args.args[:2], (GITHUB_API, "/repos/" + PRIVATE_REPO))

    def test_unexpected_api_hosts_are_rejected_before_sending_token(self):
        with self.assertRaisesRegex(AnalyticsError, "Unexpected"):
            request_json("https://untrusted.example", "/steal", "very-secret-token")

    def test_webmaster_http_error_exposes_only_machine_code(self):
        import io
        import urllib.error
        from scripts.yandex_analytics_collect import WEBMASTER_API

        private_token = "SECRET_BEARER_VALUE"
        response = b'{"error_code":"INVALID_USER_ID","error_message":"account 123, secret TOKEN"}'
        error = urllib.error.HTTPError(
            WEBMASTER_API + "/v4/user/123/hosts", 403, "Forbidden", {},
            io.BytesIO(response))
        with patch("scripts.yandex_analytics_collect.urllib.request.urlopen",
                   side_effect=error):
            with self.assertRaisesRegex(AnalyticsError, "Webmaster: HTTP 403 \\(INVALID_USER_ID\\)") as caught:
                request_json(WEBMASTER_API, "/v4/user/123/hosts", private_token)
        message = str(caught.exception)
        self.assertNotIn("123", message)
        self.assertNotIn("TOKEN", message)
        self.assertNotIn(private_token, message)

    def test_webmaster_disallows_untrusted_error_details(self):
        import io
        import urllib.error
        from scripts.yandex_analytics_collect import WEBMASTER_API

        error = urllib.error.HTTPError(
            WEBMASTER_API + "/v4/user/123/hosts", 403, "Forbidden", {},
            io.BytesIO(b'{"error_code":"token_secret123</script>","error_message":"secret"}'))
        with patch("scripts.yandex_analytics_collect.urllib.request.urlopen",
                   side_effect=error):
            with self.assertRaises(AnalyticsError) as caught:
                request_json(WEBMASTER_API, "/v4/user/123/hosts", "not-shared")
        self.assertEqual(str(caught.exception), "Webmaster: HTTP 403")

    def test_report_does_not_invent_values_when_missing(self):
        with self.assertRaisesRegex(AnalyticsError, "missing totals"):
            parse_metrika_report({"data": []}, 10)

    @patch("scripts.yandex_analytics_collect.save_private_json")
    def test_output_path_restricted(self, unused):
        with self.assertRaisesRegex(AnalyticsError, "Unexpected statistics path"):
            save_private_json("opaque", "../../public-stats.json", {"visitors": 100})

    def test_missing_tokens_give_explicit_status_not_zero(self):
        with patch("scripts.yandex_analytics_collect.metrika_stats",
                   side_effect=AnalyticsError("HTTP 403")):
            report = collect(dt.datetime(2026, 11, 7, tzinfo=dt.timezone.utc),
                             "secret", "")
        self.assertEqual(report["metrika"]["status"], "error")
        self.assertEqual(report["webmaster"]["status"], "missing_credentials")
        self.assertNotIn("visits", report["webmaster"])

    @patch("scripts.yandex_analytics_collect.ensure_private_repo")
    @patch("scripts.yandex_analytics_collect.save_private_json")
    def test_missing_secrets_exit_without_request_or_storage(self, writer, checker):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(main(), 0)
        checker.assert_not_called()
        writer.assert_not_called()

    def test_owner_filter_reports_only_active_exclusion(self):
        active = {"attr": "uniq_id", "type": "me", "action": "exclude", "status": "active", "value": "private"}
        self.assertEqual(owner_filter_status([active]), "active")
        self.assertEqual(owner_filter_status([{**active, "status": "disabled"}]), "inactive")
        self.assertEqual(owner_filter_status([]), "inactive")
        self.assertEqual(owner_filter_status(None), "unknown")

    def test_archive_overlapping_windows_choose_latest_observed_row(self):
        def snap(generated, start, end, rows):
            return {"site": SITE, "timezone": "Asia/Yekaterinburg", "generated_at_utc": generated,
                    "last_30_days_from": start, "through_complete_day": end,
                    "metrika": {"status": "ok", "visits_by_day": {"sampled": False, "rows": rows}}}
        old = snap("2026-12-10", "2026-11-10", "2026-12-09",
                   [{"value": "2026-12-08", "metrics": [4, 2, 6]}])
        new = snap("2026-12-11", "2026-11-11", "2026-12-10",
                   [{"value": "2026-12-08", "metrics": [5, 3, 8]}, {"value": "2026-12-10", "metrics": [1, 1, 1]}])
        archive = build_daily_archive([new, old], "2026-12-10")
        self.assertEqual(archive["start"], "2026-11-10")
        self.assertEqual([r["value"] for r in archive["rows"]], ["2026-12-08", "2026-12-10"])
        self.assertEqual(archive["rows"][0]["metrics"], [5, 3, 8])
        current = {**new, "metrika": {**new["metrika"], "daily_archive": archive}}
        self.assertEqual(build_daily_archive([current], "2026-12-10"), archive)

    @patch("scripts.yandex_analytics_collect.request_json")
    def test_optional_api_failures_do_not_break_core(self, getter):
        def response(base, path, token, params=None):
            if path == "/management/v1/counters":
                return {"counters": [{"id": 13, "site": SITE, "status": "Active"}]}
            if path.endswith("/filters") or params.get("dimensions") == "ym:s:searchEngineRoot":
                raise AnalyticsError("optional endpoint unavailable")
            return {"totals": [1, 1, 1], "data": []}
        getter.side_effect = response
        v = metrika_stats("opaque", "2026-11-11", "2026-12-04", "2026-12-10")
        self.assertEqual(v["status"], "ok")
        self.assertEqual(v["search_engines"], {"status": "error"})
        self.assertEqual(v["owner_filter"], "unknown")
        search = [call.args[3] for call in getter.call_args_list if len(call.args) == 4 and call.args[3].get("dimensions") == "ym:s:searchEngineRoot"]
        self.assertEqual(search[0]["filters"], "ym:s:trafficSource=='organic'")

    @patch("scripts.yandex_analytics_collect.request_json")
    def test_archive_reader_rejects_wrong_path_and_loads_fixed_snapshot(self, getter):
        import base64, json
        path = "reports/2026-12-10.json"
        getter.return_value = {"type": "file", "path": path, "encoding": "base64",
                               "content": base64.b64encode(json.dumps({"site": SITE}).encode()).decode()}
        self.assertEqual(read_private_snapshot("opaque", path), {"site": SITE})
        with self.assertRaises(AnalyticsError):
            read_private_snapshot("opaque", "other.json")

    @patch("scripts.yandex_analytics_collect.read_private_snapshot")
    @patch("scripts.yandex_analytics_collect.request_json")
    def test_daily_archive_bootstraps_private_snapshots_then_reuses_latest(self, getter, reader):
        def snap(day):
            return {"site": SITE, "timezone": "Asia/Yekaterinburg", "generated_at_utc": day+"T00:00:00Z",
                    "through_complete_day": day, "last_30_days_from": "2026-11-10",
                    "metrika": {"status": "ok", "visits_by_day": {"sampled": False, "rows": [{"value": day, "metrics": [1,1,1]}]}}}
        old, latest, fresh = snap("2026-11-30"), snap("2026-12-09"), snap("2026-12-10")
        getter.return_value = [{"type": "file", "path": "reports/2026-11-30.json"}]
        reader.side_effect = [latest, old]
        extend_daily_archive("opaque", fresh)
        self.assertEqual(len(fresh["metrika"]["daily_archive"]["rows"]), 3)
        getter.reset_mock()
        reader.side_effect = None
        reader.return_value = fresh
        next_snapshot = snap("2026-12-11")
        extend_daily_archive("opaque", next_snapshot)
        getter.assert_not_called()
        self.assertEqual(len(next_snapshot["metrika"]["daily_archive"]["rows"]), 4)


if __name__ == "__main__":
    unittest.main()
