from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.decorators import admin_required, employee_required

from .forms import ClockInForm, ClockOutForm, EmployeeAttendanceUpdateForm, LeaveRequestForm
from .models import AttendanceAuditLog, AttendanceRecord, LeaveRequest, WorkShift


def _user_can_access_record(user, record):
    """Return True if the user owns the record or is an Administrator for that department."""
    if record.user_id == user.id:
        return True
    if user.is_admin_role:
        if user.department:
            return (record.user.department or '').lower() == user.department.lower()
        return True
    return False


def _redirect_by_role(user):
    if user.is_admin_role:
        return redirect('admin_dashboard')
    return redirect('employee_dashboard')


@login_required
def clock_page_view(request):
    """Dedicated GPS-geofenced Clock In / Out page."""
    today = timezone.localdate()
    today_record = AttendanceRecord.objects.filter(user=request.user, date=today).select_related('shift').first()
    active_shifts = WorkShift.objects.filter(is_active=True)
    default_shift = active_shifts.first()

    clock_in_form = None
    clock_out_form = None
    if today_record is None:
        clock_in_form = ClockInForm(user=request.user, initial={'shift': default_shift, 'work_mode': AttendanceRecord.WorkMode.ON_SITE})
    elif not today_record.is_clocked_out:
        clock_out_form = ClockOutForm(record=today_record)

    return render(request, 'attendance/clock.html', {
        'today_record': today_record,
        'clock_in_form': clock_in_form,
        'clock_out_form': clock_out_form,
        'default_shift': default_shift,
        'today': today,
    })


@login_required
@employee_required
def clock_in_view(request):
    """Creates a new daily AttendanceRecord for the logged-in employee."""
    if request.method != 'POST':
        return redirect('employee_dashboard')

    form = ClockInForm(request.POST, user=request.user)
    if form.is_valid():
        now = timezone.now()
        today = timezone.localdate()
        record = form.save(commit=False)
        record.user = request.user
        record.date = today
        record.clock_in = now
        record.created_by = request.user
        record.updated_by = request.user
        record.status = record.determine_punch_status()
        record.save()

        local_time = timezone.localtime(now).strftime('%I:%M:%S %p')
        AttendanceAuditLog.objects.create(
            attendance=record,
            performed_by=request.user,
            action=AttendanceAuditLog.ActionType.CLOCK_IN,
            remarks=f"Clocked in at {local_time} ({record.get_work_mode_display()}) — {record.get_status_display()}.",
        )
        messages.success(
            request,
            f"Clock-in recorded at {local_time} ({record.get_status_display()}).",
        )
        return redirect('employee_dashboard')

    for error_list in form.errors.values():
        for error in error_list:
            messages.error(request, error)
    return redirect('employee_dashboard')


@login_required
@employee_required
def clock_out_view(request):
    """Completes today's active AttendanceRecord for the logged-in employee."""
    if request.method != 'POST':
        return redirect('employee_dashboard')

    today = timezone.localdate()
    record = AttendanceRecord.objects.filter(user=request.user, date=today).first()
    form = ClockOutForm(request.POST, record=record)

    if form.is_valid():
        now = timezone.now()
        extra_note = (form.cleaned_data.get('notes') or '').strip()
        if extra_note:
            record.notes = f"{record.notes}\n[Clock-Out Note] {extra_note}".strip() if record.notes else extra_note
        record.clock_out = now
        record.updated_by = request.user
        record.save()

        local_time = timezone.localtime(now).strftime('%I:%M:%S %p')
        AttendanceAuditLog.objects.create(
            attendance=record,
            performed_by=request.user,
            action=AttendanceAuditLog.ActionType.CLOCK_OUT,
            remarks=f"Clocked out at {local_time}. Total rendered: {record.total_hours} hrs.",
        )
        messages.success(
            request,
            f"Clock-out recorded at {local_time}. Total hours rendered: {record.total_hours} hrs.",
        )
        return redirect('employee_dashboard')

    for error_list in form.errors.values():
        for error in error_list:
            messages.error(request, error)
    return redirect('employee_dashboard')


@login_required
def my_attendance_list_view(request):
    """Displays the logged-in user's personal attendance history with filters."""
    records = AttendanceRecord.objects.filter(user=request.user).select_related('shift')

    status_filter = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    query = request.GET.get('q', '').strip()

    if status_filter:
        records = records.filter(status=status_filter)
    if date_from:
        records = records.filter(date__gte=date_from)
    if date_to:
        records = records.filter(date__lte=date_to)
    if query:
        records = records.filter(Q(notes__icontains=query) | Q(shift__name__icontains=query))

    summary_qs = AttendanceRecord.objects.filter(user=request.user)
    total_hours = summary_qs.aggregate(total=Sum('total_hours'))['total'] or Decimal('0.00')

    context = {
        'records': records,
        'status_choices': AttendanceRecord.AttendanceStatus.choices,
        'status_filter': status_filter,
        'date_from': date_from,
        'date_to': date_to,
        'query': query,
        'total_records': summary_qs.count(),
        'on_time_count': summary_qs.filter(status=AttendanceRecord.AttendanceStatus.ON_TIME).count(),
        'late_count': summary_qs.filter(status=AttendanceRecord.AttendanceStatus.LATE).count(),
        'absences_count': summary_qs.filter(status=AttendanceRecord.AttendanceStatus.EXCUSED).count(),
        'total_hours': total_hours,
    }
    return render(request, 'attendance/my_attendance_list.html', context)


