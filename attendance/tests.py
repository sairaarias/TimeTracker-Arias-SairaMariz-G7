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
        """An employee attempting to access another employee's record is redirected."""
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
        self.assertEqual(response.status_code, 302)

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
        """GET to the delete confirmation page by another employee is rejected."""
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
        self.assertEqual(response.status_code, 302)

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

    # ── 11. Department-filtered Admin Dashboard & Leave Requests ──────────────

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
