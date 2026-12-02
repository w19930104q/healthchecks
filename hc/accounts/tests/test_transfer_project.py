from __future__ import annotations

from datetime import timedelta as td
from urllib.parse import quote_plus

from django.conf import settings
from django.core.signing import base64_hmac
from django.core import mail
from django.utils.timezone import now

from hc.accounts.models import Member
from hc.api.models import Check
from hc.lib.badges import get_badge_url
from hc.test import BaseTestCase


class TransferProjectTestCase(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()

        Check.objects.create(project=self.project)

        self.url = f"/projects/{self.project.code}/settings/"

    def test_transfer_project_works(self) -> None:
        self.client.login(username="alice@example.org", password="password")

        form = {"transfer_project": "1", "email": "bob@example.org"}
        r = self.client.post(self.url, form)
        self.assertContains(r, "Transfer initiated!")

        self.bobs_membership.refresh_from_db()
        self.assertIsNotNone(self.bobs_membership.transfer_request_date)

        # Bob should receive an email notification
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        quoted_settings_url = quote_plus(self.url)
        self.assertTrue(f"/?next={quoted_settings_url}" in body)

    def test_it_mangles_project_name_in_transfer_email(self) -> None:
        self.project.name = "https://example.org"
        self.project.save()

        self.client.login(username="alice@example.org", password="password")

        form = {"transfer_project": "1", "email": "bob@example.org"}
        self.client.post(self.url, form)
        self.assertEmailContainsHtml("<span>.</span>")
        self.assertEmailContainsHtml("<span>://</span>")

    def test_transfer_project_checks_ownership(self) -> None:
        self.client.login(username="bob@example.org", password="password")

        form = {"transfer_project": "1", "email": "bob@example.org"}
        r = self.client.post(self.url, form)
        self.assertEqual(r.status_code, 403)

    def test_transfer_project_checks_membership(self) -> None:
        self.client.login(username="alice@example.org", password="password")

        form = {"transfer_project": "1", "email": "charlie@example.org"}
        r = self.client.post(self.url, form)
        self.assertEqual(r.status_code, 400)

    def test_cancel_works(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, {"cancel_transfer": "1"})
        self.assertContains(r, "Transfer cancelled!")

        self.bobs_membership.refresh_from_db()
        self.assertIsNone(self.bobs_membership.transfer_request_date)

    def test_cancel_checks_ownership(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"cancel_transfer": "1"})
        self.assertEqual(r.status_code, 403)

        self.bobs_membership.refresh_from_db()
        self.assertIsNotNone(self.bobs_membership.transfer_request_date)

    def test_it_shows_transfer_request(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.get(self.url)
        self.assertContains(r, "would like to transfer")
        self.assertNotContains(r, "upgrade your account first")

    def test_it_shows_transfer_request_with_limit_notice(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.bobs_profile.check_limit = 0
        self.bobs_profile.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.get(self.url)
        self.assertContains(r, "upgrade your account first")

    def test_accept_works(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"accept_transfer": "1"})
        self.assertContains(r, "You are now the owner of this project!")

        self.project.refresh_from_db()
        # Bob should now be the owner
        self.assertEqual(self.project.owner, self.bob)

        # Alice, the previous owner, should now be a member
        m = Member.objects.get(project=self.project, user=self.alice)
        self.assertEqual(m.role, Member.Role.REGULAR)

    def test_accept_requires_a_transfer_request(self) -> None:
        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"accept_transfer": "1"})
        self.assertEqual(r.status_code, 403)

        self.project.refresh_from_db()
        # Alice should still be the owner
        self.assertEqual(self.project.owner, self.alice)

    def test_only_the_proposed_owner_can_accept(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, {"accept_transfer": "1"})
        self.assertEqual(r.status_code, 403)

    def test_it_checks_limits(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.bobs_profile.check_limit = 0
        self.bobs_profile.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"accept_transfer": "1"})
        self.assertEqual(r.status_code, 400)

    def test_reject_works(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"reject_transfer": "1"})
        self.assertEqual(r.status_code, 200)

        self.project.refresh_from_db()
        # Alice should still be the owner
        self.assertEqual(self.project.owner, self.alice)

        # The transfer_request_date should be cleared out
        self.bobs_membership.refresh_from_db()
        self.assertIsNone(self.bobs_membership.transfer_request_date)

    def test_only_the_proposed_owner_can_reject(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="alice@example.org", password="password")
        r = self.client.post(self.url, {"reject_transfer": "1"})
        self.assertEqual(r.status_code, 403)

    def test_readonly_user_can_accept(self) -> None:
        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.role = "r"
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.project.refresh_from_db()
        # Bob should now be the owner
        self.assertEqual(self.project.owner, self.bob)

        # Alice, the previous owner, should now be a *regular* member
        m = Member.objects.get(user=self.alice, project=self.project)
        self.assertEqual(m.role, "w")

    def _setup_transfer_scenario(self) -> None:
        self.check = Check.objects.create(project=self.project, name="Test Check", tags="foo")
        self.check.timeout = td(seconds=3600)
        self.check.grace = td(seconds=900)
        self.check.save()

        self.charlies_membership = Member.objects.create(
            user=self.charlie, project=self.project, role=Member.Role.READONLY
        )

        self.checks_url = f"/projects/{self.project.code}/checks/"
        self.badges_url = f"/projects/{self.project.code}/badges/"

    def _badge_sig(self, tag: str) -> str:
        raw = base64_hmac(
            str(self.project.badge_key), tag, settings.SECRET_KEY, algorithm="sha1"
        )
        return raw[:8]

    def test_pre_transfer_old_owner_sees_overview_and_badge(self) -> None:
        self._setup_transfer_scenario()
        self.client.login(username="alice@example.org", password="password")

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.project.badge_key)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_pre_transfer_new_owner_to_be_sees_overview_and_badge(self) -> None:
        self._setup_transfer_scenario()
        self.client.login(username="bob@example.org", password="password")

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_readonly_member_sees_overview_and_badge_pre_transfer(self) -> None:
        self._setup_transfer_scenario()
        self.client.login(username="charlie@example.org", password="password")

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_transfer_request_state_between_initiate_and_accept(self) -> None:
        self._setup_transfer_scenario()

        self.client.login(username="alice@example.org", password="password")
        form = {"transfer_project": "1", "email": "bob@example.org"}
        r = self.client.post(self.url, form)
        self.assertContains(r, "Transfer initiated!")

        self.bobs_membership.refresh_from_db()
        self.assertIsNotNone(self.bobs_membership.transfer_request_date)

        self.client.logout()
        self.client.login(username="bob@example.org", password="password")
        r = self.client.get(self.url)
        self.assertContains(r, "would like to transfer")

        self.client.logout()
        self.client.login(username="charlie@example.org", password="password")
        r = self.client.get(self.url)
        self.assertNotContains(r, "would like to transfer")

    def test_post_transfer_new_owner_sees_overview_and_badge(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        r = self.client.post(self.url, {"accept_transfer": "1"})
        self.assertContains(r, "You are now the owner of this project!")

        self.project.refresh_from_db()
        self.assertEqual(self.project.owner, self.bob)

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_post_transfer_old_owner_now_member_sees_overview_and_badge(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.client.logout()
        self.client.login(username="alice@example.org", password="password")

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_post_transfer_readonly_member_sees_overview_and_badge(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.client.logout()
        self.client.login(username="charlie@example.org", password="password")

        r = self.client.get(self.checks_url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Test Check")

        r = self.client.get(self.badges_url)
        self.assertEqual(r.status_code, 200)

        sig = self._badge_sig("foo")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/foo.json"
        doc = self.client.get(badge_url).json()
        self.assertEqual(doc["status"], "up")

    def test_post_transfer_master_badge_still_works(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        sig = self._badge_sig("*")
        badge_url = f"/badge/{self.project.badge_key}/{sig}-2/*.json"
        doc = self.client.get(badge_url).json()
        self.assertIn("status", doc)

    def test_post_transfer_project_owner_identity_is_correct(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.project.refresh_from_db()
        self.assertEqual(self.project.owner_id, self.bob.id)

        self.client.logout()
        self.client.login(username="alice@example.org", password="password")
        r = self.client.get(self.url)
        self.assertNotContains(r, "Transfer Ownership")

    def test_post_transfer_transfer_request_date_is_cleared(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.bobs_membership.refresh_from_db()
        self.assertIsNone(self.bobs_membership.transfer_request_date)

        alice_membership = Member.objects.get(user=self.alice, project=self.project)
        self.assertIsNone(alice_membership.transfer_request_date)

    def test_post_transfer_old_owner_has_rw_not_owner(self) -> None:
        self._setup_transfer_scenario()

        self.bobs_membership.transfer_request_date = now()
        self.bobs_membership.save()

        self.client.login(username="bob@example.org", password="password")
        self.client.post(self.url, {"accept_transfer": "1"})

        self.project.refresh_from_db()
        self.assertNotEqual(self.project.owner, self.alice)

        m = Member.objects.get(user=self.alice, project=self.project)
        self.assertEqual(m.role, Member.Role.REGULAR)
        self.assertTrue(m.is_rw)
