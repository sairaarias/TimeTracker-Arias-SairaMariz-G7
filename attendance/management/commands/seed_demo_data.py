from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from attendance.models import AttendanceAuditLog, AttendanceRecord, LeaveRequest, WorkShift

User = get_user_model()


class Command(BaseCommand):
    help = 'Idempotently seed test accounts per role and sample attendance/leave data for demo and deployment.'

    def handle(self, *args, **options):
        shift, _ = WorkShift.objects.get_or_create(
            name='Regular Office Shift',
            defaults={
                'start_time': time(8, 0),
                'end_time': time(17, 0),
                'grace_period_minutes': 15,
                'is_active': True,
            },
        )

        demo_users = [
            {
                'username': 'hr_admin',
                'email': 'hr_admin@timetracker.edu',
                'first_name': 'Hannah',
                'last_name': 'Reyes',
                'role': User.Role.ADMIN,
                'department': 'HR',
                'employee_id': 'ADM-HR-001',
            },
            {
                'username': 'hr_staff',
                'email': 'hr_staff@timetracker.edu',
                'first_name': 'Helen',
                'last_name': 'Santos',
                'role': User.Role.EMPLOYEE,
                'department': 'HR',
                'employee_id': 'EMP-HR-001',
            },
            {
                'username': 'math_staff',
                'email': 'math_staff@timetracker.edu',
                'first_name': 'Adrian',
                'last_name': 'Yaun',
                'role': User.Role.EMPLOYEE,
                'department': 'Mathematics',
                'employee_id': 'EMP-014',
            },
        ]

        created_users = {}
        for data in demo_users:
            user, created = User.objects.get_or_create(
                username=data['username'],
                defaults={
                    'email': data['email'],
                    'first_name': data['first_name'],
                    'last_name': data['last_name'],
                    'role': data['role'],
                    'department': data['department'],
                    'employee_id': data['employee_id'],
                    'workplace_map_link': 'https://www.google.com/maps/@10.3157,123.8854,17z',
                    'workplace_latitude': 10.3157,
                    'workplace_longitude': 123.8854,
                },
            )
            if created:
                user.set_password('Password123!')
                user.save()
            created_users[data['username']] = user

        today = timezone.localdate()
        tz = timezone.get_current_timezone()

        for uname in ('hr_staff', 'math_staff'):
            emp = created_users[uname]
            for days_ago, in_time, out_time, status in [
                (3, time(7, 52), time(17, 3), AttendanceRecord.AttendanceStatus.ON_TIME),
                (2, time(8, 24), time(17, 3), AttendanceRecord.AttendanceStatus.LATE),
                (1, time(7, 58), time(17, 1), AttendanceRecord.AttendanceStatus.ON_TIME),
            ]:
                rec_date = today - timedelta(days=days_ago)
                clock_in_dt = timezone.make_aware(datetime.combine(rec_date, in_time), tz)
                clock_out_dt = timezone.make_aware(datetime.combine(rec_date, out_time), tz)
                record, rec_created = AttendanceRecord.objects.get_or_create(
                    user=emp,
                    date=rec_date,
                    defaults={
                        'shift': shift,
                        'clock_in': clock_in_dt,
                        'clock_out': clock_out_dt,
                        'status': status,
                        'work_mode': AttendanceRecord.WorkMode.ON_SITE,
                        'notes': 'Seeded sample attendance record.',
                        'created_by': emp,
                        'updated_by': emp,
                    },
                )
                if rec_created:
                    AttendanceAuditLog.objects.create(
                        attendance=record,
                        performed_by=emp,
                        action=AttendanceAuditLog.ActionType.CLOCK_IN,
                        remarks=f'Clocked in at {in_time.strftime("%I:%M %p")} (On-Site).',
                    )
                    AttendanceAuditLog.objects.create(
                        attendance=record,
                        performed_by=emp,
                        action=AttendanceAuditLog.ActionType.CLOCK_OUT,
                        remarks=f'Clocked out at {out_time.strftime("%I:%M %p")}.',
                    )

        for uname, ltype, reason in [
            ('hr_staff', LeaveRequest.LeaveType.SICK, 'Medical check-up appointment.'),
            ('math_staff', LeaveRequest.LeaveType.OFFICIAL_BUSINESS, 'Division seminar at DepEd Cebu office.'),
        ]:
            emp = created_users[uname]
            if not LeaveRequest.objects.filter(user=emp).exists():
                LeaveRequest.objects.create(
                    user=emp,
                    leave_type=ltype,
                    start_date=today,
                    end_date=today,
                    reason=reason,
                )

        self.stdout.write(self.style.SUCCESS('Demo users and sample attendance/leave data seeded successfully.'))
