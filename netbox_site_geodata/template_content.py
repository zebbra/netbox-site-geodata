import json

from django.apps import apps
from django.templatetags.static import static
from django.urls import reverse
from netbox.plugins.templates import PluginTemplateExtension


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


template_extensions = [SiteGeodataHeadExtension]
