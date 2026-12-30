import json
from types import SimpleNamespace
from unittest import mock

import requests
from django.test import RequestFactory, SimpleTestCase

from netbox_site_geodata.results import recall_for_site
from netbox_site_geodata.services import NoGeocodingResultError, address_variants, geocode_address, geocoder
from netbox_site_geodata.services.matching import matches_swiss_label
from netbox_site_geodata.views import GeocodeSiteAddressView

GEOADMIN = {
    "name": "geoadmin",
    "url": "https://geoadmin.example",
    "lat_jmespath": "results[0].attrs.lat",
    "lon_jmespath": "results[0].attrs.lon",
}
NOMINATIM = {
    "name": "nominatim",
    "url": "https://nominatim.example",
    "lat_jmespath": "[0].lat",
    "lon_jmespath": "[0].lon",
}


class MatchTest(SimpleTestCase):
    def test_accepted(self):
        for address, label in (
            ("Bundesplatz 3\nCH-3011 Bern", "Bundesplatz 3 <b>3011 Bern</b>"),
            ("Bahnhofstr. 1, 8001 Zürich", "Bahnhofstrasse 1 <b>8001 Zürich</b>"),
            ("Bundesplatz 3, 3003 Bern", "Bundesplatz 3 <b>3011 Bern</b>"),
            ("Bundesplatz 3\n3011 Bern\nSwitzerland", "Bundesplatz 3 <b>3011 Bern</b>"),
            ("Zentralstrasse 2, 2502 Biel", "Rue Centrale / Zentralstrasse 2 <b>2502 Biel/Bienne</b>"),
            ("Avenue de la Paix 2 D, 1814 La Tour-de-Peilz", "Avenue de la Paix 2d <b>1814 La Tour-de-Peilz</b>"),
        ):
            with self.subTest(address):
                self.assertTrue(matches_swiss_label(address, label))

    def test_rejected(self):
        for address, label in (
            ("Pariser Platz 1, 10117 Berlin", "Wagmattplatz 1 <b>6035 Perlen</b>"),
            ("Bahnhofstrasse 1, Berlin", "Bahnhofstrasse 1 <b>8267 Berlingen</b>"),
            ("Bahnhofstrasse 1, 4020 Linz", "Bahnhofstrasse 1 <b>4020 Basel</b>"),
            ("Städtle 49, 9490 Vaduz", "Städtle 1 <b>9490 Vaduz</b>"),
            ("Bahnhofstr. 1, 3011 Bern", "Hodlerstrasse 1 <b>3011 Bern</b>"),
            ("Bundesplatz 3, 3011 Bern", ""),
            ("Bundesplatz 4, 3003 Bern", "Bundesplatz 3 <b>3011 Bern</b>"),
            ("Bundesplatz 3, 3005 Bern", "Bundesplatz 3 <b>3011 Bern</b>"),
        ):
            with self.subTest(address):
                self.assertFalse(matches_swiss_label(address, label))


class VariantsTest(SimpleTestCase):
    def test_building_name(self):
        short = "Bundesgasse 3\n3003 Bern"
        self.assertEqual(address_variants(f"Bundeshaus West\r\n{short}")[1:], [short])
        self.assertEqual(address_variants(f"Bundeshaus West\n{short}\nSwitzerland")[1:], [f"{short}\nSwitzerland"])

    def test_first_line_stays(self):
        for address in (
            "Bundesgasse 3\n3003 Bern",
            "Bundesgasse 3\n3003 Bern\nSwitzerland",
            "Bundesgasse 3\nPostfach 12\n3003 Bern",
            "Bundeshaus\nBundesgasse\n3003 Bern",
            "Bundeshaus, Bundesgasse 3, 3003 Bern",
        ):
            with self.subTest(address):
                self.assertEqual(address_variants(address), [address])


