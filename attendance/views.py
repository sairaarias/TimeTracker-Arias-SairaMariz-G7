import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required, employee_required
from accounts.utils import haversine_meters

from .forms import AttendanceFilterForm, ClockInForm, ClockOutForm, EmployeeAttendanceUpdateForm, LeaveRequestForm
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

    has_custom_workplace = (
        request.user.workplace_latitude is not None
        and request.user.workplace_longitude is not None
    )
    workplace_lat = request.user.workplace_latitude if has_custom_workplace else 10.3157
    workplace_lng = request.user.workplace_longitude if has_custom_workplace else 123.8854

    return render(request, 'attendance/clock.html', {
        'today_record': today_record,
        'clock_in_form': clock_in_form,
        'clock_out_form': clock_out_form,
        'default_shift': default_shift,
        'today': today,
        'workplace_lat': workplace_lat,
        'workplace_lng': workplace_lng,
        'has_custom_workplace': has_custom_workplace,
    })


@login_required
@employee_required
@require_POST
def clock_in_view(request):
    """Creates a new daily AttendanceRecord and audit log atomically for the logged-in employee."""
    raw_lat = (request.POST.get('latitude') or '').strip()
    raw_lng = (request.POST.get('longitude') or '').strip()
    if (
        raw_lat
        and raw_lng
        and request.user.workplace_latitude is not None
        and request.user.workplace_longitude is not None
    ):
        try:
            user_lat = float(raw_lat)
            user_lng = float(raw_lng)
        except ValueError:
            messages.error(request, 'Invalid GPS coordinates provided.')
            return redirect('clock_page')
        distance_m = haversine_meters(
            user_lat,
            user_lng,
            request.user.workplace_latitude,
            request.user.workplace_longitude,
        )
        if distance_m > 100.0:
            messages.error(
                request,
                f'Clock-in denied: you are {distance_m:.0f}m away from your registered workplace (must be within 100m).',
            )
            return redirect('clock_page')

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

        try:
            with transaction.atomic():
                record.save()
                local_time = timezone.localtime(now).strftime('%I:%M:%S %p')
                AttendanceAuditLog.objects.create(
                    attendance=record,
                    performed_by=request.user,
                    action=AttendanceAuditLog.ActionType.CLOCK_IN,
                    remarks=(
                        f"Clocked in at {local_time} "
                        f"({record.get_work_mode_display()}) — {record.get_status_display()}."
                    ),
                )
        except IntegrityError:
            messages.error(
                request,
                'You have already logged an attendance record for today. '
                'Only one attendance entry per day is permitted.',
            )
            return redirect('employee_dashboard')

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
@require_POST
def clock_out_view(request):
    """Completes today's active AttendanceRecord and logs the event atomically."""
    today = timezone.localdate()

    with transaction.atomic():
        record = (
            AttendanceRecord.objects.select_for_update()
            .filter(user=request.user, date=today)
            .first()
        )
        form = ClockOutForm(request.POST, record=record)

        if form.is_valid():
            now = timezone.now()
            extra_note = (form.cleaned_data.get('notes') or '').strip()
            if extra_note:
                record.notes = (
                    f"{record.notes}\n[Clock-Out Note] {extra_note}".strip()
                    if record.notes
                    else extra_note
                )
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
@employee_required
def my_attendance_list_view(request):
    """Displays the logged-in employee's personal attendance history with validated filters."""
    records = AttendanceRecord.objects.filter(user=request.user).select_related('shift')

    status_filter = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    query = request.GET.get('q', '').strip()

    has_filters = any(param in request.GET for param in ('status', 'date_from', 'date_to', 'q'))
    if has_filters:
        filter_form = AttendanceFilterForm(request.GET)
        if filter_form.is_valid():
            cleaned = filter_form.cleaned_data
            if cleaned.get('status'):
                records = records.filter(status=cleaned['status'])
            if cleaned.get('date_from'):
                records = records.filter(date__gte=cleaned['date_from'])
            if cleaned.get('date_to'):
                records = records.filter(date__lte=cleaned['date_to'])
            if cleaned.get('q'):
                records = records.filter(
                    Q(notes__icontains=cleaned['q']) | Q(shift__name__icontains=cleaned['q'])
                )
        else:
            for field, errors in filter_form.errors.items():
                for err in errors:
                    if field == 'date_from':
                        messages.error(request, 'Invalid "From" date. Please use YYYY-MM-DD format.')
                    elif field == 'date_to':
                        messages.error(request, 'Invalid "To" date. Please use YYYY-MM-DD format.')
                    elif field == 'status':
                        messages.error(request, 'Invalid status filter selected.')
                    else:
                        messages.error(request, err)

    summary = AttendanceRecord.objects.filter(user=request.user).aggregate(
        total_records=Count('id'),
        on_time_count=Count('id', filter=Q(status=AttendanceRecord.AttendanceStatus.ON_TIME)),
        late_count=Count('id', filter=Q(status=AttendanceRecord.AttendanceStatus.LATE)),
        absences_count=Count('id', filter=Q(status=AttendanceRecord.AttendanceStatus.EXCUSED)),
        total_hours=Sum('total_hours'),
    )

    context = {
        'records': records,
        'status_choices': AttendanceRecord.AttendanceStatus.choices,
        'status_filter': status_filter,
        'date_from': date_from,
        'date_to': date_to,
        'query': query,
        'total_records': summary['total_records'] or 0,
        'on_time_count': summary['on_time_count'] or 0,
        'late_count': summary['late_count'] or 0,
        'absences_count': summary['absences_count'] or 0,
        'total_hours': summary['total_hours'] or Decimal('0.00'),
    }
    return render(request, 'attendance/my_attendance_list.html', context)


