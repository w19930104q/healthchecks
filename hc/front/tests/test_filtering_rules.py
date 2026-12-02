from __future__ import annotations

from hc.api.models import Check
from hc.test import BaseTestCase


class FilteringRulesTestCase(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.check = Check.objects.create(project=self.project)

        self.url = f"/checks/{self.check.code}/filtering_rules/"
        self.redirect_url = f"/checks/{self.check.code}/details/"

    def test_it_works(self) -> None:
        payload = {
            "filter_subject": "on",
            "filter_body": "on",
            "filter_http_body": "on",
            "start_kw": "START",
            "success_kw": "SUCCESS",
            "failure_kw": "ERROR",
            "methods": "POST",
            "manual_resume": "1",
            "filter_default_fail": "1",
        }

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data=payload)
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertTrue(self.check.filter_subject)
        self.assertTrue(self.check.filter_body)
        self.assertTrue(self.check.filter_http_body)
        self.assertEqual(self.check.start_kw, "START")
        self.assertEqual(self.check.success_kw, "SUCCESS")
        self.assertEqual(self.check.failure_kw, "ERROR")
        self.assertEqual(self.check.methods, "POST")
        self.assertTrue(self.check.manual_resume)
        self.assertTrue(self.check.filter_default_fail)

    def test_it_clears_methods(self) -> None:
        self.check.methods = "POST"
        self.check.save()

        payload = {"methods": "", "filter_by_subject": "yes"}

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data=payload)
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertEqual(self.check.methods, "")

    def test_it_clears_filtering_fields(self) -> None:
        self.check.filter_subject = True
        self.check.filter_body = True
        self.check.filter_http_body = True
        self.check.filter_default_fail = True
        self.check.start_kw = "START"
        self.check.success_kw = "SUCCESS"
        self.check.failure_kw = "ERROR"
        self.check.save()

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data={"methods": ""})
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertFalse(self.check.filter_subject)
        self.assertFalse(self.check.filter_body)
        self.assertFalse(self.check.filter_http_body)
        self.assertFalse(self.check.filter_default_fail)
        self.assertEqual(self.check.start_kw, "")
        self.assertEqual(self.check.success_kw, "")
        self.assertEqual(self.check.failure_kw, "")

    def test_it_clears_manual_resume_flag(self) -> None:
        self.check.manual_resume = True
        self.check.save()

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data={"filter_by_subject": "no"})
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertFalse(self.check.manual_resume)

    def test_it_requires_rw_access(self) -> None:
        self.bobs_membership.role = "r"
        self.bobs_membership.save()

        payload = {
            "filter_subject": "on",
            "filter_body": "on",
            "success_kw": "SUCCESS",
            "failure_kw": "ERROR",
            "methods": "POST",
            "manual_resume": "1",
        }

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, payload)
        self.assertEqual(r.status_code, 403)

    def test_keyword_match_with_angle_brackets_in_body(self) -> None:
        self.check.filter_http_body = True
        self.check.failure_kw = "ERROR"
        self.check.save()

        body = b"<log>ERROR: something failed</log>"
        url = f"/{self.check.code}"
        self.client.post(url, content_type="text/plain", data=body)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 1)

    def test_keyword_match_markup_body_after_resave(self) -> None:
        self.check.filter_http_body = True
        self.check.failure_kw = "ERROR"
        self.check.save()

        body = b"<log level='ERROR'>something</log>"
        url = f"/{self.check.code}"
        self.client.post(url, content_type="text/plain", data=body)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 1)

        payload = {
            "filter_http_body": "on",
            "failure_kw": "ERROR",
        }
        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data=payload)
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertTrue(self.check.filter_http_body)
        self.assertEqual(self.check.failure_kw, "ERROR")

        body2 = b"<log level='ERROR'>another failure</log>"
        self.client.post(url, content_type="text/plain", data=body2)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 2)

    def test_normal_text_keyword_consistent_after_resave(self) -> None:
        self.check.filter_http_body = True
        self.check.failure_kw = "TIMEOUT"
        self.check.save()

        body = b"Connection TIMEOUT on port 443"
        url = f"/{self.check.code}"
        self.client.post(url, content_type="text/plain", data=body)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 1)

        payload = {
            "filter_http_body": "on",
            "failure_kw": "TIMEOUT",
        }
        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, data=payload)
        self.assertRedirects(r, self.redirect_url)

        self.check.refresh_from_db()
        self.assertEqual(self.check.failure_kw, "TIMEOUT")

        body2 = b"Another TIMEOUT occurred"
        self.client.post(url, content_type="text/plain", data=body2)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 2)

    def test_failure_replay_with_markup_body(self) -> None:
        self.check.filter_http_body = True
        self.check.failure_kw = "CRITICAL"
        self.check.save()

        body = b"<log>CRITICAL: disk full</log>"
        url = f"/{self.check.code}/fail"
        self.client.post(url, content_type="text/plain", data=body)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 1)

        self.client.login(username="alice@example.org", password="password")

        r = self.client.get(f"/checks/{self.check.code}/pings/1/")
        self.assertContains(r, "CRITICAL: disk full", status_code=200)
        self.assertContains(r, "&lt;log&gt;")

        body_url = f"/checks/{self.check.code}/pings/1/body/"
        r2 = self.client.get(body_url)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.content, body)

        payload = {
            "filter_http_body": "on",
            "failure_kw": "CRITICAL",
        }
        r3 = self.client.post(self.url, data=payload)
        self.assertRedirects(r3, self.redirect_url)

        self.check.refresh_from_db()
        self.assertEqual(self.check.failure_kw, "CRITICAL")

        body2 = b"<log>CRITICAL: memory exhausted</log>"
        r4 = self.client.post(url, content_type="text/plain", data=body2)
        self.assertEqual(r4.status_code, 200)
        self.assertEqual(Ping.objects.filter(owner=self.check, kind="fail").count(), 2)
