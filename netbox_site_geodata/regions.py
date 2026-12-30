"""Which providers are asked for a site: depends on its region, the same for the form and the bulk lookup."""

from netbox.plugins import get_plugin_config


def provider_names(region) -> list[str] | None:
    """In the order to ask, from the closest region in region_providers. None if there is none: all providers."""
    config = get_plugin_config("netbox_site_geodata", "region_providers", None) or {}
    if region is None or not config:
        return None
    ancestors = sorted(region.get_ancestors(include_self=True), key=lambda item: item.level, reverse=True)
    return next((list(config[item.slug]) for item in ancestors if item.slug in config), None)
