from django.urls import path
from . import views

urlpatterns = [
    path('clock/', views.clock_page_view, name='clock_page'),
    path('clock-in/', views.clock_in_view, name='clock_in'),
    path('clock-out/', views.clock_out_view, name='clock_out'),
    path('my-logs/', views.my_attendance_list_view, name='my_attendance_list'),
    path('leave/', views.leave_requests_view, name='leave_requests'),
    path('leave/<int:pk>/review/', views.review_leave_request_view, name='review_leave_request'),
    path('export-payroll/', views.export_payroll_report_view, name='export_payroll_report'),
    path('<int:pk>/', views.attendance_detail_view, name='attendance_detail'),
    path('<int:pk>/edit/', views.attendance_edit_view, name='attendance_edit'),
    path('<int:pk>/delete/', views.attendance_delete_view, name='attendance_delete'),
]
