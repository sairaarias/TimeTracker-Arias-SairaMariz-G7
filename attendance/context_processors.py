from datetime import timedelta
from django.urls import reverse
from django.utils import timezone


def notifications_context(request):
    """Provide active notifications for the navbar bell dropdown."""
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {'tt_notifications': [], 'tt_notifications_count': 0}

    from .models import AttendanceRecord, LeaveRequest

    notifications = []
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)

    missed_clockouts = AttendanceRecord.objects.filter(
        user=request.user,
        date__lt=today,
        clock_out__isnull=True,
    ).order_by('-date')[:3]

    for rec in missed_clockouts:
        when = 'yesterday' if rec.date == yesterday else f"on {rec.date.strftime('%b %d, %Y')}"
        notifications.append({
            'message_prefix': f'You forgot to clock out {when}. Please check your ',
            'link_text': 'attendance history',
            'link_url': reverse('my_attendance_list'),
            'message_suffix': ' or ask an admin to correct it.',
            'type': 'warning',
        })

    if request.user.is_admin_role:
        pending_qs = LeaveRequest.objects.filter(status=LeaveRequest.RequestStatus.PENDING)
        if request.user.department:
            pending_qs = pending_qs.filter(user__department__iexact=request.user.department)
        pending_count = pending_qs.count()
        if pending_count > 0:
            dept_label = request.user.department or 'all departments'
            notifications.append({
                'message_prefix': f'{pending_count} pending leave request(s) in {dept_label}. Review in ',
                'link_text': 'Admin Panel',
                'link_url': reverse('admin_dashboard'),
                'message_suffix': '.',
                'type': 'info',
            })

    return {
        'tt_notifications': notifications,
        'tt_notifications_count': len(notifications),
    }
