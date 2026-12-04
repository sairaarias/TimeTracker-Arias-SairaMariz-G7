from django.shortcuts import render, redirect
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import CustomUser
from .forms import RegistrationForm, LoginForm, UserProfileUpdateForm
from .decorators import admin_required, employee_required


def register_view(request):
    """
    Handles user account registration with validation and password hashing.
    """
    if request.user.is_authenticated:
        return redirect('dashboard_redirect')

    if request.method == 'POST':
        form = RegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            messages.success(
                request,
                f"Account for '{user.username}' created successfully! You may now sign in."
            )
            return redirect('login')
        else:
            messages.error(request, "Registration failed. Please check the form errors below.")
    else:
        form = RegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
    """
    Handles user login using username or email with password verification.
    """
    if request.user.is_authenticated:
        return redirect('dashboard_redirect')

    next_url = request.POST.get('next') or request.GET.get('next', '')

    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            user = form.user
            auth_login(request, user)
            messages.success(request, f"Welcome back, {user.display_name}!")

            if next_url and url_has_allowed_host_and_scheme(
                url=next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            if user.is_admin_role:
                return redirect('admin_dashboard')
            return redirect('employee_dashboard')
        else:
            messages.error(request, "Invalid credentials. Please verify your username/email and password.")
    else:
        form = LoginForm()

    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


@login_required
@require_POST
def logout_view(request):
    """
    Logs out the current authenticated user via POST only (CSRF-protected) and clears session data.
    """
    auth_logout(request)
    messages.info(request, "You have been logged out successfully.")
    return redirect('login')


@login_required
def dashboard_redirect_view(request):
    """
    Directs the authenticated user to their role-specific dashboard.
    """
    if request.user.is_admin_role:
        return redirect('admin_dashboard')
    return redirect('employee_dashboard')


@login_required
@admin_required
def admin_dashboard_view(request):
    """
    Role-Based Dashboard for Administrators, filtered by the admin's department.
    Protected so employees cannot access it.
    """
    from attendance.models import AttendanceRecord, LeaveRequest

    today = timezone.localdate()
    admin_department = (request.user.department or '').strip()
    selected_department = admin_department or request.GET.get('department', '').strip()

    staff_qs = CustomUser.objects.filter(role=CustomUser.Role.EMPLOYEE)
    admins_qs = CustomUser.objects.filter(role=CustomUser.Role.ADMIN)
    users_qs = CustomUser.objects.all()
    records_qs = AttendanceRecord.objects.select_related('user', 'shift')
    leave_qs = LeaveRequest.objects.select_related('user')

    if selected_department:
        staff_qs = staff_qs.filter(department__iexact=selected_department)
        admins_qs = admins_qs.filter(department__iexact=selected_department)
        users_qs = users_qs.filter(department__iexact=selected_department)
        records_qs = records_qs.filter(user__department__iexact=selected_department)
        leave_qs = leave_qs.filter(user__department__iexact=selected_department)

    today_records = records_qs.filter(date=today)
    total_staff = staff_qs.count()
    admins_count = admins_qs.count()
    present_today = today_records.count()
    pending_clockout = today_records.filter(clock_out__isnull=True).count()
    recent_attendance = records_qs.order_by('-date', '-clock_in')[:10]
    department_employees = staff_qs.order_by('first_name', 'last_name', 'username')
    recent_users = users_qs.order_by('-date_joined')[:5]
    leave_requests = leave_qs.order_by('-created_at')[:10]

    all_departments = []
    if not admin_department:
        all_departments = (
            CustomUser.objects.exclude(department__isnull=True)
            .exclude(department__exact='')
            .values_list('department', flat=True)
            .distinct()
            .order_by('department')
        )

    context = {
        'admin_department': admin_department,
        'selected_department': selected_department,
        'all_departments': all_departments,
        'total_staff': total_staff,
        'admins_count': admins_count,
        'department_employees': department_employees,
        'recent_users': recent_users,
        'present_today': present_today,
        'pending_clockout': pending_clockout,
        'recent_attendance': recent_attendance,
        'leave_requests': leave_requests,
        'today': today,
    }
    return render(request, 'accounts/admin_dashboard.html', context)


@login_required
@employee_required
def employee_dashboard_view(request):
    """
    Role-Based Dashboard for Employees / Staff.
    Shows live clock, today's attendance status, and recent attendance history.
    """
    from datetime import timedelta
    from attendance.models import AttendanceRecord
    from attendance.forms import ClockInForm, ClockOutForm

    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    today_record = AttendanceRecord.objects.filter(user=request.user, date=today).select_related('shift').first()
    recent_records = AttendanceRecord.objects.filter(user=request.user).select_related('shift').order_by('-date', '-clock_in')[:5]
    total_hours = AttendanceRecord.objects.filter(user=request.user).aggregate(total=Sum('total_hours'))['total'] or 0
    hours_this_week = (
        AttendanceRecord.objects.filter(user=request.user, date__gte=week_start, date__lte=today)
        .aggregate(total=Sum('total_hours'))['total']
        or 0
    )
    last_6_records = AttendanceRecord.objects.filter(user=request.user).order_by('-date', '-clock_in')[:6]
    late_days_last_6 = sum(1 for r in last_6_records if r.status == AttendanceRecord.AttendanceStatus.LATE)
    days_present = AttendanceRecord.objects.filter(user=request.user).count()

    clock_in_form = None
    clock_out_form = None
    if today_record is None:
        clock_in_form = ClockInForm(user=request.user)
    elif not today_record.is_clocked_out:
        clock_out_form = ClockOutForm(record=today_record)

    context = {
        'employee': request.user,
        'today_record': today_record,
        'clock_in_form': clock_in_form,
        'clock_out_form': clock_out_form,
        'recent_records': recent_records,
        'total_hours': total_hours,
        'hours_this_week': hours_this_week,
        'late_days_last_6': late_days_last_6,
        'days_present': days_present,
    }
    return render(request, 'accounts/employee_dashboard.html', context)


@login_required
def profile_view(request):
    """
    Displays and updates the logged-in user's profile.
    Ensures users can only view/edit their own profile.
    """
    if request.method == 'POST':
        full_name = (request.POST.get('full_name') or '').strip()
        department = (request.POST.get('department') or '').strip()
        email = (request.POST.get('email') or '').strip()

        if not full_name or not email:
            messages.error(request, 'Full name and email are required.')
        elif CustomUser.objects.filter(email__iexact=email).exclude(pk=request.user.pk).exists():
            messages.error(request, 'An account with this email address is already registered.')
        else:
            parts = full_name.split(None, 1)
            request.user.first_name = parts[0]
            request.user.last_name = parts[1] if len(parts) > 1 else ''
            request.user.department = department
            request.user.email = email
            request.user.save()
            messages.success(request, 'Your profile details have been saved.')
            return redirect('profile')

    return render(request, 'accounts/profile.html', {'user_obj': request.user})


@login_required
def edit_profile_view(request):
    """
    Allows the logged-in user to update their personal details and profile photo.
    Users can only update their own profile.
    """
    if request.method == 'POST':
        form = UserProfileUpdateForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile details have been updated successfully.")
            return redirect('profile')
        else:
            messages.error(request, "Unable to update profile. Please correct the highlighted errors.")
    else:
        form = UserProfileUpdateForm(instance=request.user)

    return render(request, 'accounts/edit_profile.html', {'form': form})