class FallbackTest(SimpleTestCase):
    def geocode(self, address, label, nominatim, payloads=None):
        geoadmin = {"results": [{"attrs": {"lat": 47.1, "lon": 8.3, "label": label}}]}
        responses = [mock.Mock(**{"json.return_value": p}) for p in payloads or (geoadmin, nominatim)]
        config = {"providers": [GEOADMIN, NOMINATIM], "request_timeout": 8, "user_agent": "test", "referer": ""}
        config.update(connect_timeout=1, proxies=None, tls_strict=True)
        with (
            mock.patch.object(geocoder, "get_plugin_config", lambda plugin, key, default=None: config[key]),
            mock.patch.object(geocoder, "cache", mock.Mock(**{"get.return_value": None})),
            mock.patch.object(geocoder.requests, "request", side_effect=responses) as request,
        ):
            try:
                return geocode_address(address), request.call_count
            except NoGeocodingResultError as exc:
                return exc, request.call_count

    def test_match_does_not_ask_nominatim(self):
        result, calls = self.geocode("Bundesplatz 3, 3011 Bern", "Bundesplatz 3 <b>3011 Bern</b>", [])
        self.assertEqual((result.label, calls), ("Bundesplatz 3 3011 Bern", 1))

    def test_abroad_uses_nominatim(self):
        hit = [{"lat": "52.5162699", "lon": "13.3777034", "display_name": "Pariser Platz 1, Berlin"}]
        result, calls = self.geocode("Pariser Platz 1, 10117 Berlin", "Wagmattplatz 1 <b>6035 Perlen</b>", hit)
        self.assertEqual((str(result.latitude), result.label, calls), ("52.516270", "Pariser Platz 1, Berlin", 2))
        self.assertEqual(result.attribution, "© OpenStreetMap contributors")

    def test_nominatim_label(self):
        tower = {"house_number": "5", "road": "Avenue Anatole France", "suburb": "Paris 7e Arrondissement"}
        tower.update(city="Paris", state="Île-de-France", postcode="75007", country="France")
        square = {"square": "Pariser Platz", "city": "Berlin", "postcode": "10117", "country": "Deutschland"}
        for name, details, expected in (
            ("Tour Eiffel", tower, "Tour Eiffel, 5 Avenue Anatole France, 75007 Paris, France"),
            ("Pariser Platz", square, "Pariser Platz, 10117 Berlin, Deutschland"),
            ("", {"road": "Dorfstrasse", "country": "Deutschland"}, "full name"),
            ("", None, "full name"),
        ):
            with self.subTest(expected):
                hit = [{"lat": "52.5", "lon": "13.4", "name": name, "display_name": "full name", "address": details}]
                result, _ = self.geocode("Pariser Platz 1, 10117 Berlin", "Wagmattplatz 1 <b>6035 Perlen</b>", hit)
                self.assertEqual((result.label, result.source), (expected, "OpenStreetMap"))

    def test_no_match_anywhere(self):
        result, calls = self.geocode("Pariser Platz 1, 10117 Berlin", "Wagmattplatz 1 <b>6035 Perlen</b>", [])
        self.assertIsInstance(result, NoGeocodingResultError)
        self.assertEqual((result.providers, calls), (["swisstopo", "OpenStreetMap"], 2))

    def test_second_try_without_building_name(self):
        # Rejected with and without the first line, then Nominatim finds the second variant only
        address = "Titanic\nHodlerstrasse 8\n3011 Bern"
        wrong = {"results": [{"attrs": {"lat": 47.1, "lon": 8.3, "label": "Wagmattplatz 1 <b>6035 Perlen</b>"}}]}
        right = {"results": [{"attrs": {"lat": 46.9, "lon": 7.4, "label": "Hodlerstrasse 8 <b>3011 Bern</b>"}}]}
        result, calls = self.geocode(address, None, None, [wrong, right])
        self.assertEqual((result.label, calls), ("Hodlerstrasse 8 3011 Bern", 2))


