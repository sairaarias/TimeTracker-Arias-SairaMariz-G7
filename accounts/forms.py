import os
import re

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import CustomUser
from .utils import extract_coordinates_from_map_link

MAX_PHOTO_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB
ALLOWED_PHOTO_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
CONTACT_NUMBER_RE = re.compile(r'^[0-9+\-\s()]{7,20}$')


def _validate_profile_photo(photo):
    if not photo:
        return photo
    ext = os.path.splitext(photo.name)[1].lower()
    if ext not in ALLOWED_PHOTO_EXTENSIONS:
        raise ValidationError('Unsupported image format. Please upload a JPG, PNG, WEBP, or GIF file.')
    if getattr(photo, 'size', 0) > MAX_PHOTO_SIZE_BYTES:
        raise ValidationError('Profile photo file size must not exceed 2 MB.')
    return photo


def _validate_contact_number(contact_number):
    cleaned = (contact_number or '').strip()
    if not cleaned:
        return None
    if not CONTACT_NUMBER_RE.match(cleaned):
        raise ValidationError('Please enter a valid contact number (7–20 digits; +, -, spaces, and parentheses allowed).')
    return cleaned


class RegistrationForm(forms.ModelForm):
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter a secure password (min. 8 characters)',
            'autocomplete': 'new-password'
        }),
        min_length=8,
        help_text="Password must contain at least 8 characters and not be too common or purely numeric."
    )
    password_confirm = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Re-enter your password',
            'autocomplete': 'new-password'
        })
    )

    class Meta:
        model = CustomUser
        fields = [
            'username',
            'email',
            'first_name',
            'last_name',
            'role',
            'employee_id',
            'department',
            'contact_number',
            'workplace_map_link',
            'profile_photo',
        ]
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. jdelacruz'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'e.g. juan@school.edu'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Juan'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Dela Cruz'}),
            'role': forms.Select(attrs={'class': 'form-select'}),
            'employee_id': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. EMP-2026-001'}),
            'department': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. High School Faculty / HR'}),
            'contact_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. +63 912 345 6789'}),
            'workplace_map_link': forms.URLInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. https://www.google.com/maps/@10.3157,123.8854,17z',
            }),
            'profile_photo': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].required = True
        self.fields['email'].required = True
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        self.fields['role'].required = True

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        if not username:
            raise ValidationError("Username is required.")
        if CustomUser.objects.filter(username__iexact=username).exists():
            raise ValidationError("A user with this username already exists.")
        return username

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            raise ValidationError("Email address is required.")
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address is already registered.")
        return email

    def clean_first_name(self):
        first_name = (self.cleaned_data.get('first_name') or '').strip()
        if not first_name:
            raise ValidationError("First name is required.")
        return first_name

    def clean_last_name(self):
        last_name = (self.cleaned_data.get('last_name') or '').strip()
        if not last_name:
            raise ValidationError("Last name is required.")
        return last_name

    def clean_employee_id(self):
        employee_id = (self.cleaned_data.get('employee_id') or '').strip()
        if not employee_id:
            return None
        if CustomUser.objects.filter(employee_id__iexact=employee_id).exists():
            raise ValidationError("This Employee ID is already registered to another user.")
        return employee_id

    def clean_contact_number(self):
        return _validate_contact_number(self.cleaned_data.get('contact_number'))

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean_workplace_map_link(self):
        link = (self.cleaned_data.get('workplace_map_link') or '').strip()
        if not link:
            self._workplace_coords = None
            return None
        coords = extract_coordinates_from_map_link(link)
        if not coords:
            raise ValidationError(
                'Could not extract coordinates from this map link. '
                'Please paste a Google Maps or OpenStreetMap URL containing coordinates '
                '(e.g. https://www.google.com/maps/@10.3157,123.8854,17z).'
            )
        self._workplace_coords = coords
        return link

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        password_confirm = cleaned_data.get('password_confirm')

        if password and password_confirm:
            if password != password_confirm:
                self.add_error('password_confirm', "Passwords do not match. Please re-enter.")
            else:
                temp_user = CustomUser(
                    username=cleaned_data.get('username') or '',
                    email=cleaned_data.get('email') or '',
                    first_name=cleaned_data.get('first_name') or '',
                    last_name=cleaned_data.get('last_name') or '',
                )
                try:
                    validate_password(password, user=temp_user)
                except ValidationError as exc:
                    self.add_error('password', exc)
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        coords = getattr(self, '_workplace_coords', None)
        if coords:
            user.workplace_latitude, user.workplace_longitude = coords
        if commit:
            user.save()
        return user


class LoginForm(forms.Form):
    username = forms.CharField(
        label="Username or Email",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your username or email',
            'autocomplete': 'username'
        })
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password'
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        login_input = (cleaned_data.get('username') or '').strip()
        password = cleaned_data.get('password')

        if login_input and password:
            user_obj = None
            if '@' in login_input:
                try:
                    user_match = CustomUser.objects.get(email__iexact=login_input)
                    user_obj = authenticate(username=user_match.username, password=password)
                except CustomUser.DoesNotExist:
                    user_obj = None
            else:
                user_obj = authenticate(username=login_input, password=password)

            if user_obj is None:
                raise ValidationError("Invalid username/email or password. Please verify your credentials and try again.")
            if not user_obj.is_active:
                raise ValidationError("This account is currently disabled. Please contact your administrator.")

            self.user = user_obj
        return cleaned_data


class UserProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = [
            'first_name',
            'last_name',
            'email',
            'contact_number',
            'department',
            'employee_id',
            'profile_photo',
        ]
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'contact_number': forms.TextInput(attrs={'class': 'form-control'}),
            'department': forms.TextInput(attrs={'class': 'form-control'}),
            'employee_id': forms.TextInput(attrs={'class': 'form-control', 'readonly': 'readonly'}),
            'profile_photo': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        self.fields['email'].required = True
        # Server-side enforcement: users cannot alter admin-managed Employee ID via POST tampering
        self.fields['employee_id'].disabled = True

    def clean_first_name(self):
        first_name = (self.cleaned_data.get('first_name') or '').strip()
        if not first_name:
            raise ValidationError("First name cannot be blank.")
        return first_name

    def clean_last_name(self):
        last_name = (self.cleaned_data.get('last_name') or '').strip()
        if not last_name:
            raise ValidationError("Last name cannot be blank.")
        return last_name

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        current_user = self.instance
        if CustomUser.objects.filter(email__iexact=email).exclude(pk=current_user.pk).exists():
            raise ValidationError("This email is already taken by another account.")
        return email

    def clean_contact_number(self):
        return _validate_contact_number(self.cleaned_data.get('contact_number'))

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean_workplace_map_link(self):
        link = (self.cleaned_data.get('workplace_map_link') or '').strip()
        if not link:
            self._workplace_coords = None
            return None
        coords = extract_coordinates_from_map_link(link)
        if not coords:
            raise ValidationError(
                'Could not extract coordinates from this map link. '
                'Please paste a Google Maps or OpenStreetMap URL containing coordinates '
                '(e.g. https://www.google.com/maps/@10.3157,123.8854,17z).'
            )
        self._workplace_coords = coords
        return link
