from django.urls import path

from .views import GeocodeSiteAddressView

app_name = "netbox_site_geodata"

urlpatterns = [
    path("geocode/", GeocodeSiteAddressView.as_view(), name="geocode"),
]
