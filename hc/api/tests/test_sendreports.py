from __future__ import annotations

from datetime import date, datetime, timezone
from datetime import timedelta as td
from unittest.mock import Mock, patch

import time_machine
from django.core import mail
from django.utils.timezone import now

from hc.api.management.commands.sendreports import Command
from hc.api.models import Check, Flip
from hc.test import BaseTestCase

CURRENT_TIME = datetime(2020, 1, 13, 2, tzinfo=timezone.utc)
MOCK_SLEEP = Mock()


@time_machine.travel(CURRENT_TIME)
@patch("hc.api.management.commands.sendreports.time.sleep", MOCK_SLEEP)
class SendReportsTestCase(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()

        # Make alice eligible for a monthly report:
        self.profile.next_report_date = CURRENT_TIME - td(hours=1)
        # and for a nag
        self.profile.nag_period = td(hours=1)
        self.profile.next_nag_date = CURRENT_TIME - td(seconds=10)
        self.profile.save()

        # Disable bob's and charlie's monthly reports so they don't interfere
        self.bobs_profile.reports = "off"
        self.bobs_profile.save()

        self.charlies_profile.reports = "off"
        self.charlies_profile.save()

        # And it needs at least one check that has been pinged.
        self.check = Check(project=self.project, last_ping=now())
        self.check.created = datetime(2019, 10, 1, tzinfo=timezone.utc)
        self.check.name = "Foo"
        self.check.status = "down"
        self.check.save()

        self.flip = Flip(owner=self.check)
        self.flip.created = datetime(2019, 12, 31, 23, tzinfo=timezone.utc)
        self.flip.old_status = "new"
        self.flip.new_status = "down"
        self.flip.save()

    def test_it_sends_monthly_report(self) -> None:
        stdout = Mock()
        cmd = Command(stdout=stdout)
        found = cmd.handle_one_report()
        self.assertTrue(found)

        self.profile.refresh_from_db()
        assert self.profile.next_report_date
        self.assertEqual(self.profile.next_report_date.date(), date(2020, 2, 1))
        self.assertEqual(self.profile.next_report_date.day, 1)
        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]
        self.assertEqual(email.subject, "Monthly Report")

        stdout.write.assert_called_with("Sent monthly report to alice@example.org\n")

    def test_it_sends_weekly_report(self) -> None:
        self.profile.reports = "weekly"
        self.profile.save()

        stdout = Mock()
        Command(stdout=stdout).handle_one_report()

        email = mail.outbox[0]
        self.assertEqual(email.subject, "Weekly Report")

        stdout.write.assert_called_with("Sent weekly report to alice@example.org\n")

    def test_it_obeys_next_report_date(self) -> None:
        self.profile.next_report_date = CURRENT_TIME + td(days=1)
        self.profile.save()

        found = Command().handle_one_report()
        self.assertFalse(found)

    def test_it_fills_blank_next_monthly_report_date(self) -> None:
        self.profile.next_report_date = None
        self.profile.save()

        found = Command().handle_one_report()
        self.assertTrue(found)

        self.profile.refresh_from_db()
        assert self.profile.next_report_date
        self.assertEqual(self.profile.next_report_date.date(), date(2020, 2, 1))
        self.assertEqual(len(mail.outbox), 0)

    def test_it_fills_blank_next_weekly_report_date(self) -> None:
        self.profile.reports = "weekly"
        self.profile.next_report_date = None
        self.profile.save()

        found = Command().handle_one_report()
        self.assertTrue(found)

        self.profile.refresh_from_db()
        assert self.profile.next_report_date
        self.assertEqual(self.profile.next_report_date.date(), date(2020, 1, 20))
        self.assertEqual(len(mail.outbox), 0)

    def test_it_obeys_reports_off(self) -> None:
        self.profile.reports = "off"
        self.profile.save()

        found = Command().handle_one_report()
        self.assertFalse(found)

    def test_it_requires_pinged_checks(self) -> None:
        self.check.delete()

        found = Command().handle_one_report()
        self.assertTrue(found)

        # No email should have been sent:
        self.assertEqual(len(mail.outbox), 0)

    def test_it_sends_nag(self) -> None:
        cmd = Command(stdout=Mock())
        found = cmd.handle_one_nag()
        self.assertTrue(found)

        self.profile.refresh_from_db()
        assert self.profile.next_nag_date
        self.assertTrue(self.profile.next_nag_date > CURRENT_TIME)
        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]
        self.assertEqual(email.subject, "Reminder: 1 check still down")

    def test_it_obeys_next_nag_date(self) -> None:
        self.profile.next_nag_date = CURRENT_TIME + td(days=1)
        self.profile.save()

        # If next_nag_date is in future, a nag should not get sent.
        found = Command().handle_one_nag()
        self.assertFalse(found)

    def test_it_obeys_nag_period(self) -> None:
        self.profile.nag_period = td()
        self.profile.save()

        # If nag_period is 0 ("disabled"), a nag should not get sent.
        found = Command().handle_one_nag()
        self.assertFalse(found)

    def test_nags_require_down_checks(self) -> None:
        self.check.status = "up"
        self.check.save()

        found = Command().handle_one_nag()
        self.assertTrue(found)

        # No email should have been sent:
        self.assertEqual(len(mail.outbox), 0)

        # next_nag_date should now be unset
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.next_nag_date)


