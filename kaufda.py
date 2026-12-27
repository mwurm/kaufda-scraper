import json
import os
import re
import time as time_module
import warnings
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import escape
from math import isfinite
from typing import Iterable
from typing import List, Dict
from urllib.parse import quote
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv, find_dotenv
from requests import RequestException
from requests_cache import CachedSession

load_dotenv(find_dotenv())
requests_cache_session = CachedSession(
    os.getenv("REQUESTS_CACHE_DB_PATH") or "requests_cache.sqlite", expire_after=timedelta(hours=6)
)

TAGE = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']
MEDALS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣"]

KAUFDA = "https://www.kaufda.de"
LOCATION = {"lat": 47.9656255, "lng": 11.7539218}
REGIONAL_URL = f"{KAUFDA}/Holzkirchen-Oberbay"
ALDI_URL = f"{REGIONAL_URL}/ALDI-SUeD/p-r90"
SEARCH_PAGE_SIZE = 24
BERLIN = ZoneInfo("Europe/Berlin")
NEXT_DATA = re.compile(r'''<script\b[^>]*\bid=["']__NEXT_DATA__["'][^>]*>(.*?)</script>''', re.DOTALL)


def normalize_price(text: str) -> str | None:
    """
    Vereinheitlicht Preisangaben pro kg oder l.

    Beispiele:
    "1 kg = 46.13"        -> "46.13 EUR/kg"
    "15.98 / kg"          -> "15.98 EUR/kg"
    "1kg = 11,63–6,20"    -> "6.20–11.63 EUR/kg"
    "1 l = 1.80"          -> "1.80 EUR/l"
    """

    if not text:
        return text

    original = text.lower().strip()

    # Einheit erkennen
    unit_match = re.search(r"(kg|ml|l)", original.replace(" ", ""))
    if not unit_match:
        return original

    unit = unit_match.group(1)

    # Kommas in Punkte umwandeln
    text = text.replace(",", ".")

    # Zahlen extrahieren
    numbers = re.findall(r"\d+(?:\.\d+)?", text)

    if not numbers:
        return original

    try:
        values = [Decimal(n) for n in numbers]
    except InvalidOperation:
        return original

    # Falls Form wie "1 kg = 46.13" → die "1" ignorieren
    if len(values) >= 2 and values[0] == 1:
        values = values[1:]

    if not values:
        return original

    # Einzelpreis
    if len(values) == 1:
        return f"{values[0]:.2f}€/{unit}"

    # Preisbereich
    min_val = min(values)
    max_val = max(values)

    return f"{min_val:.2f}–{max_val:.2f} EUR/{unit}"

def load_config(config_path: str = "kaufda.yaml") -> Dict:
    """Lädt die YAML-Konfigurationsdatei."""
    with open(config_path, 'r', encoding='utf-8') as file:
        return yaml.safe_load(file)

def get_all_articles(config: Dict) -> List[str]:
    """Extrahiert alle Artikel aus den Kategorien."""
    articles = []
    for category, items in config.get("articles", {}).items():
        if items:
            articles.extend(items)
    return articles


@dataclass
class SearchRequest:
    name: str
    match_any: List[str]
    match_none: List[str]
    multisearch: List[str]

    @classmethod
    def from_dict(cls, name: str, data: Dict) -> 'SearchRequest':
        """Lädt einen SearchRequest aus einem Dict."""
        return (cls(
            name=name,
            match_any=data.get('match_any', []),
            match_none=data.get('match_none', []),
            multisearch=data.get('multisearch', [])
        ))

    @classmethod
    def from_config(cls, config: Dict) -> List['SearchRequest']:
        """Lädt mehrere SearchRequests aus der Konfiguration."""
        search_requests = []
        for name, data in config.items():
            req = cls.from_dict(name, data)
            if not 'multisearch' in data:
                req.multisearch = [name]
            if not 'match_any' in data:
                req.match_any = req.multisearch
            search_requests.append(req)

        return search_requests


