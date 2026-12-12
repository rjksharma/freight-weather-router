from django.urls import path
from .views import AnalyzeRoutesView, HealthCheckView, SuggestAddressView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("suggest/", SuggestAddressView.as_view(), name="suggest-address"),
    path("analyze/", AnalyzeRoutesView.as_view(), name="analyze-routes"),
]
