import time
from typing import Optional

from django.db.models import Q

from dcim.models import Site
from extras.scripts import IntegerVar, Script
from netbox.plugins import get_plugin_config

from netbox_site_geodata.services import GeocodingError, NoGeocodingResultError, geocode_address


class GeocodeMissingSiteCoordinates(Script):
    max_sites = IntegerVar(
        min_value=1,
        default=get_plugin_config("netbox_site_geodata", "script_batch_size", 100),
        description="Maximum number of sites to process in one run.",
    )
    sleep_seconds = IntegerVar(
        min_value=0,
        default=get_plugin_config("netbox_site_geodata", "script_sleep_seconds", 2),
        description="Delay between requests to respect provider rate limits.",
    )

    class Meta:
        name = "Geocode missing site coordinates"
        description = "Fetch coordinates from Nominatim for sites with missing latitude/longitude."
        commit_default = False

    @staticmethod
    def _build_address(site: Site) -> Optional[str]:
        for value in (site.physical_address, site.shipping_address, site.name):
            if value and value.strip():
                return value.strip()
        return None

    def run(self, data, commit):
        queryset = (
            Site.objects.filter(Q(latitude__isnull=True) | Q(longitude__isnull=True))
            .order_by("pk")[: data["max_sites"]]
        )
        sites = list(queryset)

        if not sites:
            self.log_info("No sites with missing coordinates found.")
            return

        self.log_info(f"Processing up to {data['max_sites']} site(s). commit={commit}")

        processed = 0
        updated = 0
        for site in sites:
            processed += 1
            address = self._build_address(site)
            if not address:
                self.log_warning("Skipped because no usable address was found.", obj=site)
                continue

            try:
                latitude, longitude, label, _ = geocode_address(address)
            except NoGeocodingResultError:
                self.log_warning(f"No geocoding result for address: {address}", obj=site)
                continue
            except GeocodingError as exc:
                self.log_failure(f"Geocoding failed: {exc}", obj=site)
                continue

            if commit:
                site.latitude = latitude
                site.longitude = longitude
                site.save(update_fields=["latitude", "longitude"])

            updated += 1
            self.log_success(f"Coordinates resolved: lat={latitude}, lon={longitude}, match={label or '-'}", obj=site)

            if data["sleep_seconds"] > 0:
                time.sleep(data["sleep_seconds"])

        self.log_info(f"Done. processed={processed}, resolved={updated}, commit={commit}")
