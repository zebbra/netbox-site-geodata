import json

from django.apps import apps
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext
from netbox.config import get_config
from netbox.plugins.templates import PluginTemplateExtension

from .results import describe, recall_for_site


class SiteGeodataHeadExtension(PluginTemplateExtension):
    def head(self):
        endpoint = reverse("plugins:netbox_site_geodata:geocode")
        # Version in the URL: browsers must not use a cached script with a newer backend
        version = apps.get_app_config("netbox_site_geodata").version
        script_src = f'{static("netbox_site_geodata/site_geocode.js")}?v={version}'
        # "<" must not end the script element
        endpoint_literal, maps_literal = (
            json.dumps(value).replace("<", "\\u003c") for value in (endpoint, get_config().MAPS_URL or "")
        )
        return (
            f"<script>window.NETBOX_SITE_GEODATA_ENDPOINT = {endpoint_literal};"
            f"window.NETBOX_SITE_GEODATA_MAPS_URL = {maps_literal};</script>"
            f"<script src=\"{script_src}\" defer></script>"
        )


class SiteGeodataResultExtension(PluginTemplateExtension):
    """Small text with the last result. site_geocode.js moves it below the GPS coordinates."""

    models = ["dcim.site"]

    def left_page(self):
        entry, saved = recall_for_site(self.context["object"], self.context["request"].user)
        if not entry:
            return ""
        return format_html(
            '<div id="geodata-last-result" class="text-muted small" data-label="{}" hidden>{}</div>',
            gettext("GPS coordinates"),
            describe(entry, saved),
        )


template_extensions = [SiteGeodataHeadExtension, SiteGeodataResultExtension]
