import json

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.http import JsonResponse
from django.views import View
from netbox.plugins import get_plugin_config

from .services import (
    GeocodingError,
    NoGeocodingResultError,
    ProviderUnreachableError,
    geocode_address,
    get_browser_lookups,
    read_browser_response,
)


class GeocodeSiteAddressView(PermissionRequiredMixin, View):
    """
    POST {address}: coordinates, or {browser_lookups} if the server cannot reach a provider.
    POST {address, provider, payload}: coordinates from a provider response fetched by the browser.
    """

    def has_permission(self):
        # The button is on the add and the edit form
        user = self.request.user
        return user.has_perm("dcim.add_site") or user.has_perm("dcim.change_site")

    def handle_no_permission(self):
        return JsonResponse({"error": "Permission denied"}, status=403)

    def post(self, request, *args, **kwargs):
        data = self._get_data(request)
        address = str(data.get("address") or "").strip()
        if not address:
            return JsonResponse({"error": "Address is empty"}, status=400)

        try:
            if "payload" in data:
                result = read_browser_response(address, data.get("provider"), data["payload"])
            else:
                browser_fallback = get_plugin_config("netbox_site_geodata", "browser_fallback", True)
                try:
                    result = geocode_address(address, stop_if_unreachable=browser_fallback)
                except ProviderUnreachableError as exc:
                    if lookups := get_browser_lookups(address, exc.position):
                        return JsonResponse({"browser_lookups": lookups})
                    result = geocode_address(address)
        except NoGeocodingResultError as exc:
            return JsonResponse({"error": str(exc)}, status=404)
        except GeocodingError as exc:
            return JsonResponse({"error": str(exc)}, status=502)

        return JsonResponse(
            {
                "latitude": str(result.latitude),
                "longitude": str(result.longitude),
                "label": result.label,
            }
        )

    @staticmethod
    def _get_data(request) -> dict:
        if request.content_type and request.content_type.startswith("application/json"):
            try:
                data = json.loads(request.body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {}
            return data if isinstance(data, dict) else {}
        return {"address": request.POST.get("address")}
