from django.urls import path

from .views import LoginView, LogoutAllView, RefreshView, RegisterView

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/", LoginView.as_view(), name="login"),
    path("refresh/", RefreshView.as_view(), name="refresh"),
    path("logout-all/", LogoutAllView.as_view(), name="logout-all"),
]