@dataclass(frozen=True)
class Deal:
    type: str
    price_min: float
    price_max: float
    price_by_base_unit: str | None
    description: str
    conditions: list[str]

    def price_range_str(self) -> str:
        if self.price_min == self.price_max:
            return f"{self.price_min:.2f}€"
        return f"{self.price_min:.2f}€ – {self.price_max:.2f}€"

    def normalized_price_by_base_unit(self) -> str | None:
        return normalize_price(self.price_by_base_unit)

    def extract_value_in_price_by_base_unit(self) -> float | None:
        """
        Vereinheitlicht Preisangaben pro kg oder l.

        Beispiele:
        "1 kg = 46.13"        -> 46.13
        "15.98 / kg"          -> 15.98
        "1kg = 11,63–6,20"    -> 6.2 (min value)
        "1 l = 1.80"          -> "1.80"
        """

        text = self.price_by_base_unit
        if not text:
            return None

        # Kommas in Punkte umwandeln
        text = text.replace(",", ".")

        # Zahlen extrahieren
        numbers = re.findall(r"\d+(?:\.\d+)?", text)

        if not numbers:
            return None

        try:
            values = [Decimal(n) for n in numbers]
        except InvalidOperation:
            return None

        # Falls Form wie "1 kg = 46.13" → die "1" ignorieren
        if len(values) >= 2 and values[0] == 1:
            values = values[1:]

        if not values:
            return None

        # Einzelpreis (bei mehreren: Minimum liefern)
        return float(min(values))

    def normalized_price_by_base_unit(self) -> str | None:
        return normalize_price(self.price_by_base_unit)




@dataclass(frozen=True)
class SearchResult:
    publisher_name: str
    article: str
    image_url: str | None
    deals: tuple[Deal, ...]
    description: str
    pub_dates: list[tuple[date, date]]
    product_name: str = ""

    def min_price(self) -> float:
        return min(deal.price_min for deal in self.deals)

    def __str__(self) -> str:
        obj_string =  f"{self.article} | {self.publisher_name} | {self.description} || {'|'.join([d.__str__() for d in self.deals])}"
        return obj_string

    def pub_date_strings(self) -> list[str]:
        date_strs = []
        for (start, end) in self.pub_dates:
            date_strs.append(f"{TAGE[start.weekday()]} {start.strftime('%d.%m') if start else '?'} - {TAGE[end.weekday()]} {end.strftime('%d.%m') if end else '?'}")
        return date_strs

    def has_no_deal_in_current_week(self, reference_day: date) -> bool:
        monday = reference_day - timedelta(days=reference_day.weekday())
        sunday = monday + timedelta(days=6)
        return not any(start <= sunday and end >= monday for start, end in self.pub_dates)

    def has_deal_outside_of_full_week(self, reference_day) -> bool:
        monday = reference_day - timedelta(days=reference_day.weekday())
        return any((start, end) != (monday, monday + timedelta(days=5)) for start, end in self.pub_dates)


    def to_markdown(self):
        obj_string =  f"{self.publisher_name} {self.article}: {self.description}: \n"
        obj_string +=  f"{self.image_url}\n"
        for deal in self.deals:
            if deal.type in ['RECOMMENDED_RETAIL_PRICE', 'REGULAR_PRICE']:
                continue
            obj_string += f"- {deal.price_range_str()}"
            # obj_string += f"- {deal.type}: {deal.price_range_str()}"
            if deal.conditions:
                obj_string += f" [{', '.join(deal.conditions)}]"
            if deal.price_by_base_unit:
                obj_string += f" ({deal.normalized_price_by_base_unit()})"
            obj_string += "\n"
        for (start, end) in self.pub_dates:
            obj_string += f"- {TAGE[start.weekday()]} {start.strftime('%d.%m') if start else '?'} - {TAGE[end.weekday()]} {end.strftime('%d.%m') if end else '?'}\n"

        return obj_string

    def to_sha256(self):
        return sha256(self.to_markdown().encode('utf-8')).hexdigest()

class KaufdaDataError(ValueError):
    """Die Antwort entspricht keinem bekannten kaufDA-Format."""


