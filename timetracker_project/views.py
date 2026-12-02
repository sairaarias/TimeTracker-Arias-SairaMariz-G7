from django.shortcuts import render


def custom_403_view(request, exception=None):
    """Custom 403 Forbidden page with TimeTracker branding."""
    return render(request, '403.html', {'exception': str(exception) if exception else ''}, status=403)


def custom_404_view(request, exception=None):
    """Custom 404 Not Found page without exposing debug tracebacks."""
    return render(request, '404.html', status=404)


def custom_500_view(request):
    """Standalone custom 500 Internal Server Error page."""
    return render(request, '500.html', status=500)
