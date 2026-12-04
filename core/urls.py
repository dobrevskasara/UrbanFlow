from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("trip/", views.trip, name="trip"),
    path("parkings/", views.parkings, name="parkings"),
    path("profile/", views.profile, name="profile"),
    path("reports/", views.reports, name="reports"),
    path("reports/<int:pk>/edit/", views.edit_report, name="edit_report"),
    path("reports/<int:pk>/delete/", views.delete_report, name="delete_report"),
    path("reports/<int:pk>/status/", views.set_report_status, name="set_report_status"),
    path("reports/<int:pk>/confirm/", views.confirm_report, name="confirm_report"),
    path("reports/<int:pk>/remove-photo/", views.remove_report_photo, name="remove_report_photo"),
    path("users/", views.users_list, name="users"),
    path("users/<int:pk>/role/", views.set_role, name="set_role"),
    path("api/reports/", views.api_reports, name="api_reports"),
    path("api/route/", views.api_route, name="api_route"),
    path("api/weather/", views.api_weather, name="api_weather"),
    path("api/cameras/", views.api_cameras, name="api_cameras"),
    path("api/cameras/<int:pk>/image/", views.camera_image, name="camera_image"),
    path("accounts/signup/", views.signup, name="signup"),
]