from django.urls import path

from .views import HealthView, PlanView, SuggestView

urlpatterns = [
    path("health/", HealthView.as_view()),
    path("geocode/", SuggestView.as_view()),
    path("plan/", PlanView.as_view()),
]
