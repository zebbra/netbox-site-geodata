# Demo sites with public addresses. Idempotent.
from dcim.models import Site

for name, address, coordinates in (
    ("Bundeshaus", "Bundesplatz 3\n3003 Bern", None),
    ("Bundeshaus West", "Bundeshaus West\nBundesgasse 3\n3003 Bern", None),
    ("Kunstmuseum", "Kunstmuseum Bern\nHodlerstrasse 8\n3011 Bern", (46.9, 7.4)),
    ("Berlin", "Pariser Platz 1\n10117 Berlin\nGermany", None),
    ("No address", "", None),
):
    slug = name.lower().replace(" ", "-")
    latitude, longitude = coordinates or (None, None)
    Site.objects.get_or_create(
        slug=slug, defaults={"name": name, "physical_address": address, "latitude": latitude, "longitude": longitude}
    )
print("seeded")
