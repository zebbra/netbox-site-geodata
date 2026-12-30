PLUGINS = ["netbox_site_geodata"]
PLUGINS_CONFIG = {
    "netbox_site_geodata": {
        "region_providers": {"switzerland": ["geoadmin", "nominatim"], "abroad": ["nominatim"]},
    }
}
