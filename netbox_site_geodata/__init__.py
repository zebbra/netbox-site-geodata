from netbox.plugins import PluginConfig


class NetboxSiteGeodataPluginConfig(PluginConfig):
    name = "netbox_site_geodata"
    verbose_name = "NetBox Site Geodata"
    description = "Fetch and populate site coordinates from the physical address"
    version = "0.7.0"
    base_url = "site-geodata"
    min_version = "3.5.0"
    author = "Simon Obi, Stefan Grosser"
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
                    "addressdetails": 1,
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
        # Who asks the providers, in this order: the NetBox server ("backend") and/or the user's "browser"
        "fetch_order": ["backend", "browser"],
        # Only for this plugin, e.g. {"https": "http://proxy.example.com:8080"}; default: HTTP_PROXIES of NetBox
        "proxies": None,
        # False accepts CA chains without Authority Key Identifier, as some TLS inspecting proxies send them
        "tls_strict": True,
        "user_agent": "netbox-site-geodata",
        "contact_email": "",
        "referer": "",
        # Region slug: providers in the order to ask, also for its child regions (the closest one counts).
        # Other sites: all providers. E.g. {"switzerland": ["geoadmin", "nominatim"], "abroad": ["nominatim"]}
        "region_providers": {},
        # Bulk lookup from the site list
        "bulk_interval": 1.5,  # seconds between requests, for all users together
        "bulk_max_sites": 500,
        # Remember results, also "not found": not searched again in bulk, shown on the site; 0 = off
        "cache_days": 30,
    }

    def ready(self):
        super().ready()
        from . import bulk

        bulk.add_bulk_action()


config = NetboxSiteGeodataPluginConfig
