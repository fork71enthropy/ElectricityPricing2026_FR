from django.urls import path

from apps.data_collection import views

urlpatterns = [
    path("", views.live_dashboard, name="live_dashboard"),
    path("api/prices/", views.prices_api, name="prices_api"),
    path("api/live/", views.live_api, name="live_api"),
    path("api/advice/", views.advice_api, name="advice_api"),
]
