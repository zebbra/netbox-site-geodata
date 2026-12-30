# netbox-site-geodata

Fetch the coordinates of a NetBox site from its physical address.

- **Get coordinates** button on the site add and edit form; fills latitude and longitude and shows the matched address
- **Get coordinates** under the site list for many sites, with a preview
- Swiss addresses from [geoadmin](https://api3.geo.admin.ch) (swisstopo), all others from [Nominatim](https://nominatim.org) (OpenStreetMap); other providers by configuration
- Asked from the NetBox server (proxy possible), from the user's browser, or both in any order

![Bulk preview](docs/bulk-preview.png)

A site in Switzerland (geoadmin) and one abroad (Nominatim):

![Site in Switzerland](docs/site-form.png)

![Site abroad](docs/site-form-abroad.png)

The site page and the edit form show the last result, as long as it is in the NetBox cache. Coordinates in the form and the preview link to the map of NetBox (`MAPS_URL`); the preview shows how far the new ones are from the current ones.

Nothing is saved until the form or the preview is saved. Uses the standard site fields only: no custom fields, no database migrations.

## Install

```sh
pip install git+https://github.com/zebbra/netbox-site-geodata.git@v0.7.0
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
        "region_providers": {},  # see below
        "bulk_interval": 1.5,    # seconds between requests, for all users together
        "bulk_max_sites": 500,
        "cache_days": 30,        # remember results, also "not found"; 0 = off
        # "providers": [...]     # default: geoadmin, then nominatim
    }
}
```

These are the defaults. Permission: *add* or *change* on sites.

### Providers

Asked in order until one has a result. If the first line of an address is a building name (no digit, street and city on lines of their own), each provider is asked again without it.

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
- `title` is the name shown to the user, default `name`; `geoadmin` is shown as swisstopo, `nominatim` as OpenStreetMap.
- `label_jmespath` is the matched address; `geoadmin` and `nominatim` have a default.
- `min_interval` is the time between two requests in seconds, for all users together (default: 1 for `nominatim`, 0 for others).
- `verify_match` (default: on for `geoadmin`, off for others) accepts a result only if street, house number, postal code and city match the address, otherwise the next provider is asked. geoadmin returns the closest Swiss address, also for addresses abroad. 3003 Bern also matches the other postal codes of Bern. Expects geoadmin labels.
- geoadmin accepts at most 10 words: it gets the address without the country, and only the last 10 words of a longer one.
- The older keys `geocoding_providers`, `geoadmin_url`, `nominatim_url` and `contact_email` only work with `providers` set to `None`.

### Providers by region

```python
"region_providers": {
    "switzerland": ["geoadmin", "nominatim"],
    "abroad": ["nominatim"],
}
```

The key is the slug of a region and also counts for its child regions; the closest region wins. The list is the order to ask. Sites without a region, or in another one, use all `providers`. The same rule applies to the form and the bulk lookup; the form uses the selected region, also before it is saved.

### Server or browser

| `fetch_order` | Behaviour |
|---|---|
| `["backend", "browser"]` | default: the browser asks if the server cannot reach a provider |
| `["browser", "backend"]` | the server asks if the browser finds nothing |
| `["backend"]` / `["browser"]` | only one of them |

The server always checks the responses. It skips a provider it cannot reach for 15 minutes.

`proxies` is only for this plugin; without it, `HTTP_PROXIES` of NetBox or the usual environment variables apply.

`tls_strict: False` helps with TLS inspecting proxies if the NetBox log shows `Missing Authority Key Identifier` (Python 3.13 and newer). Certificates are still verified; add the CA of the proxy with `REQUESTS_CA_BUNDLE`.

### Privacy

The address is sent to the providers. If the browser asks, they also see the user's IP address and the NetBox hostname (`Origin` header). Providers with an API key, headers or a method other than GET are never asked by the browser.

### Usage limits

**Read these before using the default providers, you are responsible for complying with them:**

- Nominatim: [usage policy](https://operations.osmfoundation.org/policies/nominatim/). At most 1 request per second for all users together, no larger or regular bulk geocoding, attribution required, no confidential data. For more, use another provider or your own Nominatim server.
- geoadmin: [terms of use](https://www.geo.admin.ch/en/general-terms-of-use-fsdi). 40 requests per minute (as of December 2026).

To switch a provider off, leave it out of `providers`.

## Bulk lookup

Select sites in the site list and click **Get coordinates**. The page looks the sites up one by one and shows what would change; only ticked rows are saved. Rows with existing coordinates are not ticked by default. Sites without coordinates: `/dcim/sites/?latitude__empty=true`.

- Keep the page open until the search has finished. **Stop search** keeps the results so far.
- Results are remembered in the NetBox cache, also "not found", so the same address is searched only once, also for several sites or buildings. A changed address is searched. To search a remembered address again, use the button on the edit form; the bulk lookup then uses the new result.
- A site that was changed since the preview is skipped.
- The same providers are asked as in the form, one site after the other: 90 seconds for 60 sites, within the limit of geoadmin.
- Sites that geoadmin does not find go to Nominatim. Its [usage policy](https://operations.osmfoundation.org/policies/nominatim/) allows only small one-time bulk searches: keep the selection small, or leave `nominatim` out of `providers` or `region_providers`.

## Development

```sh
dev/run-tests.sh         # unit tests in a NetBox container
cd dev
docker compose up -d     # http://localhost:8017, admin / admin
docker compose exec netbox sh -c "/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/smoke.py"
```

Code changes need `docker compose up -d --force-recreate netbox`. The demo asks the real providers, the smoke test does not.

Tested with NetBox 4.6.5.
