"""
Remembered lookup results in the NetBox cache: by address, so that bulk lookups do not search the same addresses
again, and by coordinates, to show on the site where they come from.
Answers fetched by a browser come from the user: only this user gets them back.
"""

import hashlib
import json
import re

from django.apps import apps
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from netbox.plugins import get_plugin_config

from .regions import provider_names
from .services import address_variants


def _timeout() -> int:
    return int(get_plugin_config("netbox_site_geodata", "cache_days", 30) * 86400)


def _keys(user, *parts) -> tuple[str, str]:
    """Key for all users and key for this user."""
    version = apps.get_app_config("netbox_site_geodata").version  # the match rules may change
    digest = hashlib.sha256(json.dumps([version, *parts]).encode()).hexdigest()
    return f"netbox_site_geodata:result:{digest}", f"netbox_site_geodata:result:{digest}:{user.pk}"


def _address_parts(address: str, names: list[str] | None) -> tuple:
    """Same for buildings at the same address: without the building name, case, commas and line ends do not matter."""
    words = re.split(r"[\s,]+", address_variants(address)[-1].casefold())
    return "address", names, [word for word in words if word]


def _coordinate_parts(latitude, longitude) -> tuple:
    return "coordinates", f"{float(latitude):.6f}", f"{float(longitude):.6f}"


def _get(user, *parts) -> dict | None:
    """The newer entry of the shared and the own one."""
    if not _timeout():
        return None
    entries = [entry for key in _keys(user, *parts) if (entry := cache.get(key))]
    return max(entries, key=lambda entry: entry["data"]["cached"], default=None)


def remember(address: str, names: list[str] | None, user, status: int, data: dict, from_browser: bool):
    """names: the providers that were allowed for this search, None for all."""
    if not (timeout := _timeout()):
        return
    entry = {"status": status, "data": {**data, "cached": timezone.now().isoformat()}}
    cache.set(_keys(user, *_address_parts(address, names))[from_browser], entry, timeout)
    if status == 200:
        cache.set(_keys(user, *_coordinate_parts(data["latitude"], data["longitude"]))[from_browser], entry, timeout)


def recall(address: str, names: list[str] | None, user) -> dict | None:
    return _get(user, *_address_parts(address, names))


def recall_for_site(site, user) -> tuple[dict | None, bool]:
    """The result behind the saved coordinates, else the last one for the address; and whether it is saved."""
    has_coordinates = site.latitude is not None and site.longitude is not None
    if has_coordinates and (entry := _get(user, *_coordinate_parts(site.latitude, site.longitude))):
        return entry, True
    if not site.physical_address:
        return None, False
    entry = recall(site.physical_address, provider_names(site.region), user)
    # The coordinates are there, so an unsuccessful search does not matter any more
    if entry and entry["status"] != 200 and has_coordinates:
        entry = None
    return entry, False


def describe(entry: dict, saved: bool) -> str:
    data = entry["data"]
    date = timezone.localtime(parse_datetime(data["cached"])).strftime("%Y-%m-%d %H:%M")
    if entry["status"] != 200:
        return f"Last search: not found (searched at: {', '.join(data['providers'])}), {date}"
    text = data["label"] or "coordinates without address"
    if data["attribution"]:
        text += f" ({data['attribution']})"
    if saved:
        return f"Found: {text}, {date}"
    return f"Last search, not saved: {data['latitude']}, {data['longitude']}, {text}, {date}"
