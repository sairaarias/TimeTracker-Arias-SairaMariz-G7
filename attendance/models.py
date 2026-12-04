from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class WorkShift(models.Model):
    """Represents a scheduled work shift used to evaluate employee punctuality."""

    name = models.CharField(max_length=100, unique=True, verbose_name='Shift Name')
    start_time = models.TimeField(verbose_name='Shift Start Time')
    end_time = models.TimeField(verbose_name='Shift End Time')
    grace_period_minutes = models.PositiveIntegerField(
        default=15,
        validators=[MinValueValidator(0), MaxValueValidator(120)],
        verbose_name='Grace Period (Minutes)',
        help_text='Allowed minutes after shift start before an employee is marked Late.',
    )
    is_active = models.BooleanField(default=True, verbose_name='Active')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_shifts',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['start_time', 'name']
        constraints = [
            models.CheckConstraint(
                condition=Q(grace_period_minutes__lte=120),
                name='workshift_grace_period_max_120',
            ),
        ]

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.start_time == self.end_time:
            raise ValidationError({'end_time': 'Shift end time must differ from shift start time.'})
        if self.grace_period_minutes is not None and self.grace_period_minutes > 120:
            raise ValidationError({'grace_period_minutes': 'Grace period cannot exceed 120 minutes.'})

    def __str__(self):
        return f"{self.name} ({self.start_time.strftime('%I:%M %p')} - {self.end_time.strftime('%I:%M %p')})"


class AttendanceRecord(models.Model):
    """Stores a single daily clock-in and clock-out attendance record for a user."""

    class AttendanceStatus(models.TextChoices):
        ON_TIME = 'ON_TIME', 'On Time'
        LATE = 'LATE', 'Late'
        HALF_DAY = 'HALF_DAY', 'Half Day'
        EXCUSED = 'EXCUSED', 'Excused'

    class WorkMode(models.TextChoices):
        ON_SITE = 'ON_SITE', 'On-Site'
        REMOTE = 'REMOTE', 'Remote / WFH'
        FIELD = 'FIELD', 'Official Business'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='attendance_records',
        verbose_name='Employee',
    )
    # PROTECT preserves historical shift references; deactivate obsolete shifts via is_active=False instead.
    shift = models.ForeignKey(
        WorkShift,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='attendance_records',
        verbose_name='Work Shift',
    )
    date = models.DateField(default=timezone.localdate, verbose_name='Attendance Date')
    clock_in = models.DateTimeField(verbose_name='Clock In Time')
    clock_out = models.DateTimeField(null=True, blank=True, verbose_name='Clock Out Time')
    status = models.CharField(
        max_length=20,
        choices=AttendanceStatus.choices,
        default=AttendanceStatus.ON_TIME,
        verbose_name='Status',
    )
    work_mode = models.CharField(
        max_length=20,
        choices=WorkMode.choices,
        default=WorkMode.ON_SITE,
        verbose_name='Work Mode',
    )
    notes = models.TextField(
        blank=True,
        validators=[MaxLengthValidator(1000)],
        verbose_name='Shift / Task Notes',
    )
    total_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00')), MaxValueValidator(Decimal('24.00'))],
        verbose_name='Total Hours Rendered',
    )
    is_verified = models.BooleanField(default=False, verbose_name='Admin Verified')
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_attendance_records',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_attendance_records',
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_attendance_records',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-clock_in']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'date'],
                name='unique_user_daily_attendance',
            ),
            models.CheckConstraint(
                condition=Q(clock_out__isnull=True) | Q(clock_out__gt=F('clock_in')),
                name='attendance_clock_out_after_clock_in',
            ),
            models.CheckConstraint(
                condition=Q(total_hours__isnull=True) | (
                    Q(total_hours__gte=Decimal('0.00')) & Q(total_hours__lte=Decimal('24.00'))
                ),
                name='attendance_total_hours_valid_range',
            ),
        ]

    @property
    def is_clocked_out(self):
        return self.clock_out is not None

    @property
    def status_badge_class(self):
        mapping = {
            self.AttendanceStatus.ON_TIME: 'bg-success-subtle text-success border border-success-subtle',
            self.AttendanceStatus.LATE: 'bg-warning-subtle text-warning-emphasis border border-warning-subtle',
            self.AttendanceStatus.HALF_DAY: 'bg-info-subtle text-info-emphasis border border-info-subtle',
            self.AttendanceStatus.EXCUSED: 'bg-secondary-subtle text-secondary border border-secondary-subtle',
        }
        return mapping.get(self.status, 'bg-light text-dark')

    def determine_punch_status(self):
        """Determine whether the clock-in falls within the shift's grace period."""
        if not self.shift or not self.clock_in:
            return self.AttendanceStatus.ON_TIME

        local_in = timezone.localtime(self.clock_in)
        shift_start_dt = timezone.make_aware(
            datetime.combine(self.date, self.shift.start_time),
            timezone.get_current_timezone(),
        )
        grace_deadline = shift_start_dt + timedelta(minutes=self.shift.grace_period_minutes)
        if local_in > grace_deadline:
            return self.AttendanceStatus.LATE
        return self.AttendanceStatus.ON_TIME

    def compute_total_hours(self):
        """Compute hours rendered rounded to 2 decimal places."""
        if not self.clock_in or not self.clock_out:
            return None
        duration_seconds = max(0, (self.clock_out - self.clock_in).total_seconds())
        return Decimal(str(round(duration_seconds / 3600, 2)))

    def clean(self):
        super().clean()
        now = timezone.now()
        today = timezone.localdate()

        if self.date and self.date > today:
            raise ValidationError({'date': 'Attendance date cannot be in the future.'})

        if self.clock_in and self.clock_in > now + timedelta(minutes=1):
            raise ValidationError({'clock_in': 'Clock-in time cannot be in the future.'})

        if self.clock_in and self.clock_out:
            if self.clock_out <= self.clock_in:
                raise ValidationError({'clock_out': 'Clock-out time must be later than clock-in time.'})
            if self.clock_out > now + timedelta(minutes=1):
                raise ValidationError({'clock_out': 'Clock-out time cannot be in the future.'})
            if (self.clock_out - self.clock_in) > timedelta(hours=24):
                raise ValidationError({'clock_out': 'A single daily attendance record cannot exceed 24 hours.'})

    def save(self, *args, **kwargs):
        if self.clock_out and self.clock_in:
            self.total_hours = self.compute_total_hours()
        else:
            self.total_hours = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.username} - {self.date} ({self.get_status_display()})"


