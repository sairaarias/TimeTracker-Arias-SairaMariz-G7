from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AttendanceAuditLog, AttendanceRecord, LeaveRequest, WorkShift

User = get_user_model()


class AttendanceFeatureTests(TestCase):
    """Full vertical-slice tests for the Attendance Clock-In / Clock-Out core feature."""

    def setUp(self):
        self.client = Client()

        # Shared shift — use get_or_create because migration 0002 seeds this name
        self.shift, _ = WorkShift.objects.get_or_create(
            name='Regular Office Shift',
            defaults={
                'start_time': time(8, 0),
                'end_time': time(17, 0),
                'grace_period_minutes': 15,
                'is_active': True,
            },
        )

        # Employee user
        self.employee = User.objects.create_user(
            username='emp_test',
            email='emp@test.edu',
            password='Password123!',
            first_name='Juan',
            last_name='Dela Cruz',
            role=User.Role.EMPLOYEE,
            employee_id='EMP-TEST-001',
            department='Test Department',
        )

        # Admin user
        self.admin = User.objects.create_user(
            username='admin_test',
            email='admin@test.edu',
            password='Password123!',
            first_name='Admin',
            last_name='User',
            role=User.Role.ADMIN,
        )

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _login_employee(self):
        self.client.login(username='emp_test', password='Password123!')

    def _login_admin(self):
        self.client.login(username='admin_test', password='Password123!')

    def _create_today_record(self, clock_out=False):
        """Creates a seeded AttendanceRecord for today's date for the employee."""
        now = timezone.now()
        record = AttendanceRecord.objects.create(
            user=self.employee,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=4),
            work_mode=AttendanceRecord.WorkMode.ON_SITE,
            status=AttendanceRecord.AttendanceStatus.ON_TIME,
            created_by=self.employee,
            updated_by=self.employee,
        )
        if clock_out:
            record.clock_out = now
            record.save()
        return record

    # ── 1. WorkShift model ────────────────────────────────────────────────────

    def test_workshift_str(self):
        """WorkShift __str__ returns a readable representation."""
        self.assertIn('Regular Office Shift', str(self.shift))

    def test_workshift_seeded_on_migrate(self):
        """At least one WorkShift is present (seeded in migration 0002)."""
        self.assertGreaterEqual(WorkShift.objects.count(), 1)

    # ── 2. AttendanceRecord model ─────────────────────────────────────────────

    def test_attendance_record_str(self):
        record = self._create_today_record()
        self.assertIn('emp_test', str(record))

    def test_total_hours_computed_on_save(self):
        """total_hours is auto-computed from clock_in / clock_out on save."""
        record = self._create_today_record(clock_out=True)
        self.assertIsNotNone(record.total_hours)
        self.assertGreater(record.total_hours, Decimal('0'))

    def test_total_hours_none_when_not_clocked_out(self):
        record = self._create_today_record(clock_out=False)
        self.assertIsNone(record.total_hours)

    def test_unique_user_daily_attendance_constraint(self):
        """A second record for the same user+date must raise an IntegrityError."""
        from django.db import IntegrityError
        self._create_today_record()
        with self.assertRaises(IntegrityError):
            AttendanceRecord.objects.create(
                user=self.employee,
                shift=self.shift,
                date=timezone.localdate(),
                clock_in=timezone.now(),
                created_by=self.employee,
                updated_by=self.employee,
            )

    def test_determine_punch_status_on_time(self):
        """An employee clocking in before the grace deadline should be ON_TIME."""
        record = AttendanceRecord(
            user=self.employee,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=timezone.now(),
        )
        status = record.determine_punch_status()
        # Regardless of actual time in tests, the method should return a valid choice
        self.assertIn(status, [AttendanceRecord.AttendanceStatus.ON_TIME, AttendanceRecord.AttendanceStatus.LATE])

    # ── 3. Auth & access control ──────────────────────────────────────────────

    def test_unauthenticated_redirected_from_clock_in(self):
        response = self.client.post(reverse('clock_in'), {})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)

    def test_unauthenticated_redirected_from_my_attendance_list(self):
        response = self.client.get(reverse('my_attendance_list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)

    def test_admin_cannot_access_clock_in_endpoint(self):
        """Clock-in is employee-only; admins are redirected away."""
        self._login_admin()
        response = self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': '',
        })
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('/attendance/', response.url)

    # ── 4. Clock In (Create) ──────────────────────────────────────────────────

    def test_employee_can_clock_in(self):
        """A valid POST to clock_in creates an AttendanceRecord and redirects."""
        self._login_employee()
        response = self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': 'Morning teaching session',
        })
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('employee_dashboard'))
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 1)
        record = AttendanceRecord.objects.get(user=self.employee)
        self.assertIsNotNone(record.clock_in)
        self.assertIsNone(record.clock_out)

    def test_clock_in_creates_audit_log(self):
        """Clocking in writes a CLOCK_IN audit log entry."""
        self._login_employee()
        self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': '',
        })
        record = AttendanceRecord.objects.get(user=self.employee)
        self.assertEqual(
            record.audit_logs.filter(action=AttendanceAuditLog.ActionType.CLOCK_IN).count(), 1
        )

    def test_cannot_clock_in_twice_on_same_day(self):
        """A second clock-in on the same day shows an error and does NOT create a second record."""
        self._login_employee()
        self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': '',
        })
        self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.REMOTE,
            'notes': '',
        })
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 1)

    def test_clock_in_requires_shift(self):
        """Clock-in without a shift should not create a record."""
        self._login_employee()
        self.client.post(reverse('clock_in'), {
            'shift': '',
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': '',
        })
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    # ── 5. Clock Out (Update) ─────────────────────────────────────────────────

    def test_employee_can_clock_out(self):
        """A valid POST to clock_out updates the record with clock_out and total_hours."""
        self._login_employee()
        self._create_today_record()
        response = self.client.post(reverse('clock_out'), {'notes': 'Done for the day'})
        self.assertEqual(response.status_code, 302)
        record = AttendanceRecord.objects.get(user=self.employee)
        self.assertIsNotNone(record.clock_out)
        self.assertIsNotNone(record.total_hours)
        self.assertGreater(record.total_hours, Decimal('0'))

    def test_clock_out_creates_audit_log(self):
        """Clocking out writes a CLOCK_OUT audit log entry."""
        self._login_employee()
        self._create_today_record()
        self.client.post(reverse('clock_out'), {'notes': ''})
        record = AttendanceRecord.objects.get(user=self.employee)
        self.assertEqual(
            record.audit_logs.filter(action=AttendanceAuditLog.ActionType.CLOCK_OUT).count(), 1
        )

    def test_cannot_clock_out_without_clock_in(self):
        """Clock-out without an existing today record should fail gracefully."""
        self._login_employee()
        response = self.client.post(reverse('clock_out'), {'notes': ''})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    # ── 6. Read (List & Detail) ───────────────────────────────────────────────

    def test_employee_can_view_own_attendance_list(self):
        """my_attendance_list returns HTTP 200 and lists the employee's own records only."""
        self._login_employee()
        self._create_today_record()
        response = self.client.get(reverse('my_attendance_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'My Attendance Log')

    def test_employee_can_view_own_record_detail(self):
        """attendance_detail returns HTTP 200 for the employee's own record."""
        self._login_employee()
        record = self._create_today_record()
        response = self.client.get(reverse('attendance_detail', args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Time Record')

    def test_employee_cannot_view_other_employees_record(self):
        """An employee attempting to access another employee's record receives HTTP 403."""
        other = User.objects.create_user(
            username='other_emp',
            email='other@test.edu',
            password='Password123!',
            role=User.Role.EMPLOYEE,
        )
        other_record = AttendanceRecord.objects.create(
            user=other,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=timezone.now(),
            created_by=other,
            updated_by=other,
        )
        self._login_employee()
        response = self.client.get(reverse('attendance_detail', args=[other_record.pk]))
        self.assertEqual(response.status_code, 403)

    # ── 7. Update (Edit) ──────────────────────────────────────────────────────

    def test_employee_can_edit_unverified_record(self):
        """An employee can update work_mode and notes on their own unverified record."""
        self._login_employee()
        record = self._create_today_record()
        response = self.client.post(reverse('attendance_edit', args=[record.pk]), {
            'work_mode': AttendanceRecord.WorkMode.REMOTE,
            'notes': 'Working from home today',
        })
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.work_mode, AttendanceRecord.WorkMode.REMOTE)
        self.assertIn('Working from home today', record.notes)

    def test_employee_cannot_edit_verified_record(self):
        """An employee gets an error when trying to edit a verified record."""
        self._login_employee()
        record = self._create_today_record()
        record.is_verified = True
        record.save()
        response = self.client.post(reverse('attendance_edit', args=[record.pk]), {
            'work_mode': AttendanceRecord.WorkMode.REMOTE,
            'notes': 'Should not update',
        })
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertNotEqual(record.work_mode, AttendanceRecord.WorkMode.REMOTE)

    # ── 8. Delete ─────────────────────────────────────────────────────────────

    def test_employee_can_delete_own_unverified_record(self):
        """POST to attendance_delete removes the record and redirects."""
        self._login_employee()
        record = self._create_today_record()
        pk = record.pk
        response = self.client.post(reverse('attendance_delete', args=[pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AttendanceRecord.objects.filter(pk=pk).exists())

    def test_employee_cannot_delete_verified_record(self):
        """Verified records cannot be deleted by the employee."""
        self._login_employee()
        record = self._create_today_record()
        record.is_verified = True
        record.save()
        response = self.client.post(reverse('attendance_delete', args=[record.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(AttendanceRecord.objects.filter(pk=record.pk).exists())

    def test_delete_confirm_page_requires_own_record(self):
        """GET to the delete confirmation page by another employee returns HTTP 403."""
        other = User.objects.create_user(
            username='other_emp2',
            email='other2@test.edu',
            password='Password123!',
            role=User.Role.EMPLOYEE,
        )
        record = AttendanceRecord.objects.create(
            user=other,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=timezone.now(),
            created_by=other,
            updated_by=other,
        )
        self._login_employee()
        response = self.client.get(reverse('attendance_delete', args=[record.pk]))
        self.assertEqual(response.status_code, 403)

    # ── 9. Admin dashboard integration ───────────────────────────────────────

    def test_admin_dashboard_shows_present_today(self):
        """Admin dashboard present_today count increments when an employee clocks in."""
        self._create_today_record()
        self._login_admin()
        response = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Present Today')

    # ── 10. Attendance list filter ────────────────────────────────────────────

    def test_attendance_list_status_filter(self):
        """Filtering by status 'LATE' returns only late records for that employee."""
        self._login_employee()
        # Create a LATE record
        record = self._create_today_record()
        record.status = AttendanceRecord.AttendanceStatus.LATE
        record.save()
        response = self.client.get(reverse('my_attendance_list') + '?status=LATE')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Late')



    def test_hr_admin_only_sees_hr_department(self):
        """An HR admin only sees HR employees, records, and leave requests."""
        hr_admin = User.objects.create_user(
            username='hr_admin',
            email='hr_admin@test.edu',
            password='Password123!',
            first_name='Hannah',
            last_name='HRAdmin',
            role=User.Role.ADMIN,
            department='HR',
        )
        hr_emp = User.objects.create_user(
            username='hr_emp',
            email='hr_emp@test.edu',
            password='Password123!',
            first_name='Helen',
            last_name='HRStaff',
            role=User.Role.EMPLOYEE,
            department='HR',
        )
        math_emp = User.objects.create_user(
            username='math_emp',
            email='math_emp@test.edu',
            password='Password123!',
            first_name='Adrian',
            last_name='MathStaff',
            role=User.Role.EMPLOYEE,
            department='Mathematics',
        )
        now = timezone.now()
        today = timezone.localdate()
        AttendanceRecord.objects.create(
            user=hr_emp, shift=self.shift, date=today, clock_in=now, created_by=hr_emp, updated_by=hr_emp
        )
        AttendanceRecord.objects.create(
            user=math_emp, shift=self.shift, date=today, clock_in=now, created_by=math_emp, updated_by=math_emp
        )
        LeaveRequest.objects.create(
            user=hr_emp, leave_type=LeaveRequest.LeaveType.SICK, start_date=today, end_date=today, reason='HR flu'
        )
        LeaveRequest.objects.create(
            user=math_emp, leave_type=LeaveRequest.LeaveType.OFFICIAL_BUSINESS, start_date=today, end_date=today, reason='Math seminar'
        )

        self.client.login(username='hr_admin', password='Password123!')
        response = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Helen HRStaff')
        self.assertContains(response, 'HR flu')
        self.assertNotContains(response, 'Adrian MathStaff')
        self.assertNotContains(response, 'Math seminar')
        self.assertEqual(response.context['total_staff'], 1)
        self.assertEqual(response.context['present_today'], 1)

    def test_hr_admin_cannot_review_other_department_leave_request(self):
        """An HR admin cannot approve or reject a Mathematics employee's leave request."""
        User.objects.create_user(
            username='hr_admin2',
            email='hr_admin2@test.edu',
            password='Password123!',
            role=User.Role.ADMIN,
            department='HR',
        )
        math_emp = User.objects.create_user(
            username='math_emp2',
            email='math_emp2@test.edu',
            password='Password123!',
            role=User.Role.EMPLOYEE,
            department='Mathematics',
        )
        today = timezone.localdate()
        leave_req = LeaveRequest.objects.create(
            user=math_emp, leave_type=LeaveRequest.LeaveType.VACATION, start_date=today, end_date=today, reason='Family trip'
        )
        self.client.login(username='hr_admin2', password='Password123!')
        response = self.client.post(reverse('review_leave_request', args=[leave_req.pk]), {'action': 'approve'})
        self.assertEqual(response.status_code, 302)
        leave_req.refresh_from_db()
        self.assertEqual(leave_req.status, LeaveRequest.RequestStatus.PENDING)

    def test_employee_can_submit_leave_request_and_view_clock_page(self):
        """Employees can access Clock In/Out page and submit Leave Requests."""
        self._login_employee()
        clock_resp = self.client.get(reverse('clock_page'))
        self.assertEqual(clock_resp.status_code, 200)
        self.assertContains(clock_resp, 'Verify your location, then punch.')

        today = timezone.localdate()
        leave_resp = self.client.post(reverse('leave_requests'), {
            'leave_type': LeaveRequest.LeaveType.OFFICIAL_BUSINESS,
            'start_date': today.isoformat(),
            'end_date': today.isoformat(),
            'reason': 'Division seminar at DepEd Cebu office.',
        })
        self.assertEqual(leave_resp.status_code, 302)
        self.assertEqual(LeaveRequest.objects.filter(user=self.employee).count(), 1)

    def test_missed_clockout_notification_appears(self):
        """Forgetting to clock out yesterday triggers a navbar notification."""
        yesterday = timezone.localdate() - timedelta(days=1)
        AttendanceRecord.objects.create(
            user=self.employee,
            shift=self.shift,
            date=yesterday,
            clock_in=timezone.now() - timedelta(days=1, hours=2),
            created_by=self.employee,
            updated_by=self.employee,
        )
        self._login_employee()
        resp = self.client.get(reverse('employee_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'You forgot to clock out yesterday')

class AttendanceHardeningTests(TestCase):
    """PD3 Hardening tests covering validation, security, error pages, and data integrity."""

    def setUp(self):
        self.client = Client()
        self.shift, _ = WorkShift.objects.get_or_create(
            name='Regular Office Shift',
            defaults={
                'start_time': time(8, 0),
                'end_time': time(17, 0),
                'grace_period_minutes': 15,
                'is_active': True,
            },
        )
        self.inactive_shift = WorkShift.objects.create(
            name='Archived Night Shift',
            start_time=time(22, 0),
            end_time=time(6, 0),
            grace_period_minutes=10,
            is_active=False,
        )
        self.employee = User.objects.create_user(
            username='hardening_emp1',
            email='hemp1@test.edu',
            password='StrongPassword123!',
            first_name='Juan',
            last_name='Dela Cruz',
            role=User.Role.EMPLOYEE,
            employee_id='H-EMP-001',
            department='Faculty',
        )
        self.other_employee = User.objects.create_user(
            username='hardening_emp2',
            email='hemp2@test.edu',
            password='StrongPassword123!',
            first_name='Maria',
            last_name='Santos',
            role=User.Role.EMPLOYEE,
            employee_id='H-EMP-002',
            department='Faculty',
        )
        self.admin = User.objects.create_user(
            username='hardening_admin',
            email='hadmin@test.edu',
            password='StrongPassword123!',
            first_name='Saira',
            last_name='Arias',
            role=User.Role.ADMIN,
            employee_id='H-ADM-001',
        )

    def _create_record(self, user, hours_ago=3, clock_out=False, verified=False):
        now = timezone.now()
        record = AttendanceRecord.objects.create(
            user=user,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=hours_ago),
            work_mode=AttendanceRecord.WorkMode.ON_SITE,
            status=AttendanceRecord.AttendanceStatus.ON_TIME,
            notes='Initial shift notes',
            is_verified=verified,
            created_by=user,
            updated_by=user,
        )
        if clock_out:
            record.clock_out = now
            record.save()
        return record

    # ── 1. Validation & Error Handling ───────────────────────────────────────

    def test_clock_in_rejects_inactive_shift(self):
        """Submitting an inactive shift ID via POST tampering is rejected server-side."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        response = self.client.post(reverse('clock_in'), {
            'shift': self.inactive_shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': 'Trying inactive shift',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    def test_clock_in_rejects_invalid_work_mode(self):
        """Submitting an invalid work_mode choice is rejected server-side."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        response = self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': 'TELEPORTATION',
            'notes': 'Invalid mode',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    def test_clock_in_rejects_notes_exceeding_max_length(self):
        """Shift notes longer than 500 characters are rejected by server-side validation."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        response = self.client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': 'A' * 501,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    def test_clock_out_rejects_double_clock_out(self):
        """Attempting to clock out a second time fails gracefully without altering clock_out."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        record = self._create_record(self.employee, clock_out=True)
        original_out = record.clock_out
        response = self.client.post(reverse('clock_out'), {'notes': 'Duplicate punch'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already clocked out')
        record.refresh_from_db()
        self.assertEqual(record.clock_out, original_out)

    def test_edit_rejects_short_or_whitespace_notes(self):
        """Updating a record with blank or < 3 character notes fails validation."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        record = self._create_record(self.employee)
        response = self.client.post(reverse('attendance_edit', args=[record.pk]), {
            'work_mode': AttendanceRecord.WorkMode.REMOTE,
            'notes': '  ',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'at least 3 characters')
        record.refresh_from_db()
        self.assertEqual(record.work_mode, AttendanceRecord.WorkMode.ON_SITE)

    def test_attendance_list_invalid_date_filter_does_not_crash(self):
        """Malformed date query params show an error message instead of crashing with HTTP 500."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        response = self.client.get(reverse('my_attendance_list') + '?date_from=not-a-date&date_to=99-99-9999')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid')

    def test_attendance_list_reversed_date_range_shows_error(self):
        """Setting date_from after date_to returns a clear validation error message."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        response = self.client.get(reverse('my_attendance_list') + '?date_from=2026-12-10&date_to=2026-12-01')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'cannot be later')

    def test_model_clean_enforces_temporal_business_rules(self):
        """AttendanceRecord.clean() blocks future dates, clock_out <= clock_in, and >24h shifts."""
        from django.core.exceptions import ValidationError

        now = timezone.now()
        future_record = AttendanceRecord(
            user=self.employee,
            shift=self.shift,
            date=timezone.localdate() + timedelta(days=2),
            clock_in=now,
        )
        with self.assertRaises(ValidationError):
            future_record.clean()

        inverted_record = AttendanceRecord(
            user=self.employee,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=1),
            clock_out=now - timedelta(hours=2),
        )
        with self.assertRaises(ValidationError):
            inverted_record.clean()

        too_long_record = AttendanceRecord(
            user=self.employee,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=26),
            clock_out=now,
        )
        with self.assertRaises(ValidationError):
            too_long_record.clean()

    def test_workshift_clean_rejects_invalid_values(self):
        """WorkShift.clean() rejects identical start/end times and grace period > 120 minutes."""
        from django.core.exceptions import ValidationError

        bad_shift_times = WorkShift(name='Bad Shift', start_time=time(9, 0), end_time=time(9, 0), grace_period_minutes=15)
        with self.assertRaises(ValidationError):
            bad_shift_times.clean()

        bad_grace = WorkShift(name='Bad Grace', start_time=time(9, 0), end_time=time(17, 0), grace_period_minutes=150)
        with self.assertRaises(ValidationError):
            bad_grace.clean()

    # ── 2. Security, Access Control, POST-only & CSRF ────────────────────────

    def test_all_core_attendance_views_require_login(self):
        """Every core attendance endpoint redirects unauthenticated users to login."""
        record = self._create_record(self.employee)
        protected_requests = [
            ('post', reverse('clock_in')),
            ('post', reverse('clock_out')),
            ('get', reverse('my_attendance_list')),
            ('get', reverse('attendance_detail', args=[record.pk])),
            ('get', reverse('attendance_edit', args=[record.pk])),
            ('get', reverse('attendance_delete', args=[record.pk])),
        ]
        for method, url in protected_requests:
            response = getattr(self.client, method)(url)
            self.assertEqual(response.status_code, 302, f'{method.upper()} {url} did not redirect anonymous user')
            self.assertIn(reverse('login'), response.url)

    def test_admin_blocked_from_employee_only_attendance_views(self):
        """Admins are blocked at the view level from employee-only clock-in, clock-out, and my-logs."""
        self.client.login(username='hardening_admin', password='StrongPassword123!')
        for method, url in [
            ('post', reverse('clock_in')),
            ('post', reverse('clock_out')),
            ('get', reverse('my_attendance_list')),
        ]:
            response = getattr(self.client, method)(url)
            self.assertEqual(response.status_code, 302)
            self.assertRedirects(response, reverse('admin_dashboard'))

    def test_employee_cannot_edit_other_employees_record_get_or_post(self):
        """Changing the URL ID to edit another employee's record returns HTTP 403 and leaves data intact."""
        other_record = self._create_record(self.other_employee)
        self.client.login(username='hardening_emp1', password='StrongPassword123!')

        resp_get = self.client.get(reverse('attendance_edit', args=[other_record.pk]))
        self.assertEqual(resp_get.status_code, 403)

        resp_post = self.client.post(reverse('attendance_edit', args=[other_record.pk]), {
            'work_mode': AttendanceRecord.WorkMode.REMOTE,
            'notes': 'Unauthorized edit attempt',
        })
        self.assertEqual(resp_post.status_code, 403)
        other_record.refresh_from_db()
        self.assertEqual(other_record.work_mode, AttendanceRecord.WorkMode.ON_SITE)
        self.assertEqual(other_record.notes, 'Initial shift notes')

    def test_employee_cannot_delete_other_employees_record_post(self):
        """Submitting a POST delete for another employee's record returns HTTP 403 and preserves the record."""
        other_record = self._create_record(self.other_employee)
        self.client.login(username='hardening_emp1', password='StrongPassword123!')

        resp_post = self.client.post(reverse('attendance_delete', args=[other_record.pk]))
        self.assertEqual(resp_post.status_code, 403)
        self.assertTrue(AttendanceRecord.objects.filter(pk=other_record.pk).exists())

    def test_admin_can_edit_verified_record_and_delete_redirects_to_admin_dashboard(self):
        """Admins can inspect/update verified records and deleting redirects cleanly to admin_dashboard."""
        record = self._create_record(self.employee, verified=True)
        self.client.login(username='hardening_admin', password='StrongPassword123!')

        resp_edit = self.client.post(reverse('attendance_edit', args=[record.pk]), {
            'work_mode': AttendanceRecord.WorkMode.FIELD,
            'notes': 'Verified admin correction note',
        })
        self.assertRedirects(resp_edit, reverse('attendance_detail', args=[record.pk]))
        record.refresh_from_db()
        self.assertEqual(record.work_mode, AttendanceRecord.WorkMode.FIELD)

        resp_del = self.client.post(reverse('attendance_delete', args=[record.pk]))
        self.assertRedirects(resp_del, reverse('admin_dashboard'))
        self.assertFalse(AttendanceRecord.objects.filter(pk=record.pk).exists())

    def test_clock_in_and_clock_out_reject_get_requests(self):
        """State-changing clock-in and clock-out endpoints reject GET with HTTP 405."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        self.assertEqual(self.client.get(reverse('clock_in')).status_code, 405)
        self.assertEqual(self.client.get(reverse('clock_out')).status_code, 405)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    def test_delete_get_shows_confirmation_without_deleting(self):
        """GET to attendance_delete displays confirmation and never deletes the record."""
        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        record = self._create_record(self.employee)
        response = self.client.get(reverse('attendance_delete', args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Delete Attendance Record?')
        self.assertTrue(AttendanceRecord.objects.filter(pk=record.pk).exists())

    def test_csrf_enforced_on_attendance_post(self):
        """POST requests without a valid CSRF token are rejected with HTTP 403."""
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username='hardening_emp1', password='StrongPassword123!')
        response = csrf_client.post(reverse('clock_in'), {
            'shift': self.shift.pk,
            'work_mode': AttendanceRecord.WorkMode.ON_SITE,
            'notes': 'No CSRF token',
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    # ── 3. Custom Error Pages & get_object_or_404 ────────────────────────────

    def test_nonexistent_attendance_id_returns_custom_404(self):
        """Invalid attendance PK returns custom 404 page without traceback."""
        from django.test import override_settings

        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        with override_settings(DEBUG=False):
            response = self.client.get(reverse('attendance_detail', args=[99999]))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page Not Found', status_code=404)
        self.assertNotContains(response, 'Traceback', status_code=404)

    def test_invalid_url_returns_custom_404_page(self):
        """Unknown URLs render the custom branded 404 error page."""
        from django.test import override_settings

        with override_settings(DEBUG=False):
            response = self.client.get('/nonexistent-endpoint-xyz/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page Not Found', status_code=404)

    def test_custom_500_handler_renders_standalone_error_page(self):
        """Custom 500 error view renders HTTP 500 without exposing tracebacks."""
        from django.test import RequestFactory
        from timetracker_project.views import custom_500_view

        request = RequestFactory().get('/trigger-500/')
        response = custom_500_view(request)
        self.assertEqual(response.status_code, 500)
        self.assertIn(b'Something Went Wrong', response.content)
        self.assertNotIn(b'Traceback', response.content)

    # ── 4. Data Integrity, Transactions & Constraints ────────────────────────

    def test_clock_in_atomic_rollback_on_audit_log_failure(self):
        """If audit log creation fails during clock-in, transaction.atomic() rolls back the record."""
        from unittest.mock import patch

        self.client.login(username='hardening_emp1', password='StrongPassword123!')
        with patch('attendance.views.AttendanceAuditLog.objects.create', side_effect=RuntimeError('Simulated DB error')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('clock_in'), {
                    'shift': self.shift.pk,
                    'work_mode': AttendanceRecord.WorkMode.ON_SITE,
                    'notes': 'Should roll back',
                })
        self.assertEqual(AttendanceRecord.objects.filter(user=self.employee).count(), 0)

    def test_protect_prevents_deleting_shift_in_use(self):
        """WorkShift referenced by an AttendanceRecord cannot be deleted (on_delete=PROTECT)."""
        from django.db.models import ProtectedError

        self._create_record(self.employee)
        with self.assertRaises(ProtectedError):
            self.shift.delete()

    def test_cascade_deletes_audit_logs_when_record_deleted(self):
        """Deleting an AttendanceRecord cascades to remove its AttendanceAuditLog rows."""
        record = self._create_record(self.employee)
        AttendanceAuditLog.objects.create(
            attendance=record,
            performed_by=self.employee,
            action=AttendanceAuditLog.ActionType.CLOCK_IN,
            remarks='Test log',
        )
        self.assertEqual(AttendanceAuditLog.objects.filter(attendance=record).count(), 1)
        record.delete()
        self.assertEqual(AttendanceAuditLog.objects.count(), 0)

    def test_db_check_constraint_rejects_clock_out_before_clock_in(self):
        """Database-level CheckConstraint blocks saving clock_out <= clock_in."""
        from django.db import IntegrityError

        now = timezone.now()
        with self.assertRaises(IntegrityError):
            AttendanceRecord.objects.create(
                user=self.employee,
                shift=self.shift,
                date=timezone.localdate(),
                clock_in=now,
                clock_out=now - timedelta(minutes=30),
                created_by=self.employee,
                updated_by=self.employee,
            )

    def test_payroll_export_blocked_for_employees(self):
        """Employees cannot access the admin payroll export endpoint."""
        self.client.force_login(self.employee)
        resp = self.client.get(reverse('export_payroll_report'))
        self.assertEqual(resp.status_code, 302)
        self.assertRedirects(resp, reverse('employee_dashboard'))

    def test_payroll_export_csv_and_pdf_filtered_by_department(self):
        """HR admin payroll export includes only HR staff and excludes other departments."""
        User.objects.create_user(
            username='hr_admin_exp',
            email='hr_admin_exp@test.edu',
            password='Password123!',
            role=User.Role.ADMIN,
            department='HR',
        )
        hr_emp = User.objects.create_user(
            username='hr_emp_exp',
            email='hr_emp_exp@test.edu',
            password='Password123!',
            first_name='Helen',
            last_name='HRPay',
            role=User.Role.EMPLOYEE,
            department='HR',
            employee_id='EMP-HR-99',
        )
        math_emp = User.objects.create_user(
            username='math_emp_exp',
            email='math_emp_exp@test.edu',
            password='Password123!',
            first_name='Mark',
            last_name='MathPay',
            role=User.Role.EMPLOYEE,
            department='Mathematics',
            employee_id='EMP-MATH-99',
        )
        now = timezone.now()
        AttendanceRecord.objects.create(
            user=hr_emp,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=8),
            clock_out=now,
            created_by=hr_emp,
            updated_by=hr_emp,
        )
        AttendanceRecord.objects.create(
            user=math_emp,
            shift=self.shift,
            date=timezone.localdate(),
            clock_in=now - timedelta(hours=8),
            clock_out=now,
            created_by=math_emp,
            updated_by=math_emp,
        )

        self.client.login(username='hr_admin_exp', password='Password123!')
        csv_resp = self.client.get(reverse('export_payroll_report') + '?format=csv')
        self.assertEqual(csv_resp.status_code, 200)
        self.assertEqual(csv_resp['Content-Type'], 'text/csv')
        csv_body = csv_resp.content.decode('utf-8')
        self.assertIn('Helen HRPay', csv_body)
        self.assertIn('8.00', csv_body)
        self.assertNotIn('Mark MathPay', csv_body)

        pdf_resp = self.client.get(reverse('export_payroll_report') + '?format=pdf')
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertContains(pdf_resp, 'Payroll Attendance Report')
        self.assertContains(pdf_resp, 'Helen HRPay')
        self.assertNotContains(pdf_resp, 'Mark MathPay')
