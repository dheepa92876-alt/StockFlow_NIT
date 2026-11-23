from django.shortcuts import render


def home(request):
    """Factory operations dashboard & home page."""
    return render(request, "home.html")
