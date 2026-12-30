import json

from django.apps import apps
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.html import format_html
from django.utils.translation import gettext
from netbox.plugins.templates import PluginTemplateExtension

from .results import recall_for_site


class SiteGeodataHeadExtension(PluginTemplateExtension):
    def head(self):
        endpoint = reverse("plugins:netbox_site_geodata:geocode")
        # Version in the URL: browsers must not use a cached script with a newer backend
        version = apps.get_app_config("netbox_site_geodata").version
        script_src = f'{static("netbox_site_geodata/site_geocode.js")}?v={version}'
        endpoint_literal = json.dumps(endpoint)
        return (
            f"<script>window.NETBOX_SITE_GEODATA_ENDPOINT = {endpoint_literal};</script>"
            f"<script src=\"{script_src}\" defer></script>"
        )


class SiteGeodataResultExtension(PluginTemplateExtension):
    """Small text with the last result. site_geocode.js moves it below the GPS coordinates."""

    models = ["dcim.site"]

    def left_page(self):
        entry, saved = recall_for_site(self.context["object"], self.context["request"].user)
        if not entry:
            return ""
        data = entry["data"]
        if entry["status"] != 200:
            text = f"Last search: not found (searched at: {', '.join(data['providers'])})"
        else:
            text = data["label"] or "coordinates without address"
            if data["attribution"]:
                text += f" ({data['attribution']})"
            if saved:
                text = f"Found: {text}"
            else:
                text = f"Last search, not saved: {data['latitude']}, {data['longitude']}, {text}"
        date = timezone.localtime(parse_datetime(data["cached"])).strftime("%Y-%m-%d %H:%M")
        return format_html(
            '<div id="geodata-last-result" class="text-muted small" data-label="{}" hidden>{}, {}</div>',
            gettext("GPS coordinates"),
            text,
            date,
        )


template_extensions = [SiteGeodataHeadExtension, SiteGeodataResultExtension]