class SendReportsDSTTestCase(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.bobs_profile.reports = "off"
        self.bobs_profile.save()
        self.charlies_profile.reports = "off"
        self.charlies_profile.save()

    def _create_check(self, name, created, flip_created):
        check = Check(project=self.project, last_ping=now())
        check.created = created
        check.name = name
        check.status = "down"
        check.save()
        flip = Flip(owner=check)
        flip.created = flip_created
        flip.old_status = "new"
        flip.new_status = "down"
        flip.save()
        return check

    def test_dst_spring_forward_march_report(self):
        # DST spring forward in London: Mar 29 2020.
        # On Apr 1 London is BST (UTC+1).
        # Report for March fires at Apr 1 00:30 UTC+8 = Mar 31 17:30 BST.
        # In London it is still Mar 31 but next_report_date = Apr 1.
        # Without fix: month_boundaries uses Mar (wrong) -> covers Jan-Feb.
        # With fix: next_report_date gives Apr -> covers Feb-Mar (March).
        frozen = datetime(2020, 3, 31, 16, 30, tzinfo=timezone.utc)
        self.profile.tz = "Europe/London"
        self.profile.next_report_date = datetime(2020, 4, 1, 8, 0, tzinfo=timezone.utc)
        self.profile.save()
        self._create_check(
            name="Pre-DST Check",
            created=datetime(2020, 1, 1, tzinfo=timezone.utc),
            flip_created=datetime(2020, 2, 15, 12, 0, tzinfo=timezone.utc),
        )
        with time_machine.travel(frozen):
            found = Command(stdout=Mock()).handle_one_report()
            self.assertTrue(found)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.subject, "Monthly Report")
        self.assertIn("In March", email.body)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.next_report_date.date(), date(2020, 5, 1))

    def test_dst_fall_back_october_report(self):
        # DST fall back in London: Oct 25 2020.
        # On Nov 1 London is GMT (UTC+0).
        # Report for October fires at Nov 1 00:30 UTC+8 = Oct 31 16:30 GMT.
        # In London it is still Oct 31 but next_report_date = Nov 1.
        # Without fix: month_boundaries uses Oct (wrong) -> covers Aug-Sep.
        # With fix: next_report_date gives Nov -> covers Sep-Oct (October).
        frozen = datetime(2020, 10, 31, 16, 30, tzinfo=timezone.utc)
        self.profile.tz = "Europe/London"
        self.profile.next_report_date = datetime(2020, 11, 1, 9, 0, tzinfo=timezone.utc)
        self.profile.save()
        self._create_check(
            name="Post-DST Check",
            created=datetime(2020, 6, 1, tzinfo=timezone.utc),
            flip_created=datetime(2020, 9, 20, 12, 0, tzinfo=timezone.utc),
        )
        with time_machine.travel(frozen):
            found = Command(stdout=Mock()).handle_one_report()
            self.assertTrue(found)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.subject, "Monthly Report")
        self.assertIn("In October", email.body)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.next_report_date.date(), date(2020, 12, 1))

    def test_early_fire_correct_month_november(self):
        # Report for November fires Nov 30 16:00 UTC = Dec 1 00:00 UTC+8.
        # London GMT. next_report_date = Dec 1 09:00 GMT.
        frozen = datetime(2020, 11, 30, 16, 0, tzinfo=timezone.utc)
        self.profile.tz = "Europe/London"
        self.profile.next_report_date = datetime(2020, 12, 1, 9, 0, tzinfo=timezone.utc)
        self.profile.save()
        self._create_check(
            name="November Check",
            created=datetime(2020, 9, 1, tzinfo=timezone.utc),
            flip_created=datetime(2020, 11, 10, 12, 0, tzinfo=timezone.utc),
        )
        with time_machine.travel(frozen):
            found = Command(stdout=Mock()).handle_one_report()
            self.assertTrue(found)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn("In November", email.body)
        self.assertNotIn("In October", email.body)

    def test_weekly_report_uses_next_report_date(self):
        frozen = datetime(2020, 1, 19, 16, 0, tzinfo=timezone.utc)
        next_monday = datetime(2020, 1, 20, 9, 0, tzinfo=timezone.utc)
        self.profile.reports = "weekly"
        self.profile.tz = "Europe/London"
        self.profile.next_report_date = next_monday
        self.profile.save()
        self._create_check(
            name="Weekly Check",
            created=datetime(2019, 12, 1, tzinfo=timezone.utc),
            flip_created=datetime(2020, 1, 15, 12, 0, tzinfo=timezone.utc),
        )
        with time_machine.travel(frozen):
            found = Command(stdout=Mock()).handle_one_report()
            self.assertTrue(found)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Weekly Report")

    def test_daily_report_uses_next_report_date(self):
        frozen = datetime(2020, 1, 14, 16, 0, tzinfo=timezone.utc)
        next_day = datetime(2020, 1, 15, 9, 0, tzinfo=timezone.utc)
        self.profile.reports = "daily"
        self.profile.tz = "Europe/London"
        self.profile.next_report_date = next_day
        self.profile.save()
        self._create_check(
            name="Daily Check",
            created=datetime(2020, 1, 10, tzinfo=timezone.utc),
            flip_created=datetime(2020, 1, 14, 6, 0, tzinfo=timezone.utc),
        )
        with time_machine.travel(frozen):
            found = Command(stdout=Mock()).handle_one_report()
            self.assertTrue(found)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Daily Report")