class BrowserFallbackTest(SimpleTestCase):
    address = "Bundesplatz 3, 3003 Bern"

    def setUp(self):
        keyed = {**NOMINATIM, "name": "keyed", "api_key": "secret", "api_key_param": "key"}
        self.config = {
            "providers": [{**GEOADMIN, "params": {"searchText": "{address}"}}, keyed, NOMINATIM],
            "request_timeout": 8,
            "connect_timeout": 1,
        }
        store = {}
        self.user = 1
        self.region = None
        self.slots = {"free": True}
        cache = SimpleNamespace(
            get=store.get,
            set=lambda key, value, timeout: store.update({key: value}),
            add=lambda key, value, timeout: self.slots["free"],
        )
        error = requests.ConnectionError("Network is unreachable")
        for patcher in (
            mock.patch.object(geocoder, "cache", cache),
            mock.patch("netbox_site_geodata.views.cache", cache),
            mock.patch("netbox_site_geodata.results.cache", cache),
            mock.patch("netbox_site_geodata.results.get_plugin_config", self.get_config),
            mock.patch("netbox_site_geodata.regions.get_plugin_config", self.get_config),
            mock.patch.object(GeocodeSiteAddressView, "_get_region", lambda view, request, data: self.region),
            mock.patch.object(geocoder, "get_plugin_config", self.get_config),
            mock.patch("netbox_site_geodata.views.get_plugin_config", self.get_config),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(geocoder.requests, "request", side_effect=error)
        self.request = patcher.start()
        self.addCleanup(patcher.stop)

    def get_config(self, plugin, key, default=None):
        return self.config.get(key, default)

    def post(self, **data):
        request = RequestFactory().post("/", json.dumps(data), content_type="application/json")
        request.user = SimpleNamespace(pk=self.user, has_perm=lambda perm: True)
        response = GeocodeSiteAddressView.as_view()(request)
        return response.status_code, json.loads(response.content)

    def test_unreachable_returns_lookups_without_secrets(self):
        for _ in range(2):
            status, data = self.post(address=self.address)
            self.assertEqual(status, 200)
            self.assertEqual([x["provider"] for x in data["browser_lookups"]], ["geoadmin", "nominatim"])
            self.assertIn("searchText=Bundesplatz+3", data["browser_lookups"][0]["url"])
            self.assertNotIn("secret", json.dumps(data))
        # First provider only, and the second click does not try again
        self.assertEqual(self.request.call_count, 1)

    def test_backend_only(self):
        self.config["fetch_order"] = ["backend"]
        self.assertEqual(self.post(address=self.address)[0], 502)

    def test_browser_first(self):
        for order, backend_next in ((["browser", "backend"], True), (["browser"], False)):
            self.config["fetch_order"] = order
            status, data = self.post(address=self.address)
            self.assertEqual((status, len(data["browser_lookups"]), data["backend_next"]), (200, 2, backend_next))
        self.assertEqual(self.request.call_count, 0)
        # Browser only: the server must not ask, even if told to
        self.assertEqual(self.post(address=self.address, source="backend")[0], 502)
        self.assertEqual(self.request.call_count, 0)
        self.config["fetch_order"] = ["browser", "backend"]
        self.assertEqual(self.post(address=self.address, source="backend")[0], 502)
        self.assertEqual(self.request.call_count, 3)

    def test_invalid_order(self):
        for order in (["server"], "browser"):
            self.config["fetch_order"] = order
            self.assertEqual(self.post(address=self.address)[0], 502)

    def test_proxies(self):
        url = "https://geoadmin.example"
        for netbox, plugin, expected in (
            (None, None, {}),
            ({"http": None, "https": None}, None, {}),
            ({"https": "http://netbox:1"}, None, {"https": "http://netbox:1"}),
            ({"https": "http://netbox:1"}, {"https": "http://plugin:2"}, {"https": "http://plugin:2"}),
        ):
            with self.subTest(netbox=netbox, plugin=plugin), self.settings(HTTP_PROXIES=netbox):
                self.config["proxies"] = plugin
                self.assertEqual(geocoder._get_proxies(url), expected)
        # A changed proxy is tried at once, although the provider was unreachable before
        for proxy in ("http://a:1", "http://b:1"):
            self.config["proxies"] = {"https": proxy}
            self.post(address=self.address)
            self.assertEqual(self.request.call_args.kwargs["proxies"], {"https": proxy})
        self.assertEqual(self.request.call_count, 2)

    def test_browser_response_is_checked(self):
        attrs = {"lat": 46.9467735, "lon": 7.4441919, "label": "Bundesplatz 3 <b>3011 Bern</b>"}
        payload = {"results": [{"attrs": attrs}]}
        status, data = self.post(address=self.address, provider="geoadmin", payload=payload)
        self.assertEqual((status, data["latitude"], data["label"]), (200, "46.946774", "Bundesplatz 3 3011 Bern"))
        self.assertEqual(self.post(address="Platz 1, Berlin", provider="geoadmin", payload=payload)[0], 404)
        self.assertEqual(self.post(address=self.address, provider="nope", payload=payload)[0], 502)
        for bad in (None, [], "x", 1):
            self.assertEqual(self.post(address=self.address, provider="geoadmin", payload=bad)[0], 404)

    def test_bulk(self):
        status, data = self.post(address=self.address, bulk=True)
        self.assertEqual((status, [x["provider"] for x in data["browser_lookups"]]), (200, ["geoadmin", "nominatim"]))
        self.slots["free"] = False
        self.assertEqual(self.post(address=self.address, bulk=True)[0], 429)
        # Evaluating a response of the browser is not a request to a provider
        payload = {"results": []}
        status, data = self.post(address=self.address, provider="geoadmin", payload=payload, bulk=True)
        self.assertEqual((status, data["providers"]), (404, ["swisstopo"]))

    def answer(self, payload):
        self.request.side_effect = None
        self.request.return_value = mock.Mock(**{"json.return_value": payload})

    def test_bulk_remembers_results(self):
        self.config.update(providers=[GEOADMIN], cache_days=30)
        attrs = {"lat": 46.9467735, "lon": 7.4441919, "label": "Bundesplatz 3 <b>3011 Bern</b>"}
        for address, payload, expected in (
            (self.address, {"results": [{"attrs": attrs}]}, 200),
            ("Xyzweg 9, 3003 Bern", {"results": []}, 404),
        ):
            with self.subTest(address):
                self.request.reset_mock()
                self.answer(payload)
                status, data = self.post(address=address, bulk=True)
                self.assertEqual((status, "cached" in data), (expected, False))
                self.slots["free"] = False  # a remembered result needs no slot
                self.user = 2
                status, data = self.post(address=address, bulk=True)
                self.assertEqual((status, "cached" in data), (expected, True))
                self.slots["free"] = True
                self.assertEqual(self.request.call_count, 1)
                # The form always searches
                self.assertNotIn("cached", self.post(address=address)[1])
                self.assertEqual(self.request.call_count, 2)

    def test_bulk_does_not_remember_errors(self):
        self.config.update(providers=[GEOADMIN], fetch_order=["backend"])
        self.assertEqual(self.post(address=self.address, bulk=True)[0], 502)
        self.assertEqual(self.post(address=self.address, bulk=True)[0], 502)

    def test_bulk_browser_results_are_per_user(self):
        self.config.update(providers=[GEOADMIN], fetch_order=["browser"])
        original = "Titanic\nXyzweg 9\n3003 Bern"
        answer = {"original": original, "provider": "geoadmin", "payload": {"results": []}, "bulk": True}
        self.post(address=original, **answer)
        self.assertIn("browser_lookups", self.post(address=original, bulk=True)[1])
        self.post(address="Xyzweg 9\n3003 Bern", last=True, **answer)
        status, data = self.post(address=original, bulk=True)
        self.assertEqual((status, data["providers"]), (404, ["swisstopo"]))
        self.assertIn("cached", data)
        self.user = 2
        self.assertIn("browser_lookups", self.post(address=original, bulk=True)[1])

    def recall(self, address, latitude=None, longitude=None, user=1):
        site = SimpleNamespace(
            physical_address=address, latitude=latitude, longitude=longitude, region=self.region
        )
        entry, saved = recall_for_site(site, SimpleNamespace(pk=user))
        return entry and (entry["data"].get("label"), entry["status"], saved)

    def test_last_result_of_a_site(self):
        address = "Bundeshaus\r\nBundesplatz 3\r\n3003 Bern"
        label = "Bundesplatz 3 3011 Bern"
        self.assertIsNone(self.recall(address))
        # Not found: only of interest while there are no coordinates
        self.answer({"results": []})
        self.config["providers"] = self.config["providers"][:1]
        self.post(address=address)
        self.assertEqual(self.recall(address), (None, 404, False))
        self.assertIsNone(self.recall(address, 46.9, 7.4))
        # Found with a simplified address: recognised by the coordinates
        attrs = {"lat": 46.9467735, "lon": 7.4441919, "label": "Bundesplatz 3 <b>3011 Bern</b>"}
        self.answer({"results": [{"attrs": attrs}]})
        self.post(address=self.address)
        self.assertEqual(self.recall(address, 46.946774, 7.444192), (label, 200, True))
        # Found for the address (line ends do not matter), but other coordinates are saved
        self.post(address=address.replace("\r", ""))
        self.assertEqual(self.recall(address, 46.9, 7.4), (label, 200, False))
        self.config["cache_days"] = 0
        self.assertIsNone(self.recall(address))

    def test_buildings_at_the_same_address_are_searched_once(self):
        self.config.update(providers=[GEOADMIN])
        attrs = {"lat": 46.9467735, "lon": 7.4441919, "label": "Bundesplatz 3 <b>3011 Bern</b>"}
        self.answer({"results": [{"attrs": attrs}]})
        self.post(address="House A\nBundesplatz 3\n3003 Bern", bulk=True)
        self.assertEqual(self.request.call_count, 1)
        for address in ("House B\r\nBundesplatz 3\r\n3003 Bern", "bundesplatz 3, 3003  Bern"):
            self.assertIn("cached", self.post(address=address, bulk=True)[1])
        self.assertEqual(self.request.call_count, 1)
        self.assertNotIn("cached", self.post(address="House A\nBundesplatz 4\n3003 Bern", bulk=True)[1])

    def test_form_and_bulk_share_results(self):
        self.answer([{"lat": "52.5", "lon": "13.4", "display_name": "Berlin"}])
        self.config["providers"] = [NOMINATIM]
        self.post(address=self.address)
        self.assertIn("cached", self.post(address=self.address, bulk=True)[1])
        self.assertEqual(self.request.call_count, 1)

    def set_region(self, *slugs):
        """From the top region to the one of the site."""
        items = [SimpleNamespace(slug=slug, level=level) for level, slug in enumerate(slugs)]
        self.region = SimpleNamespace(get_ancestors=lambda include_self: items)

    def asked(self, **data):
        self.request.reset_mock()
        self.answer({"results": []})
        status, result = self.post(address=self.address, **data)
        self.assertEqual(status, 404)
        self.assertEqual(self.request.call_count, len(result["providers"]))
        return result["providers"]

    def test_region_providers(self):
        self.config.update(
            providers=[GEOADMIN, NOMINATIM],
            cache_days=0,
            region_providers={"ch": ["geoadmin", "nominatim"], "abroad": ["nominatim"], "vaduz": ["nominatim", "geoadmin"]},
        )
        both = ["swisstopo", "OpenStreetMap"]
        for slugs, expected in (
            ((), both),
            (("other",), both),
            (("ch", "bern"), both),
            (("abroad", "germany"), ["OpenStreetMap"]),
            (("abroad", "vaduz"), ["OpenStreetMap", "swisstopo"]),
        ):
            with self.subTest(slugs):
                self.set_region(*slugs)
                self.assertEqual(self.asked(), expected)
                self.assertEqual(self.asked(bulk=True), expected)

    def test_geoadmin_search_text(self):
        for address, expected in (
            ("Bundesplatz 3\r\n3003 Bern\r\nSwitzerland", "Bundesplatz 3 3003 Bern"),
            ("Museum / Archive\nBundesplatz 3\n3003 Bern", "Museum Archive Bundesplatz 3 3003 Bern"),
            ("a b c d e f g h i\nBundesplatz 3, 3003 Bern", "d e f g h i Bundesplatz 3, 3003 Bern"),
        ):
            self.assertEqual(geocoder._search_text(GEOADMIN, address), expected)
            self.assertEqual(geocoder._search_text(NOMINATIM, address), address)

    def test_errors_are_short(self):
        response = requests.Response()
        response.status_code, response.url = 400, "https://example.com/?q=Secret+Street"
        self.request.side_effect = None
        self.request.return_value = response
        with self.assertLogs("netbox_site_geodata", "WARNING") as logs:
            status, data = self.post(address=self.address)
        self.assertEqual(status, 502)
        self.assertIn("swisstopo: request rejected (HTTP 400)", data["error"])
        self.assertNotIn("http", data["error"])
        self.assertNotIn("Secret", str(logs.output))
