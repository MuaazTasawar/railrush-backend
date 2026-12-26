from django.urls import path

from .views import PasswordChangeView, ProfileView

urlpatterns = [
    path("me/", ProfileView.as_view(), name="me"),
    path("me/password/", PasswordChangeView.as_view(), name="me-password"),
]
