# End-to-end checks of the bulk page against the seeded demo, without lookups; rolled back at the end:
#   docker compose exec netbox sh -c "/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/smoke.py"
import sys

from core.models import ObjectChange, ObjectType
from dcim.models import Site
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from users.models import ObjectPermission

settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "testserver"]
User = get_user_model()
URL = "/dcim/sites/geocode/"
failed = 0


def check(cond, msg):
    global failed
    failed += not cond
    print("ok  " if cond else "FAIL", msg)


def token(site, latitude="47.5", longitude="8.5", stamp=None):
    return f"{site.pk}|{latitude}|{longitude}|{stamp or site.last_updated.isoformat()}"


with transaction.atomic():
    admin = Client()
    admin.force_login(User.objects.get(username="admin"))
    site, other = Site.objects.get(slug="kunstmuseum-basel"), Site.objects.get(slug="brandenburg-gate")

    check(b'name="_geocode"' in admin.get("/dcim/sites/").content, "button under the site list")
    page = admin.post(URL, {"pk": [site.pk, other.pk], "return_url": "https://evil.example/"})
    check(page.content.count(b"data-pk=") == 2, "preview lists the selection")
    check(b"evil.example" not in page.content, "foreign return URL is ignored")
    page = admin.post(f"{URL}?q=brandenburg", {"_all": "on"})
    check(page.content.count(b"data-pk=") == 1, "select all uses the filter of the list")
    site.refresh_from_db()
    check(str(site.latitude) == "47.550000", "preview changes nothing")

    old = token(site)
    admin.post(URL, {"_apply": "", "apply": [old]})
    site.refresh_from_db()
    check((str(site.latitude), str(site.longitude)) == ("47.500000", "8.500000"), "ticked row is saved")
    change = ObjectChange.objects.filter(changed_object_id=site.pk, action="update").order_by("-time").first()
    check(change and float(change.prechange_data["latitude"]) == 47.55, "changelog has the old value")
    check(change and float(change.postchange_data["latitude"]) == 47.5, "changelog has the new value")

    page = admin.post(URL, {"_apply": "", "apply": [token(site, "10", stamp=old.split("|")[3])]}, follow=True)
    site.refresh_from_db()
    check(str(site.latitude) == "47.500000" and "changed since the preview" in page.content.decode(), "stale row is skipped")
    for bad in (token(site, "95"), token(site, "NaN"), "x", f"{site.pk}|1|2"):
        status = admin.post(URL, {"_apply": "", "apply": [bad]}).status_code
        site.refresh_from_db()
        check(status == 302 and str(site.latitude) == "47.500000", f"bad row is skipped: {bad[:20]}")

    user = User.objects.create_user("limited", password="x")
    client = Client()
    client.force_login(user)
    check(client.post(URL, {"pk": [site.pk]}).status_code == 403, "no permission")
    permission = ObjectPermission.objects.create(
        name="one site", actions=["view", "change"], constraints={"slug": "brandenburg-gate"}
    )
    permission.object_types.add(ObjectType.objects.get_for_model(Site))
    permission.users.add(user)
    client.force_login(User.objects.get(pk=user.pk))
    check(client.post(URL, {"pk": [site.pk, other.pk]}).content.count(b"data-pk=") == 1, "preview respects constraints")
    client.post(URL, {"_apply": "", "apply": [token(site, "1"), token(other, "52.5")]})
    site.refresh_from_db()
    other.refresh_from_db()
    check((str(site.latitude), str(other.latitude)) == ("47.500000", "52.500000"), "apply respects constraints")
    check(Client().post(URL, {"pk": [site.pk]}).status_code == 302, "login required")
    transaction.set_rollback(True)

print("FAILED" if failed else "all ok")
sys.exit(bool(failed))
