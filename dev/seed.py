# Demo sites: public places in Switzerland and abroad. Idempotent.
from dcim.models import Region, Site


def region(name, parent=None):
    return Region.objects.get_or_create(slug=name.lower(), defaults={"name": name, "parent": parent})[0]


switzerland, abroad = region("Switzerland"), region("Abroad")
regions = {"Germany": region("Germany", abroad), "France": region("France", abroad), "USA": region("USA", abroad)}

for name, address, coordinates in (
    ("Bundeshaus", "Bundesplatz 3\n3003 Bern", None),
    ("Zürich HB", "Hauptbahnhof\nBahnhofplatz 15\n8001 Zürich", None),
    ("Kunstmuseum Basel", "Kunstmuseum Basel\nSt. Alban-Graben 16\n4051 Basel", (47.55, 7.59)),
    ("Palais des Nations", "Palais des Nations\nAvenue de la Paix 14\n1202 Genève", None),
    ("KKL Luzern", "Europaplatz 1\n6003 Luzern", None),
    ("Brandenburg Gate", "Pariser Platz\n10117 Berlin\nGermany", None),
    ("Eiffel Tower", "5 Avenue Anatole France\n75007 Paris\nFrance", None),
    ("Empire State Building", "350 5th Avenue\nNew York, NY 10118\nUSA", None),
):
    slug = name.lower().replace(" ", "-").replace("ü", "ue")
    latitude, longitude = coordinates or (None, None)
    Site.objects.get_or_create(
        slug=slug,
        defaults={
            "name": name,
            "region": regions.get(address.splitlines()[-1], switzerland),
            "physical_address": address,
            "latitude": latitude,
            "longitude": longitude,
        },
    )
print("seeded")
