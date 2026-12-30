import re
import unicodedata

# geoadmin label, e.g. "Rue Centrale / Zentralstrasse 2 <b>2502 Biel/Bienne</b>"
_LABEL_RE = re.compile(r"^\s*(?P<street>.*?)\s*<b>\s*(?P<zip>\d{4})\s+(?P<city>.+?)\s*</b>")


def _words(text: str) -> list[str]:
    """Lower case words without accents; Strasse/Str. unified, "2 d" joined to "2d"."""
    text = unicodedata.normalize("NFKD", text.replace("ß", "ss"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"strasse\b", "str", text)
    text = re.sub(r"\b(\d+)[ \t]+([a-z])\b", r"\1\2", text)
    return re.findall(r"[a-z0-9]+", text)


def matches_swiss_label(address: str, label: str) -> bool:
    """
    True if street, house number, postal code and city of a geoadmin label are all in the address.
    The postal code may differ for 3003 Bern.
    geoadmin only knows Swiss addresses and returns the closest one, also for addresses abroad.
    """
    match = _LABEL_RE.match(label or "")
    if not match:
        return False
    wanted = set(_words(address))

    # 3003 Bern is the postal code of the federal administration; geoadmin has the geographic one (e.g. 3011)
    if match["zip"] not in wanted and not ("3003" in wanted and _words(match["city"]) == ["bern"]):
        return False

    # Bilingual cities: one name is enough ("Biel/Bienne"); short words like "La" do not count
    city = _words(match["city"])
    city = [word for word in city if len(word) >= 3] or city
    if not wanted.intersection(city):
        return False

    street, number = match["street"], ""
    head, _, last = street.rpartition(" ")
    if any(c.isdigit() for c in last):
        street, number = head, last
    if not wanted.issuperset(_words(number)):
        return False
    # Bilingual streets: one complete name is enough
    names = [words for words in map(_words, street.split("/")) if words]
    return any(wanted.issuperset(words) for words in names)
