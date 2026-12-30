import logging
import re
import ssl
import time
import zlib
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple

import jmespath  # type: ignore[reportMissingImports]
import requests

from django.conf import settings
from django.core.cache import cache
from django.utils.html import strip_tags
from netbox.plugins import get_plugin_config
from requests.adapters import HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context
from utilities.proxy import resolve_proxies

from .matching import matches_swiss_label

logger = logging.getLogger(__name__)

# Used when a provider has no label_jmespath in its config
DEFAULT_LABEL_JMESPATH = {
    "geoadmin": "results[0].attrs.label",
    "nominatim": "[0].display_name",
}

# Used when a provider has no attribution in its config
DEFAULT_ATTRIBUTION = {
    "geoadmin": "© swisstopo",
    "nominatim": "© OpenStreetMap contributors",
}

# Shown to the user. Used when a provider has no title in its config
DEFAULT_TITLE = {"geoadmin": "swisstopo", "nominatim": "OpenStreetMap"}


class GeocodingError(Exception):
    pass


class NoGeocodingResultError(GeocodingError):
    def __init__(self, message: str, providers: list[str] | None = None):
        super().__init__(message)
        self.providers = providers or []  # who was asked


class ProviderUnreachableError(GeocodingError):
    def __init__(self, message: str, position: int = 0):
        super().__init__(message)
        self.position = position  # index in the provider list


class GeocodingResult(NamedTuple):
    latitude: Decimal
    longitude: Decimal
    label: str  # address the provider matched, may be empty
    attribution: str = ""
    source: str = ""  # title of the provider


# geoadmin answers 400 if there are more words
GEOADMIN_MAX_WORDS = 10
SWITZERLAND = {"switzerland", "schweiz", "suisse", "svizzera", "svizra", "ch"}

# Skip an unreachable provider for a while instead of running into the timeout on every click
UNREACHABLE_CACHE_SECONDS = 900

# Seconds between two requests, for all users together. Used when a provider has no min_interval in its config.
# Nominatim: https://operations.osmfoundation.org/policies/nominatim/
DEFAULT_MIN_INTERVAL = {"nominatim": 1}


def address_variants(address: str) -> list[str]:
    """
    The address, and the address without its first line if that is a building name: no digit in it, and still
    a street with number and a city with postal code on lines of their own.
    """
    address = address.strip()
    lines = [line.strip() for line in address.splitlines() if line.strip()]
    if len(lines) < 3 or any(c.isdigit() for c in lines[0]):
        return [address]
    if sum(any(c.isdigit() for c in line) for line in lines[1:]) < 2:
        return [address]
    return [address, "\n".join(lines[1:])]


def _title(provider: dict) -> str:
    name = provider.get("name", "unknown")
    return provider.get("title") or DEFAULT_TITLE.get(name, name)


def _nominatim_label(payload: Any) -> str:
    """Place, street, city and country. Empty without "addressdetails" or city: display_name is used then."""
    details = jmespath.search("[0].address", payload) or {}
    city = next((details[key] for key in ("city", "town", "village", "municipality") if details.get(key)), "")
    if not city:
        return ""
    road = next((details[key] for key in ("road", "pedestrian", "square", "footway") if details.get(key)), "")
    street = f"{details.get('house_number', '')} {road}".strip() if road else ""
    place = jmespath.search("[0].name", payload) or ""
    if place in (road, city):
        place = ""
    parts = (place, street, f"{details.get('postcode', '')} {city}".strip(), details.get("country"))
    return ", ".join(part for part in parts if part)


def _search_text(provider: dict, address: str) -> str:
    """What to send. geoadmin: without country, and only the end of a long address, where street and city are."""
    if provider.get("name") != "geoadmin":
        return address
    lines = [line for line in address.splitlines() if line.strip(" ,.").casefold() not in SWITZERLAND]
    words = [word for word in " ".join(lines).split() if any(c.isalnum() for c in word)]
    return " ".join(words[-GEOADMIN_MAX_WORDS:])


def _log_failure(name: str, exc: Exception):
    # The URL has the address in it
    logger.warning("%s: %s", name, re.sub(r"\?[^\s)]+", "?...", str(exc)))