@login_required
def attendance_detail_view(request, pk):
    """Displays a single AttendanceRecord and its audit trail with ownership enforcement."""
    record = get_object_or_404(
        AttendanceRecord.objects.select_related('user', 'shift', 'created_by', 'updated_by', 'verified_by'),
        pk=pk,
    )
    if not _user_can_access_record(request.user, record):
        messages.error(request, 'Access Denied: You can only view your own attendance records.')
        return _redirect_by_role(request.user)

    audit_logs = record.audit_logs.select_related('performed_by').all()
    return render(
        request,
        'attendance/record_detail.html',
        {'record': record, 'audit_logs': audit_logs},
    )


@login_required
def attendance_edit_view(request, pk):
    """Allows record owners to update unverified notes/work mode."""
    record = get_object_or_404(AttendanceRecord, pk=pk)
    if not _user_can_access_record(request.user, record):
        messages.error(request, 'Access Denied: You do not have permission to edit this attendance record.')
        return _redirect_by_role(request.user)

    if record.is_verified and not request.user.is_admin_role:
        messages.error(
            request,
            'This attendance record has already been verified by an administrator and cannot be modified.',
        )
        return redirect('attendance_detail', pk=record.pk)

    if request.method == 'POST':
        form = EmployeeAttendanceUpdateForm(request.POST, instance=record)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.updated_by = request.user
            updated.save()
            AttendanceAuditLog.objects.create(
                attendance=updated,
                performed_by=request.user,
                action=AttendanceAuditLog.ActionType.UPDATED,
                remarks=f"Updated work mode to {updated.get_work_mode_display()} and shift notes.",
            )
            messages.success(request, 'Attendance record updated successfully.')
            return redirect('attendance_detail', pk=updated.pk)
        messages.error(request, 'Unable to update attendance record. Please fix the errors below.')
    else:
        form = EmployeeAttendanceUpdateForm(instance=record)

    return render(
        request,
        'attendance/record_form.html',
        {'form': form, 'record': record, 'is_edit': True},
    )


@login_required
def attendance_delete_view(request, pk):
    """Deletes an unverified attendance record after confirmation."""
    record = get_object_or_404(AttendanceRecord, pk=pk)
    if not _user_can_access_record(request.user, record):
        messages.error(request, 'Access Denied: You do not have permission to delete this attendance record.')
        return _redirect_by_role(request.user)

    if record.is_verified and not request.user.is_admin_role:
        messages.error(
            request,
            'Verified attendance records cannot be deleted by employees. Contact an administrator if a correction is needed.',
        )
        return redirect('attendance_detail', pk=record.pk)

    if request.method == 'POST':
        record_date = record.date
        record.delete()
        messages.success(request, f'Attendance record for {record_date} has been deleted.')
        return redirect('my_attendance_list')

    return render(request, 'attendance/record_confirm_delete.html', {'record': record})


@login_required
def leave_requests_view(request):
    """Allows users to submit leave/excuse requests and track past requests."""
    if request.method == 'POST':
        form = LeaveRequestForm(request.POST)
        if form.is_valid():
            leave_req = form.save(commit=False)
            leave_req.user = request.user
            leave_req.save()
            messages.success(request, 'Your leave request has been submitted for admin approval.')
            return redirect('leave_requests')
        messages.error(request, 'Please correct the errors in your leave request.')
    else:
        form = LeaveRequestForm()

    user_requests = LeaveRequest.objects.filter(user=request.user).order_by('-created_at')
    return render(
        request,
        'attendance/leave_requests.html',
        {'form': form, 'user_requests': user_requests},
    )


@login_required
@admin_required
def review_leave_request_view(request, pk):
    """Allows a department admin to approve or reject a leave request within their department."""
    leave_req = get_object_or_404(LeaveRequest.objects.select_related('user'), pk=pk)

    if request.user.department:
        emp_dept = (leave_req.user.department or '').strip().lower()
        if emp_dept != request.user.department.strip().lower():
            messages.error(
                request,
                f'Access Denied: You can only review leave requests for the {request.user.department} department.',
            )
            return redirect('admin_dashboard')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'approve':
            leave_req.status = LeaveRequest.RequestStatus.APPROVED
        elif action == 'reject':
            leave_req.status = LeaveRequest.RequestStatus.REJECTED
        else:
            messages.error(request, 'Invalid review action.')
            return redirect('admin_dashboard')

        leave_req.reviewed_by = request.user
        leave_req.reviewed_at = timezone.now()
        leave_req.save()
        messages.success(
            request,
            f"Leave request for {leave_req.user.display_name} marked as {leave_req.get_status_display()}.",
        )
    return redirect('admin_dashboard')