@login_required
def attendance_detail_view(request, pk):
    """Displays a single AttendanceRecord and its audit trail with strict ownership enforcement."""
    record = get_object_or_404(
        AttendanceRecord.objects.select_related('user', 'shift', 'created_by', 'updated_by', 'verified_by'),
        pk=pk,
    )
    if not _user_can_access_record(request.user, record):
        raise PermissionDenied('Access Denied: You can only view your own attendance records.')

    audit_logs = record.audit_logs.select_related('performed_by').all()
    return render(
        request,
        'attendance/record_detail.html',
        {'record': record, 'audit_logs': audit_logs},
    )


@login_required
def attendance_edit_view(request, pk):
    """Allows record owners (on unverified records) or admins to update notes and work mode."""
    record = get_object_or_404(
        AttendanceRecord.objects.select_related('user', 'shift'),
        pk=pk,
    )
    if not _user_can_access_record(request.user, record):
        raise PermissionDenied('Access Denied: You do not have permission to edit this attendance record.')

    if record.is_verified and not request.user.is_admin_role:
        messages.error(
            request,
            'This attendance record has already been verified by an administrator and cannot be modified.',
        )
        return redirect('attendance_detail', pk=record.pk)

    if request.method == 'POST':
        form = EmployeeAttendanceUpdateForm(request.POST, instance=record, user=request.user)
        if form.is_valid():
            with transaction.atomic():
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
        form = EmployeeAttendanceUpdateForm(instance=record, user=request.user)

    return render(
        request,
        'attendance/record_form.html',
        {'form': form, 'record': record, 'is_edit': True},
    )


@login_required
def attendance_delete_view(request, pk):
    """Deletes an unverified attendance record (or any record for admin) via POST after confirmation."""
    record = get_object_or_404(
        AttendanceRecord.objects.select_related('user', 'shift'),
        pk=pk,
    )
    if not _user_can_access_record(request.user, record):
        raise PermissionDenied('Access Denied: You do not have permission to delete this attendance record.')

    if record.is_verified and not request.user.is_admin_role:
        messages.error(
            request,
            'Verified attendance records cannot be deleted by employees. Contact an administrator if a correction is needed.',
        )
        return redirect('attendance_detail', pk=record.pk)

    if request.method == 'POST':
        with transaction.atomic():
            record_date = record.date
            record.delete()
        messages.success(request, f'Attendance record for {record_date} has been deleted.')
        if request.user.is_admin_role:
            return redirect('admin_dashboard')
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


@login_required
@admin_required
def export_payroll_report_view(request):
    """Exports department-filtered payroll attendance summary as CSV or printable PDF."""
    User = get_user_model()
    admin_department = (request.user.department or '').strip()
    selected_department = admin_department or request.GET.get('department', '').strip()
    export_format = request.GET.get('format', 'csv').strip().lower()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()

    staff_qs = User.objects.filter(role=User.Role.EMPLOYEE).order_by('first_name', 'last_name', 'username')
    if selected_department:
        staff_qs = staff_qs.filter(department__iexact=selected_department)

    records_qs = AttendanceRecord.objects.all()
    if date_from:
        records_qs = records_qs.filter(date__gte=date_from)
    if date_to:
        records_qs = records_qs.filter(date__lte=date_to)

    rows = []
    grand_total_hours = Decimal('0.00')
    for emp in staff_qs:
        emp_recs = records_qs.filter(user=emp)
        agg = emp_recs.aggregate(
            days_present=Count('id'),
            on_time_days=Count('id', filter=Q(status=AttendanceRecord.AttendanceStatus.ON_TIME)),
            late_days=Count('id', filter=Q(status=AttendanceRecord.AttendanceStatus.LATE)),
            total_hours=Sum('total_hours'),
        )
        total_hrs = agg['total_hours'] or Decimal('0.00')
        grand_total_hours += total_hrs
        rows.append({
            'employee_id': emp.employee_id or '—',
            'name': emp.display_name,
            'department': emp.department or '—',
            'days_present': agg['days_present'] or 0,
            'on_time_days': agg['on_time_days'] or 0,
            'late_days': agg['late_days'] or 0,
            'total_hours': f"{total_hrs:.2f}",
        })

    if export_format == 'pdf':
        return render(
            request,
            'attendance/payroll_report_pdf.html',
            {
                'rows': rows,
                'selected_department': selected_department or 'All Departments',
                'date_from': date_from,
                'date_to': date_to,
                'grand_total_hours': f"{grand_total_hours:.2f}",
                'generated_at': timezone.localtime(timezone.now()),
                'generated_by': request.user.display_name,
            },
        )

    dept_slug = (selected_department or 'all_departments').lower().replace(' ', '_')
    filename = f"payroll_report_{dept_slug}_{timezone.localdate().isoformat()}.csv"
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)
    writer.writerow([
        'Employee ID',
        'Employee Name',
        'Department',
        'Days Present',
        'On-Time Days',
        'Late Days',
        'Total Hours Rendered',
    ])
    for row in rows:
        writer.writerow([
            row['employee_id'],
            row['name'],
            row['department'],
            row['days_present'],
            row['on_time_days'],
            row['late_days'],
            row['total_hours'],
        ])
    return response