class AttendanceAuditLog(models.Model):
    """Tracks every clock event and administrative adjustment on an attendance record."""

    class ActionType(models.TextChoices):
        CLOCK_IN = 'CLOCK_IN', 'Clocked In'
        CLOCK_OUT = 'CLOCK_OUT', 'Clocked Out'
        MANUAL_CREATE = 'MANUAL_CREATE', 'Manual Entry Created'
        UPDATED = 'UPDATED', 'Record Updated'
        VERIFIED = 'VERIFIED', 'Record Verified'
        UNVERIFIED = 'UNVERIFIED', 'Verification Revoked'

    attendance = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.CASCADE,
        related_name='audit_logs',
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='attendance_audit_logs',
    )
    action = models.CharField(max_length=20, choices=ActionType.choices)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.attendance} - {self.get_action_display()}"


class LeaveRequest(models.Model):
    """Stores employee leave or excuse requests submitted for admin approval."""

    class LeaveType(models.TextChoices):
        SICK = 'SICK', 'Sick Leave'
        VACATION = 'VACATION', 'Vacation Leave'
        EMERGENCY = 'EMERGENCY', 'Emergency Leave'
        OFFICIAL_BUSINESS = 'OFFICIAL_BUSINESS', 'Official Business'
        EXCUSE = 'EXCUSE', 'Excuse / Undertime'

    class RequestStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='leave_requests',
        verbose_name='Employee',
    )
    leave_type = models.CharField(
        max_length=30,
        choices=LeaveType.choices,
        default=LeaveType.SICK,
        verbose_name='Type',
    )
    start_date = models.DateField(verbose_name='From')
    end_date = models.DateField(verbose_name='To')
    reason = models.TextField(verbose_name='Reason')
    status = models.CharField(
        max_length=20,
        choices=RequestStatus.choices,
        default=RequestStatus.PENDING,
        verbose_name='Status',
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_leave_requests',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def status_badge_class(self):
        mapping = {
            self.RequestStatus.PENDING: 'bg-warning-subtle text-warning-emphasis border border-warning-subtle',
            self.RequestStatus.APPROVED: 'bg-success-subtle text-success border border-success-subtle',
            self.RequestStatus.REJECTED: 'bg-danger-subtle text-danger border border-danger-subtle',
        }
        return mapping.get(self.status, 'bg-secondary-subtle text-secondary')

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date cannot be earlier than start date.'})

    def __str__(self):
        return f"{self.user.username} - {self.get_leave_type_display()} ({self.start_date} to {self.end_date})"
