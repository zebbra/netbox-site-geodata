from netbox.plugins import PluginConfig


class NetboxSiteGeodataPluginConfig(PluginConfig):
    name = "netbox_site_geodata"
    verbose_name = "NetBox Site Geodata"
    description = "Fetch and populate site coordinates from the physical address"
    version = "0.1.2"
    base_url = "site-geodata"
    min_version = "3.5.0"
    author = "Simon Obi"
    default_settings = {
        "providers": [
            {
                "name": "geoadmin",
                "url": "https://api3.geo.admin.ch/rest/services/ech/SearchServer",
                "method": "GET",
                "params": {
                    "type": "locations",
                    "searchText": "{address}",
                    "origins": "address",
                    "sr": 4326,
                    "limit": 1,
                },
                "lat_jmespath": "results[0].attrs.lat || results[0].attrs.y",
                "lon_jmespath": "results[0].attrs.lon || results[0].attrs.x",
            },
            {
                "name": "nominatim",
                "url": "https://nominatim.openstreetmap.org/search",
                "method": "GET",
                "params": {
                    "q": "{address}",
                    "format": "jsonv2",
                    "limit": 1,
                },
                "lat_jmespath": "[0].lat",
                "lon_jmespath": "[0].lon",
            },
        ],
        # Legacy keys remain supported for compatibility.
        "geocoding_providers": ["geoadmin", "nominatim"],
        "geoadmin_url": "https://api3.geo.admin.ch/rest/services/ech/SearchServer",
        "nominatim_url": "https://nominatim.openstreetmap.org/search",
        "request_timeout": 8,
        "connect_timeout": 1,
        # Let the browser ask the providers if the NetBox server cannot reach them
        "browser_fallback": True,
        "user_agent": "netbox-site-geodata",
        "contact_email": "",
        "referer": "",
        "script_batch_size": 100,
        "script_sleep_seconds": 1,
    }


config = NetboxSiteGeodataPluginConfig