def fetch(url: str, *, params: dict | None = None, accept: str = "application/json"):
    response = requests_cache_session.get(
        url, params=params, headers={"Accept": accept, "User-Agent": "kaufda-scraper"},
        timeout=(5, 20),
    )
    if not getattr(response, "from_cache", False):
        time_module.sleep(2)
    if response.status_code not in (404, 410):
        response.raise_for_status()
    return response


def regional_page(url: str) -> dict | None:
    response = fetch(url, accept="text/html")
    if response.status_code in (404, 410):
        return None

    match = NEXT_DATA.search(response.text)
    try:
        info = json.loads(match[1])["props"]["pageProps"]["pageInformation"] if match else None
        if not isinstance(info, dict):
            raise TypeError("pageInformation fehlt")
    except (ValueError, KeyError, TypeError) as exc:
        raise KaufdaDataError(f"Unbekannter Seitenaufbau bei {url}.") from exc
    if str((info.get("location") or {}).get("zip")) != "83607":
        raise KaufdaDataError(f"kaufDA lieferte für {url} keine Angebote für Holzkirchen.")
    return info


def offer_period(start: str | None, end: str | None) -> tuple[date, date] | None:
    if not start or not end:
        return None

    try:
        starts_at, ends_at = datetime.fromisoformat(start), datetime.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    if starts_at.tzinfo:
        starts_at = starts_at.astimezone(BERLIN)
    if ends_at.tzinfo:
        ends_at = ends_at.astimezone(BERLIN)
    # Bei einem Zeitstempel um Mitternacht endet das Angebot am Vorabend.
    if len(end) > 10 and ends_at.time() == time.min:
        ends_at -= timedelta(microseconds=1)
    if starts_at.date() <= ends_at.date():
        return starts_at.date(), ends_at.date()
    return None


def regional_offers(term: str) -> list[dict]:
    name = term.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                                          "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"}))
    slug = "-".join(part[:1].upper() + part[1:] for part in re.findall(r"[^\W_]+", name))
    if not slug:
        return []

    url = f"{REGIONAL_URL}/Angebote/{quote(slug)}"
    page = regional_page(url)
    if page is None:
        return []

    sections = page.get("offers") or {}
    if not isinstance(sections.get("main", {}).get("items"), list):
        raise KaufdaDataError(f"Angebotsliste fehlt auf {url}.")
    return [
        item
        for key in ("main", "otherPublishers", "topRanked")
        for item in (sections.get(key) or {}).get("items", [])
    ]


def search_page(response) -> tuple[list[dict], int]:
    search = response.json()["searchResults"]
    contents = search["contents"]
    items = contents.get("offers") or []
    if not isinstance(items, list):
        raise TypeError("offers ist keine Liste")

    periods = {}
    for entry in contents.get("brochures") or []:
        brochure = entry.get("content") or {}
        for identifier in (brochure.get("id"), brochure.get("contentId")):
            if identifier is not None:
                periods[str(identifier)] = brochure

    for item in items:
        parent = item.get("parentContent") or {}
        brochure = periods.get(str(parent.get("id"))) or periods.get(str(parent.get("legacyId")), {})
        if not item.get("validFrom"):
            item["validFrom"] = brochure.get("validFrom")
        if not item.get("validUntil"):
            item["validUntil"] = brochure.get("validUntil")
    metadata = search.get("metadata") or {}
    total = (metadata.get("contentCount") or {}).get("offer")
    return items, total if isinstance(total, int) else len(items)


