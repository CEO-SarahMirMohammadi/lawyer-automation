from django.urls import path

from apps.accounts import views

urlpatterns = [
    path("Login", views.client_login, name="client_login"),
    path("LawyerLogin", views.lawyer_login, name="lawyer_login"),
    path("Lawyer2FASetup", views.lawyer_totp_setup, name="lawyer_totp_setup"),
    path("Logout", views.logout_view, name="logout"),
]