def _wait_for_slot(provider: dict):
    name = provider.get("name", "unknown")
    interval = provider.get("min_interval", DEFAULT_MIN_INTERVAL.get(name, 0))
    if not interval:
        return
    deadline = time.monotonic() + 3 * interval
    while not cache.add(f"netbox_site_geodata:slot:{name}", True, interval):
        if time.monotonic() > deadline:
            raise GeocodingError("too many requests at the moment, try again")
        time.sleep(0.1)


def _to_decimal(raw_value: str, field_name: str) -> Decimal:
    try:
        return Decimal(str(raw_value)).quantize(Decimal("0.000001"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise GeocodingError(f"Invalid {field_name} value returned by geocoder: {raw_value!r}") from exc


def _validate_coordinate_range(latitude: Decimal, longitude: Decimal):
    if latitude < Decimal("-90") or latitude > Decimal("90"):
        raise GeocodingError(f"Latitude out of range: {latitude}")
    if longitude < Decimal("-180") or longitude > Decimal("180"):
        raise GeocodingError(f"Longitude out of range: {longitude}")


def _render_template(value: Any, address: str, api_key: str) -> Any:
    if isinstance(value, str):
        return value.replace("{address}", address).replace("{api_key}", api_key)
    if isinstance(value, list):
        return [_render_template(item, address, api_key) for item in value]
    if isinstance(value, dict):
        return {k: _render_template(v, address, api_key) for k, v in value.items()}
    return value


def _extract_result(payload: Any, provider: dict, address: str) -> GeocodingResult:
    lat_expr = provider.get("lat_jmespath")
    lon_expr = provider.get("lon_jmespath")
    if not lat_expr or not lon_expr:
        raise GeocodingError(f"Provider '{provider.get('name', 'unknown')}' is missing lat/lon jmespath config")

    latitude_raw = jmespath.search(lat_expr, payload)
    longitude_raw = jmespath.search(lon_expr, payload)
    if latitude_raw is None or longitude_raw is None:
        logger.debug("%s: no coordinates at %r / %r", provider.get("name"), lat_expr, lon_expr)
        raise NoGeocodingResultError("no result")

    latitude = _to_decimal(latitude_raw, "latitude")
    longitude = _to_decimal(longitude_raw, "longitude")
    _validate_coordinate_range(latitude, longitude)

    label_expr = provider.get("label_jmespath") or DEFAULT_LABEL_JMESPATH.get(provider.get("name"))
    label = jmespath.search(label_expr, payload) if label_expr else None
    if provider.get("name") == "nominatim" and not provider.get("label_jmespath"):
        label = _nominatim_label(payload) or label
    raw_label = str(label or "")
    label = strip_tags(raw_label).strip()
    if provider.get("verify_match", provider.get("name") == "geoadmin") and not matches_swiss_label(address, raw_label):
        raise NoGeocodingResultError(f"closest match '{label}' is a different address")
    attribution = provider.get("attribution", DEFAULT_ATTRIBUTION.get(provider.get("name"), ""))
    return GeocodingResult(latitude, longitude, label, attribution, _title(provider))


class _RelaxedTLSAdapter(HTTPAdapter):
    """Still verifies chain and host name, but without VERIFY_X509_STRICT (default since Python 3.13)."""

    @staticmethod
    def _context() -> ssl.SSLContext:
        context = create_urllib3_context()
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return context

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, ssl_context=self._context(), **kwargs)

    def proxy_manager_for(self, proxy, **kwargs):
        return super().proxy_manager_for(proxy, ssl_context=self._context(), **kwargs)


def _send(**kwargs) -> requests.Response:
    if get_plugin_config("netbox_site_geodata", "tls_strict", True):
        return requests.request(**kwargs)
    with requests.Session() as session:
        session.mount("https://", _RelaxedTLSAdapter())
        return session.request(**kwargs)


def _get_proxies(url: str) -> dict:
    """Proxies of the plugin, else those of NetBox. If empty, requests uses the environment variables."""
    proxies = get_plugin_config("netbox_site_geodata", "proxies", None)
    # NetBox fails in resolve_proxies() if HTTP_PROXIES is None
    if not proxies and settings.HTTP_PROXIES is not None:
        proxies = resolve_proxies(url=url)
    return {scheme: proxy for scheme, proxy in (proxies or {}).items() if proxy}


def get_fetch_order() -> list[str]:
    order = get_plugin_config("netbox_site_geodata", "fetch_order", None) or ["backend", "browser"]
    if not isinstance(order, (list, tuple)) or set(order) - {"backend", "browser"}:
        raise GeocodingError('fetch_order must be a list of "backend" and/or "browser"')
    return list(order)


def _query_provider(address: str, provider: dict, default_timeout: int, default_headers: dict) -> GeocodingResult:
    name = provider.get("name", "unknown")
    url = provider.get("url")
    if not url:
        raise GeocodingError(f"Provider '{name}' is missing url")

    api_key = str(provider.get("api_key", "") or "").strip()
    method = str(provider.get("method", "GET")).upper()
    # The connect timeout counts per IP address of the host, so keep it short
    timeout = (
        get_plugin_config("netbox_site_geodata", "connect_timeout", 1),
        int(provider.get("timeout", default_timeout)),
    )
    proxies = _get_proxies(url)
    # With the proxies in the key, a changed proxy is tried at once
    unreachable_key = f"netbox_site_geodata:unreachable:{name}:{zlib.crc32(repr(proxies).encode())}"
    if cache.get(unreachable_key):
        raise ProviderUnreachableError("not reachable from the NetBox server")

    headers = dict(default_headers)
    text = _search_text(provider, address)
    headers.update(_render_template(provider.get("headers", {}), text, api_key))
    params = _render_template(provider.get("params", {}), text, api_key)
    json_body = _render_template(provider.get("json_body", None), text, api_key)

    api_key_header = provider.get("api_key_header")
    api_key_param = provider.get("api_key_param")
    if api_key:
        if api_key_header:
            headers[str(api_key_header)] = api_key
        if api_key_param:
            params[str(api_key_param)] = api_key

    _wait_for_slot(provider)
    try:
        response = _send(
            method=method,
            url=url,
            params=params,
            json=json_body,
            headers=headers,
            timeout=timeout,
            proxies=proxies,
        )
        response.raise_for_status()
    except requests.ConnectionError as exc:
        cache.set(unreachable_key, True, UNREACHABLE_CACHE_SECONDS)
        _log_failure(name, exc)
        raise ProviderUnreachableError("not reachable from the NetBox server") from exc
    except requests.Timeout as exc:
        _log_failure(name, exc)
        raise GeocodingError("no answer in time") from exc
    except requests.HTTPError as exc:
        _log_failure(name, exc)
        raise GeocodingError(f"request rejected (HTTP {exc.response.status_code})") from exc
    except requests.RequestException as exc:
        _log_failure(name, exc)
        raise GeocodingError("request failed") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise GeocodingError("invalid answer") from exc

    return _extract_result(payload, provider, address)


def _normalize_provider_order(raw_order) -> list[str]:
    if isinstance(raw_order, str):
        items = [item.strip().lower() for item in raw_order.split(",") if item.strip()]
    elif isinstance(raw_order, (list, tuple)):
        items = [str(item).strip().lower() for item in raw_order if str(item).strip()]
    else:
        items = []

    allowed = {"geoadmin", "nominatim"}
    normalized = []
    for item in items:
        if item in allowed and item not in normalized:
            normalized.append(item)

    return normalized or ["nominatim"]


def _providers_from_legacy_config() -> list[dict]:
    provider_order = _normalize_provider_order(
        get_plugin_config("netbox_site_geodata", "geocoding_providers", ["geoadmin", "nominatim"])
    )
    nominatim_url = get_plugin_config("netbox_site_geodata", "nominatim_url", "https://nominatim.openstreetmap.org/search")
    geoadmin_url = get_plugin_config(
        "netbox_site_geodata",
        "geoadmin_url",
        "https://api3.geo.admin.ch/rest/services/ech/SearchServer",
    )
    contact_email = get_plugin_config("netbox_site_geodata", "contact_email", "")

    providers_map = {
        "geoadmin": {
            "name": "geoadmin",
            "url": geoadmin_url,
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
        "nominatim": {
            "name": "nominatim",
            "url": nominatim_url,
            "method": "GET",
            "params": {
                "q": "{address}",
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": 1,
                "email": contact_email or None,
            },
            "lat_jmespath": "[0].lat",
            "lon_jmespath": "[0].lon",
        },
    }

    return [providers_map[name] for name in provider_order if name in providers_map]


def _get_providers(names: list[str] | None = None) -> list[dict]:
    providers = get_plugin_config("netbox_site_geodata", "providers", None) or _providers_from_legacy_config()
    if not isinstance(providers, list) or not providers:
        raise GeocodingError("No geocoding providers configured.")
    if names is not None:
        by_name = {provider.get("name", "unknown"): provider for provider in providers}
        providers = [by_name[name] for name in names if name in by_name]
        if not providers:
            raise GeocodingError(f"None of these providers is configured: {', '.join(names)}")
    return providers


def get_browser_lookups(address: str, position: int = 0, names: list[str] | None = None) -> list[dict]:
    """
    Requests the browser can send itself, from the given provider on. Only plain GET requests:
    API keys and custom headers must not reach the browser.
    """
    lookups = []
    for provider in _get_providers(names)[position:]:
        if str(provider.get("method", "GET")).upper() != "GET":
            continue
        if any(provider.get(key) for key in ("api_key", "headers", "json_body")):
            continue
        for variant in address_variants(address):
            params = _render_template(provider.get("params", {}), _search_text(provider, variant), "")
            url = requests.Request("GET", provider.get("url"), params=params).prepare().url
            lookups.append(
                {
                    "provider": provider.get("name", "unknown"),
                    "title": _title(provider),
                    "url": url,
                    "address": variant,
                }
            )
    return lookups


def read_browser_response(address: str, provider_name: str, payload: Any) -> GeocodingResult:
    """Evaluate a provider response fetched by the browser, with the same checks as for our own requests."""
    for provider in _get_providers():
        if provider.get("name", "unknown") == provider_name:
            try:
                return _extract_result(payload, provider, address)
            except NoGeocodingResultError as exc:
                raise NoGeocodingResultError(str(exc), [_title(provider)]) from exc
    raise GeocodingError(f"Unknown provider '{provider_name}'")


def _ask(provider: dict, address: str, timeout: int, headers: dict) -> GeocodingResult:
    variants = address_variants(address)
    for variant in variants[:-1]:
        try:
            return _query_provider(variant, provider, timeout, headers)
        except NoGeocodingResultError:
            pass
    return _query_provider(variants[-1], provider, timeout, headers)


def geocode_address(
    address: str, stop_if_unreachable: bool = False, names: list[str] | None = None
) -> GeocodingResult:
    """With stop_if_unreachable, raise ProviderUnreachableError instead of asking the next provider."""
    if not address or not address.strip():
        raise GeocodingError("Address is empty")

    request_timeout = get_plugin_config("netbox_site_geodata", "request_timeout", 8)
    user_agent = get_plugin_config("netbox_site_geodata", "user_agent", "netbox-site-geodata")
    referer = get_plugin_config("netbox_site_geodata", "referer", "")
    providers = _get_providers(names)

    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json",
    }
    if referer:
        headers["Referer"] = referer

    errors = []
    no_result_count = 0
    for position, provider in enumerate(providers):
        title = _title(provider)
        try:
            return _ask(provider, address, request_timeout, headers)
        except NoGeocodingResultError as exc:
            no_result_count += 1
            errors.append(f"{title}: {exc}")
        except ProviderUnreachableError as exc:
            if stop_if_unreachable:
                raise ProviderUnreachableError(str(exc), position) from exc
            errors.append(f"{title}: {exc}")
        except GeocodingError as exc:
            errors.append(f"{title}: {exc}")

    joined_errors = "; ".join(errors) if errors else "No geocoding provider configured."
    if no_result_count == len(providers):
        asked = [_title(provider) for provider in providers]
        raise NoGeocodingResultError(f"No geocoding result found. {joined_errors}", asked)
    raise GeocodingError(f"No coordinates found. {joined_errors}")
