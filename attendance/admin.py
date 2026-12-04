from django.contrib import admin
from .models import AttendanceAuditLog, AttendanceRecord, LeaveRequest, WorkShift


@admin.register(WorkShift)
class WorkShiftAdmin(admin.ModelAdmin):
    list_display = ('name', 'start_time', 'end_time', 'grace_period_minutes', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name',)


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ('user', 'date', 'shift', 'clock_in', 'clock_out', 'total_hours', 'status', 'work_mode', 'is_verified')
    list_filter = ('status', 'work_mode', 'is_verified', 'date')
    list_select_related = ('user', 'shift')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__employee_id')
    date_hierarchy = 'date'


@admin.register(AttendanceAuditLog)
class AttendanceAuditLogAdmin(admin.ModelAdmin):
    list_display = ('attendance', 'action', 'performed_by', 'created_at')
    list_filter = ('action', 'created_at')
    list_select_related = ('attendance', 'attendance__user', 'performed_by')
    search_fields = ('attendance__user__username', 'remarks')


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ('user', 'leave_type', 'start_date', 'end_date', 'status', 'reviewed_by', 'created_at')
    list_filter = ('status', 'leave_type', 'start_date')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'reason')