def search_offers(term: str) -> list[dict]:
    url = f"{KAUFDA}/api/search"
    params = {"query": term, **LOCATION, "limit": SEARCH_PAGE_SIZE}
    response = fetch(url, params={**params, "offset": 0})
    if response.status_code in (404, 410):
        return regional_offers(term)

    try:
        items, total = search_page(response)
        seen_ids = {item.get("id") for item in items}
        for offset in range(SEARCH_PAGE_SIZE, total, SEARCH_PAGE_SIZE):
            if not items:
                break
            response = fetch(url, params={**params, "offset": offset})
            if response.status_code in (404, 410):
                break
            page_items, _ = search_page(response)
            new_items = [item for item in page_items if item.get("id") not in seen_ids]
            if not new_items:
                break
            items.extend(new_items)
            seen_ids.update(item.get("id") for item in new_items)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        # Der JSON-Endpunkt kann auf HTML umleiten, wenn kaufDA die Suche umstellt.
        items = regional_offers(term)
        if not items:
            raise KaufdaDataError(f"Keine lesbare kaufDA-Suchantwort für {term!r}.") from exc
    return items or regional_offers(term)


def price_value(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0:
        return round(value, 2) or None
    return None


def condition_text(conditions: list[dict] | None) -> list[str]:
    return [
        value.strip()
        for condition in conditions or []
        for value in condition.values()
        if isinstance(value, str) and value.strip()
    ]


def matches_product(description: str, categories: list, paths: list, search: SearchRequest) -> bool:
    context = [description, *categories]
    for path in paths:
        nodes = [path] if isinstance(path, dict) else path
        context.append("/".join(node.get("name", "") for node in nodes))
    text = "; ".join(context)
    return (
        any(re.search(pattern, text, re.IGNORECASE) for pattern in search.match_any)
        and not any(re.search(pattern, text, re.IGNORECASE) for pattern in search.match_none or [])
    )


def extract_offer(item: dict, search: SearchRequest) -> SearchResult | None:
    if item.get("type") != "OFFER" or not item.get("title") or not item.get("publisherName"):
        return None

    prices = item.get("prices") or {}
    main_price = price_value(prices.get("mainPrice"))
    if main_price is None or prices.get("currencyCode") not in (None, "", "EUR"):
        return None

    product_name = " ".join(part for part in (item.get("brand"), item["title"]) if part)
    description = " ".join(part for part in (product_name, item.get("description")) if part)
    if not matches_product(description, item.get("categories") or [], item.get("categoryPaths") or [], search):
        return None

    period = offer_period(item.get("validFrom"), item.get("validUntil"))
    if not period:
        parent = item.get("parentContent") or {}
        identifier = parent.get("id")
        if identifier:
            url = f"https://content-viewer-be.kaufda.de/v1/brochures/{quote(str(identifier), safe='')}"
            response = fetch(url, params=LOCATION)
            if response.ok:
                brochure = response.json().get("content") or {}
                period = offer_period(item.get("validFrom") or brochure.get("validFrom"),
                                      item.get("validUntil") or brochure.get("validUntil"))
    if not period:
        return None

    other_price = price_value(prices.get("secondaryPrice")) if prices.get("priceRange") else None
    low, high = sorted((main_price, other_price or main_price))
    deal = Deal("SALES_PRICE", low, high, prices.get("priceByBaseUnit"),
                (prices.get("description") or "").strip(), condition_text(prices.get("conditions")))
    images = (item.get("offerImages") or {}).get("url") or {}
    image_url = images.get("normal") or images.get("large") or images.get("thumbnail")
    return SearchResult(item["publisherName"], search.name, image_url, (deal,), description, [period], product_name)


def load_aldi_offers() -> list[tuple[dict, tuple[date, date]]]:
    """Lädt die Angebote aus den regionalen ALDI-SÜD-Prospekten."""
    try:
        page = regional_page(ALDI_URL)
    except (RequestException, KaufdaDataError) as exc:
        warnings.warn(f"ALDI-SÜD-Prospekte konnten nicht geladen werden: {exc}")
        return []

    offers = []
    sections = (page or {}).get("brochures") or {}
    brochures = {}
    for section in ("viewer", "publisher"):
        for brochure in sections.get(section) or []:
            identifier = brochure.get("contentId")
            publisher = (brochure.get("publisher") or {}).get("name", "")
            if identifier and publisher.casefold() == "aldi süd":
                brochures.setdefault(identifier, brochure)

    for identifier, brochure in brochures.items():
        period = offer_period(brochure.get("validFrom"), brochure.get("validUntil"))
        if not period:
            continue
        url = f"https://content-viewer-be.kaufda.de/v1/brochures/{quote(str(identifier), safe='')}/pages"
        try:
            response = fetch(url, params={**LOCATION, "partner": "kaufda_web", "brochureKey": ""})
            if not response.ok:
                response.raise_for_status()
            for page_content in response.json()["contents"]:
                offers.extend((entry, period) for entry in page_content.get("offers") or [])
        except (RequestException, ValueError, KeyError, TypeError, AttributeError) as exc:
            warnings.warn(f"ALDI-SÜD-Prospekt {identifier} konnte nicht gelesen werden: {exc}")
    return offers


def extract_aldi_offer(entry: dict, search: SearchRequest, brochure_period: tuple[date, date]) -> SearchResult | None:
    content = entry.get("content") or {}
    for product in content.get("products") or []:
        description = " ".join(part for part in [
            product.get("name"), *(desc.get("paragraph") for desc in product.get("description") or []),
        ] if part)
        if not matches_product(description, [], product.get("categoryPaths") or [], search):
            continue

        deals = []
        for raw in content.get("deals") or []:
            prices = [value for key in ("min", "max") if (value := price_value(raw.get(key))) is not None]
            if prices and raw.get("currencyCode", "EUR") == "EUR":
                deals.append(Deal(raw.get("type") or "SALES_PRICE", min(prices), max(prices), raw.get("priceByBaseUnit"),
                                  raw.get("description") or "", condition_text(raw.get("conditions"))))
        if not deals:
            return None

        periods = []
        for profile in content.get("publicationProfiles") or []:
            validity = profile.get("validity") or {}
            period = offer_period(validity.get("startDate"), validity.get("endDate"))
            if period:
                periods.append(period)
        image = content.get("image")
        image_url = image.get("url") if isinstance(image, dict) else image
        return SearchResult("ALDI SÜD", search.name, image_url, tuple(deals), description,
                            periods or [brochure_period], product.get("name") or "")
    return None


def search_article(search_req: SearchRequest, preffered_publishers: List[str] | None = None,
                   aldi_offers: list | None = None) -> List[SearchResult]:
    publishers = {publisher.strip().casefold() for publisher in preffered_publishers or []}
    found = []
    for term in dict.fromkeys(search_req.multisearch):
        for item in search_offers(term):
            publisher = item.get("publisherName") or ""
            if publishers and publisher.casefold() not in publishers:
                continue
            result = extract_offer(item, search_req)
            if result:
                found.append(result)

    if not publishers or "aldi süd" in publishers:
        if aldi_offers is None:
            aldi_offers = load_aldi_offers()
        for entry, brochure_period in aldi_offers:
            result = extract_aldi_offer(entry, search_req, brochure_period)
            if result:
                found.append(result)

    unique = {}
    for result in found:
        deal, unit_price, unit = extract_normalized_price(result)
        key = (result.publisher_name.casefold(), (result.product_name or result.description).casefold(),
               deal.price_min, deal.price_max, unit_price, unit, tuple(sorted(result.pub_dates)),
               tuple(condition.casefold() for condition in deal.conditions))
        unique.setdefault(key, result)
    return list(unique.values())


def run_search_req(search_request: SearchRequest, publishers: List[str] | None = None,
                   aldi_offers: list | None = None):

    results = search_article(search_request, publishers, aldi_offers)

    if results:
        print(f"## {search_request.name}")
        for result in sorted(results, key=lambda r: r.min_price()):
            print(result.to_markdown())
        return results
    else:
        return []


QUANTITY = r"(?:\d{1,3}(?:\.\d{3})+|\d+(?:[.,]\d+)?)"
UNIT = r"(?:kg|liter|ml|g|l|stück|stk|st)\b"


def extract_base_unit(text: str | None) -> tuple[float | None, str | None]:
    if not text:
        return None, None

    # Grundpreisangaben haben Vorrang vor zufälligen Mengen im übrigen Text.
    patterns = [
        rf"(?:(?P<quantity>{QUANTITY})\s*)?(?P<unit>{UNIT})\s*=|"
        rf"(?P<per_unit>{UNIT})-preis",
        rf"/\s*(?:(?P<quantity>{QUANTITY})\s*)?(?P<unit>{UNIT})",
        rf"(?P<count>\d+)\s*[x×]\s*(?P<quantity>{QUANTITY})\s*-?\s*(?P<unit>{UNIT})",
        rf"(?P<quantity>{QUANTITY})\s*-?\s*(?P<unit>{UNIT})",
        rf"\b(?:pro|je)\s+(?P<unit>{UNIT})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        parts = match.groupdict()
        unit = (parts.get("unit") or parts["per_unit"]).lower()
        quantity = parts.get("quantity") or "1"
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", quantity):
            quantity = quantity.replace(".", "")
        amount = float(quantity.replace(",", ".")) * int(parts.get("count") or 1)
        if amount <= 0:
            return None, None
        if unit == "g":
            return amount / 1000, "kg"
        if unit == "ml":
            return amount / 1000, "l"
        if unit in ("st", "stk", "stück"):
            unit = "Stück"
        return amount, unit
    return None, None


def extract_price_of_base_unit(text: str | None) -> float | None:
    if not text:
        return None

    text = re.sub(r"[.,]-", ",00", text)
    text = re.sub(r"EUR|€", "", text, flags=re.IGNORECASE)
    amount = r"\d+(?:[.,]\d+)?"
    prices = rf"{amount}(?:\s*[-–/]\s*{amount})*"
    for pattern in [
        rf"({prices})\s*/\s*(?:{QUANTITY}\s*)?{UNIT}",
        rf"{UNIT}\s*(?:=|-preis)\s*(?:ab\s+)?({prices})",
    ]:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            amounts = re.findall(amount, match[1])
            return min(float(value.replace(",", ".")) for value in amounts)
    return None


def extract_normalized_price(result: SearchResult) -> tuple[Deal, float, str]:
    offer_deals = [deal for deal in result.deals if deal.type not in ("REGULAR_PRICE", "RECOMMENDED_RETAIL_PRICE")]
    deals = offer_deals or result.deals
    best_deal = min(deals, key=lambda deal: deal.price_min)
    for deal in deals:
        quantity, unit = extract_base_unit(deal.price_by_base_unit)
        price = extract_price_of_base_unit(deal.price_by_base_unit)
        if quantity and price is None and re.fullmatch(
            rf"\s*(?:{UNIT}-preis|(?:pro|je)\s+{UNIT})\s*", deal.price_by_base_unit, re.IGNORECASE
        ):
            price = deal.price_min
        if quantity and price is not None and price > 0:
            return deal, price / quantity, "l" if unit == "liter" else unit

    quantity, unit = extract_base_unit(result.description)
    if quantity:
        price = extract_price_of_base_unit(result.description) or best_deal.price_min
        return best_deal, price / quantity, "l" if unit == "liter" else unit

    return best_deal, float("inf"), "?"

def detect_badges(result: SearchResult) -> str:
    text = (result.description or "").lower()
    badges = []

    if "tiefgefroren" in text:
        badges.append("❄️")

    if "bio" in text:
        badges.append("🌱")

    return " ".join(badges)


def group_by_article(results: Iterable[SearchResult], reference_day):
    grouped = defaultdict(list)

    for r in results:
        if r.has_no_deal_in_current_week(reference_day):
            continue
        normalized_price = extract_normalized_price(r)

        grouped[r.article].append({
            "store": r.publisher_name,
            "price": normalized_price[1],
            "normalized_price_with_unit_tuple": normalized_price,
            "image": r.image_url,
            "badges": detect_badges(r),
            "result_object": r
        })

    return grouped


def format_cell(rank: int, entry: dict, second_entry: dict | None, reference_day) -> str:
    medal = MEDALS[rank]

    price = entry["price"]
    normalized_price_with_unit_tuple = entry["normalized_price_with_unit_tuple"]
    store = escape(entry["store"])
    badges = entry["badges"]
    image = entry["image"] or ""
    result : SearchResult = entry["result_object"]


    deal, _, unit = normalized_price_with_unit_tuple
    extra = ""
    if rank == 0 and second_entry and isfinite(price) and isfinite(second_entry["price"]) \
            and unit == second_entry["normalized_price_with_unit_tuple"][2]:
        diff_ratio = 1 - price / second_entry["price"]
        if diff_ratio > 0.20:
            extra = " 🔥"
        elif diff_ratio < 0.05:
            extra = " ⚖️"

    badge_str = f" {badges}" if badges else ""


    img_html = ""
    if isinstance(image, str) and image.startswith(("https://", "http://")):
        img_html = f'<img src="{escape(image)}" alt="" style="width:160px;border-radius:8px;"><br>'

    price_html = f"{price:.2f}€/{unit}" if isfinite(price) else deal.price_range_str()
    product_html = f"{escape(result.product_name)}<br>" if result.product_name else ""
    details = dict.fromkeys(part for part in (deal.description, *deal.conditions) if part)
    details_html = "".join(f"<br>{escape(part)}" for part in details)

    pub_dates_html_lines = "📆" + "<br>".join(result.pub_date_strings()) if result.has_deal_outside_of_full_week(reference_day) else None

    return f"""
        <div style="text-align:center;">
            {img_html}
            <strong>{medal} {store}</strong><br>
            {product_html}
            {price_html}{extra}{badge_str}
            {"<br>" + pub_dates_html_lines if pub_dates_html_lines else ""}
            {details_html}
        </div>
    """


def generate_html_table(outfile: str, results_by_category: dict, reference_day = datetime.now().date()) -> str:
    start_of_week = reference_day + timedelta(days=(0 - reference_day.weekday()))
    end_of_week = reference_day + timedelta(days=(6 - reference_day.weekday()) % 7)

    html = f"""
    <html>
    <head>
    <meta charset="UTF-8">
    
    <style>
    button.store {{
        padding:8px 14px;
        margin-right:6px;
        border-radius:6px;
        border:1px solid #ccc;
        background:#f3f3f3;
        cursor:pointer;
    }}
    
    button.store.active {{
        background:#2b7cff;
        color:white;
        border-color:#2b7cff;
    }}
    </style>
    
    <script>
    
    let activeStore = null;
    
    function toggleStore(store) {{
        if (activeStore === store) {{
            activeStore = null;
        }} else {{
            activeStore = store;
        }}
    
        document.querySelectorAll(".store").forEach(btn=>{{
            if(activeStore === btn.dataset.store){{
                btn.classList.add("active");
            }}else{{
                btn.classList.remove("active");
            }}
        }});
    
        filterTable();
    }}
    
    function filterTable(){{
    
        const textFilter =
            document.getElementById("search").value.toLowerCase();
    
        const rows =
            document.querySelectorAll("table tr");
    
        rows.forEach((row,index)=>{{
    
            if(index===0) return;
    
            const text =
                row.innerText.toLowerCase();
    
            let visible = true;
    
            if(textFilter && !text.includes(textFilter)){{
                visible = false;
            }}
    
            if(activeStore){{
                if(!text.includes(activeStore.toLowerCase())){{
                    visible = false;
                }}
            }}
    
            row.style.display = visible ? "" : "none";
        }});
    }}
    
    </script>
    </head>
    <body style="font-family:Arial;">
        <h2>🛒 Einkaufsübersicht</h2>
        Für Woche {TAGE[start_of_week.weekday()]} {start_of_week.strftime('%d.%m')} bis {TAGE[end_of_week.weekday()]} {end_of_week.strftime('%d.%m')}
        <br>
        <small>Erstellt am {datetime.now(BERLIN).strftime('%d.%m.%Y %H:%M:%S')}.</small>
        <br><br>
        <input 
            type="text" 
            id="search" 
            onkeyup="filterTable()" 
            placeholder="🔍 Produkt oder Markt suchen..."
            style="padding:8px;width:300px;font-size:16px;"
        >
        <br><br>
    """

    for pub in load_config("kaufda.yaml").get("publishers", []):
        publisher = escape(pub.strip().upper())
        html += f"<button class='store' data-store='{publisher}' onclick=\"toggleStore(this.dataset.store)\">{publisher}</button>\n"

    RANK_COLUMNS = 6

    html += f"""
    <br><br>
    <a href="index.html">➡️ aktuelle Woche</a> <a href="index-nextweek.html">➡️ nächste Woche</a>
    """

    has_offers = False
    for (category, results) in results_by_category.items():
        grouped = group_by_article(results, reference_day)

        if len(grouped) == 0:
            continue

        has_offers = True
        html += f"\n<h3>{escape(category)}</h3>\n"
        html +=   """<table border="1" cellpadding="10" cellspacing="0" style="border-collapse:collapse;">
            <tr style="background:#f2f2f2;">
                <th>Produkt</th>
            """
        for i in range(RANK_COLUMNS):
            html += f"<th>{MEDALS[i]} Platz {i+1}</th>\n"
        html += "</tr>\n"

        for article, entries in sorted(grouped.items()):
            entries = sorted(entries, key=lambda x: x["price"] if x["price"] else float('inf'))
            max_columns = min(RANK_COLUMNS, len(entries))  # Maximal 6 Spalten, aber nicht mehr als verfügbare Einträge
            top_entries = entries[:max_columns]

            second_entry = top_entries[1] if len(top_entries) > 1 else None

            cells = []
            for i in range(RANK_COLUMNS):
                cells.append(format_cell(i, top_entries[i], second_entry, reference_day)) if i < max_columns else cells.append("")

            # Dynamische Tabellenzellen generieren
            cells_html = "".join([f"<td>{cell}</td>" for cell in cells])

            html += f"""
                        <tr>
                            <td><strong>{escape(article)}</strong></td>
                            {cells_html}
                        </tr>
                    """
        html += """
            </table>
        """

    if not has_offers:
        html += "<p>Für diese Woche sind keine passenden Angebote verfügbar.</p>"
    html += """
    </body>
    </html>
    """
    html = "\n".join(line.rstrip() for line in html.strip().splitlines()) + "\n"
    with open(outfile, "w", encoding="utf-8") as f:
        f.write(html)

    return html


def find_offers(config: dict | None = None) -> dict:
    if config is None:
        config = load_config()
    results_by_cat = {}
    publishers = config.get("publishers")
    aldi_offers = load_aldi_offers() if not publishers or any(
        publisher.strip().casefold() == "aldi süd" for publisher in publishers
    ) else []

    for category, items in config.get("articles", {}).items():
        print("")
        print(f"# {category}")

        all_results = []
        if items:
            for item in items:
                if isinstance(item, dict):
                    search_requests = SearchRequest.from_config(config=item)
                    for req in search_requests:
                        results = run_search_req(req, publishers, aldi_offers)
                        if results:
                            all_results.extend(results)

                elif isinstance(item, str):
                    results = run_search_req(
                        SearchRequest(name=item, match_any=[item], match_none=[], multisearch=[item]),
                        publishers, aldi_offers)
                    all_results.extend(results)
                else:
                    print(f"Unsupported item type: {item.__class__} in category '{category}'")
            results_by_cat[category] = all_results
    return results_by_cat


if __name__ == "__main__":
    try:
        results_by_category = find_offers()
    except (RequestException, KaufdaDataError) as exc:
        raise SystemExit(f"kaufDA-Abruf fehlgeschlagen: {exc}") from exc

    today = datetime.now(BERLIN).date()
    next_week = today + timedelta(days=7)
    if not any(group_by_article(results, day) for results in results_by_category.values() for day in (today, next_week)):
        raise SystemExit("Keine gültigen Angebote für diese oder nächste Woche gefunden. Die HTML-Dateien wurden nicht überschrieben.")
    generate_html_table("docs/index.html", results_by_category, today)
    generate_html_table("docs/index-nextweek.html", results_by_category, next_week)
