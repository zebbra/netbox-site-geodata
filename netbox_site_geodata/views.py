import json

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.cache import cache
from django.http import JsonResponse
from django.views import View
from netbox.plugins import get_plugin_config

from .services import (
    GeocodingError,
    NoGeocodingResultError,
    ProviderUnreachableError,
    address_variants,
    geocode_address,
    get_browser_lookups,
    get_fetch_order,
    read_browser_response,
)


class GeocodeSiteAddressView(PermissionRequiredMixin, View):
    """
    POST {address}: coordinates, or {browser_lookups, backend_next} if the browser has to ask.
    POST {address, provider, payload}: coordinates from a provider response fetched by the browser.
    POST {address, source: "backend"}: ask from the server, after the browser found nothing.
    With bulk: true only bulk_providers are asked, and 429 is returned if it is too early for the next request.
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

        names = None
        if data.get("bulk"):
            names = get_plugin_config("netbox_site_geodata", "bulk_providers", ["geoadmin"])
            # Every address variant can be a request
            interval = get_plugin_config("netbox_site_geodata", "bulk_interval", 1.5) * len(address_variants(address))
            if "payload" not in data and not cache.add("netbox_site_geodata:bulk", True, interval):
                return JsonResponse({"error": "Too early for the next request"}, status=429)

        try:
            if "payload" in data:
                result = read_browser_response(address, data.get("provider"), data["payload"])
            elif data.get("source") == "backend":
                # The browser was first and found nothing
                if "backend" not in get_fetch_order():
                    raise GeocodingError("The NetBox server may not ask the providers")
                result = geocode_address(address, names=names)
            else:
                result = self._start(address, names)
                if isinstance(result, dict):
                    return JsonResponse(result)
        except NoGeocodingResultError as exc:
            return JsonResponse({"error": str(exc), "providers": exc.providers}, status=404)
        except GeocodingError as exc:
            return JsonResponse({"error": str(exc)}, status=502)

        return JsonResponse(
            {
                "latitude": str(result.latitude),
                "longitude": str(result.longitude),
                "label": result.label,
                "attribution": result.attribution,
            }
        )

    @staticmethod
    def _start(address, names):
        """Coordinates, or the requests for the browser."""
        order = get_fetch_order()
        if order[0] == "browser":
            backend_next = "backend" in order
            if lookups := get_browser_lookups(address, names=names):
                return {"browser_lookups": lookups, "backend_next": backend_next}
            if not backend_next:
                raise GeocodingError("No provider can be asked by the browser")
            return geocode_address(address, names=names)

        try:
            return geocode_address(address, stop_if_unreachable="browser" in order, names=names)
        except ProviderUnreachableError as exc:
            if lookups := get_browser_lookups(address, exc.position, names):
                return {"browser_lookups": lookups, "backend_next": False}
            return geocode_address(address, names=names)

    @staticmethod
    def _get_data(request) -> dict:
        if request.content_type and request.content_type.startswith("application/json"):
            try:
                data = json.loads(request.body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {}
            return data if isinstance(data, dict) else {}
        return {"address": request.POST.get("address")}
