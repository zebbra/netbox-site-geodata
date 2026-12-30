# netbox-site-geodata

Fetch the coordinates of a NetBox site from its physical address.

- **Geodaten holen** button on the site add and edit form; fills latitude and longitude and shows the matched address
- Swiss addresses from [geoadmin](https://api3.geo.admin.ch) (swisstopo), all others from [Nominatim](https://nominatim.org) (OpenStreetMap); other providers by configuration
- Asked from the NetBox server (proxy possible), from the user's browser, or both in any order

Nothing is saved until the form is saved. Uses the standard site fields only: no custom fields, no database migrations.

## Install

```sh
pip install git+https://github.com/zebbra/netbox-site-geodata.git@v0.2.1
python manage.py collectstatic --no-input
```

Without `collectstatic` the button does not appear. In a container image, run it in the build with the plugin enabled.

## Configuration

```python
PLUGINS = ["netbox_site_geodata"]
PLUGINS_CONFIG = {
    "netbox_site_geodata": {
        "fetch_order": ["backend", "browser"],
        "proxies": None,         # {"https": "http://proxy.example.com:8080"}
        "tls_strict": True,
        "connect_timeout": 1,    # seconds, per IP address of the provider
        "request_timeout": 8,    # seconds, waiting for the response
        "user_agent": "netbox-site-geodata",
        "referer": "",
        "script_batch_size": 100,
        "script_sleep_seconds": 2,
        # "providers": [...]     # default: geoadmin, then nominatim
    }
}
```

These are the defaults. Permission: *add* or *change* on sites.

### Providers

Asked in order until one has a result:

```python
"providers": [
    {
        "name": "example",
        "url": "https://example.com/geocode",
        "method": "GET",
        "params": {"query": "{address}"},
        "api_key": "YOUR_KEY",
        "api_key_header": "Authorization",
        "lat_jmespath": "data[0].latitude",
        "lon_jmespath": "data[0].longitude",
        "label_jmespath": "data[0].label",
    },
]
```

- `{address}` and `{api_key}` are replaced in `params`, `headers` and `json_body`.
- `api_key_header` / `api_key_param` send the API key as header or parameter.
- `attribution` is shown with the result; `geoadmin` and `nominatim` have a default.
- `label_jmespath` is the matched address; `geoadmin` and `nominatim` have a default.
- `verify_match` (default: on for `geoadmin`, off for others) accepts a result only if street, house number, postal code and city match the address, otherwise the next provider is asked. geoadmin returns the closest Swiss address, also for addresses abroad. 3003 Bern also matches the other postal codes of Bern. Expects geoadmin labels.
- The older keys `geocoding_providers`, `geoadmin_url`, `nominatim_url` and `contact_email` only work with `providers` set to `None`.

### Server or browser

| `fetch_order` | Behaviour |
|---|---|
| `["backend", "browser"]` | default: the browser asks if the server cannot reach a provider |
| `["browser", "backend"]` | the server asks if the browser finds nothing |
| `["backend"]` / `["browser"]` | only one of them |

The server always checks the responses. It skips a provider it cannot reach for 15 minutes.

`proxies` is only for this plugin; without it, `HTTP_PROXIES` of NetBox or the usual environment variables apply.

`tls_strict: False` helps with TLS inspecting proxies if the server reports `Missing Authority Key Identifier` (Python 3.13 and newer). Certificates are still verified; add the CA of the proxy with `REQUESTS_CA_BUNDLE`.

### Privacy

The address is sent to the providers. If the browser asks, they also see the user's IP address and the NetBox hostname (`Origin` header). Providers with an API key, headers or a method other than GET are never asked by the browser.

### Usage limits

**Read these before using the default providers, you are responsible for complying with them:**

- Nominatim: [usage policy](https://operations.osmfoundation.org/policies/nominatim/). At most 1 request per second for all users together, no larger or regular bulk geocoding, attribution required, no confidential data. For more, use another provider or your own Nominatim server.
- geoadmin: [terms of use](https://www.geo.admin.ch/en/general-terms-of-use-fsdi). 40 requests per minute (as of December 2026).

To switch a provider off, leave it out of `providers`.

## Script

`Geocode missing site coordinates` fills sites without coordinates. It runs on the NetBox worker, so it needs internet access there. To use it, add a file with this line to the NetBox scripts:

```python
from netbox_site_geodata.scripts.geocode_sites import GeocodeMissingSiteCoordinates
```

## Development

```sh
dev/run-tests.sh    # unit tests in a NetBox container
```

Tested with NetBox 4.6.5.
