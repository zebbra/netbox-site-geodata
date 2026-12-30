"""Look up the coordinates of many sites from the site list, with a preview."""

import logging
from decimal import Decimal, InvalidOperation

from dcim.filtersets import SiteFilterSet
from dcim.models import Site
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from netbox.object_actions import ObjectAction
from netbox.plugins import get_plugin_config
from utilities.views import ConditionalLoginRequiredMixin, register_model_view

from .results import bulk_names

logger = logging.getLogger(__name__)


def _stamp(site: Site) -> str:
    return site.last_updated.isoformat() if site.last_updated else ""


@register_model_view(Site, "bulk_geocode", path="geocode", detail=False)
class BulkGeocodeView(ConditionalLoginRequiredMixin, View):
    """
    POST from the site list: table of the sites, filled row by row by site_geocode.js.
    POST with _apply: save the ticked rows ("pk|latitude|longitude|last_updated").
    """

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.has_perm("dcim.change_site"):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return redirect("dcim:site_list")

    def post(self, request):
        return_url = request.POST.get("return_url") or ""
        if not url_has_allowed_host_and_scheme(return_url, allowed_hosts=None):
            return_url = reverse("dcim:site_list")
        sites = Site.objects.restrict(request.user, "change")
        if "_apply" in request.POST:
            self._apply(request, sites)
            return redirect(return_url)

        if request.POST.get("_all"):  # "select all N matching query" in the list
            sites = SiteFilterSet(request.GET, sites, request=request).qs.distinct()
        else:
            sites = sites.filter(pk__in=[pk for pk in request.POST.getlist("pk") if pk.isdigit()])
        limit = get_plugin_config("netbox_site_geodata", "bulk_max_sites", 500)
        sites = list(sites[: limit + 1])
        if not sites:
            messages.warning(request, "No sites selected.")
            return redirect(return_url)
        if len(sites) > limit:
            messages.error(request, f"More than {limit} sites selected, narrow the selection down.")
            return redirect(return_url)
        interval = get_plugin_config("netbox_site_geodata", "bulk_interval", 1.5)
        lookups = sum(bool(site.physical_address.strip()) for site in sites)
        return render(
            request,
            "netbox_site_geodata/bulk_geocode.html",
            {
                "rows": [{"site": site, "stamp": _stamp(site)} for site in sites],
                "providers": ", ".join(bulk_names()),
                "fallback_providers": ", ".join(bulk_names(fallback=True)),
                "interval": interval,
                "minutes": max(1, round(lookups * interval / 60)),
                "return_url": return_url,
            },
        )

    @staticmethod
    def _apply(request, sites):
        saved, skipped = 0, []
        for token in request.POST.getlist("apply"):
            try:
                pk, latitude, longitude, stamp = token.split("|")
                pk, latitude, longitude = int(pk), Decimal(latitude), Decimal(longitude)
            except (ValueError, InvalidOperation):
                skipped.append("invalid row")
                continue
            with transaction.atomic():
                site = sites.select_for_update(of=("self",)).filter(pk=pk).first()
                if site is None:
                    skipped.append(f"Site {pk}: not found or no permission")
                    continue
                if _stamp(site) != stamp:
                    skipped.append(f"{site}: changed since the preview")
                    continue
                site.snapshot()
                site.latitude, site.longitude = latitude, longitude
                try:
                    site.full_clean()
                except ValidationError as exc:
                    skipped.append(f"{site}: {'; '.join(exc.messages)}")
                    continue
                site.save()
                saved += 1
        if saved:
            messages.success(request, f"Coordinates saved for {saved} site(s).")
        elif not skipped:
            messages.warning(request, "No rows ticked, nothing changed.")
        if skipped:
            more = f" and {len(skipped) - 10} more" if len(skipped) > 10 else ""
            messages.warning(request, f"Not saved: {', '.join(skipped[:10])}{more}")


class BulkGeocode(ObjectAction):
    """ "Get coordinates" under the site list."""

    name = "bulk_geocode"
    label = "Get coordinates"
    multi = True
    permissions_required = {"change"}
    template_name = "netbox_site_geodata/bulk_button.html"


def add_bulk_action():
    """
    NetBox has no API for adding bulk actions to core lists, so this extends the actions of the view.
    If the view changes, the bulk button is missing but the rest of the plugin works.
    """
    try:
        from dcim.views import SiteListView

        if BulkGeocode not in SiteListView.actions:
            SiteListView.actions = (*SiteListView.actions, BulkGeocode)
    except Exception:  # noqa: BLE001  any change in the core view
        logger.warning('Could not add "Get coordinates" to the site list')
