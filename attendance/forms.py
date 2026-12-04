from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import AttendanceRecord, LeaveRequest, WorkShift


class ClockInForm(forms.ModelForm):
    """Form used by employees to clock in for the current day."""

    shift = forms.ModelChoiceField(
        queryset=WorkShift.objects.filter(is_active=True),
        empty_label='Select a work shift...',
        widget=forms.Select(attrs={'class': 'form-select'}),
        label='Work Shift',
    )

    class Meta:
        model = AttendanceRecord
        fields = ['shift', 'work_mode', 'notes']
        widgets = {
            'work_mode': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 2,
                    'placeholder': 'Optional: add your shift plan, class schedule, or location note...',
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['shift'].required = True
        self.fields['work_mode'].required = True

    def clean(self):
        cleaned_data = super().clean()
        if self.user is not None:
            today = timezone.localdate()
            if AttendanceRecord.objects.filter(user=self.user, date=today).exists():
                raise ValidationError(
                    'You have already logged an attendance record for today. '
                    'Only one attendance entry per day is permitted.'
                )
        return cleaned_data


class ClockOutForm(forms.Form):
    """Form used by employees to complete their active shift by clocking out."""

    notes = forms.CharField(
        required=False,
        label='End-of-Shift Notes (Optional)',
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Optional: summarize completed tasks or remarks before clocking out...',
            }
        ),
    )

    def __init__(self, *args, record=None, **kwargs):
        self.record = record
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        if self.record is None:
            raise ValidationError('No active clock-in record found for today. Please clock in first.')
        if self.record.is_clocked_out:
            raise ValidationError('You have already clocked out for today.')
        if timezone.now() <= self.record.clock_in:
            raise ValidationError('Clock-out time must be later than your clock-in time.')
        return cleaned_data


class EmployeeAttendanceUpdateForm(forms.ModelForm):
    """Allows an employee to update work mode and notes on their own unverified record."""

    class Meta:
        model = AttendanceRecord
        fields = ['work_mode', 'notes']
        widgets = {
            'work_mode': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Enter your updated shift notes or explanation...',
                }
            ),
        }

    def clean_notes(self):
        notes = (self.cleaned_data.get('notes') or '').strip()
        if len(notes) < 3:
            raise ValidationError('Please provide shift notes (at least 3 characters) when updating a record.')
        return notes

    def clean(self):
        cleaned_data = super().clean()
        if self.instance and self.instance.is_verified:
            raise ValidationError(
                'This attendance record has been verified by an administrator and can no longer be edited.'
            )
        return cleaned_data


class LeaveRequestForm(forms.ModelForm):
    """Form for employees/staff to file leave or excuse requests."""

    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'start_date', 'end_date', 'reason']
        widgets = {
            'leave_type': forms.Select(attrs={'class': 'form-select'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'reason': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Briefly explain your request',
                }
            ),
        }
