import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import kaufda
from kaufda import extract_base_unit, extract_price_of_base_unit

class TestExtractBaseUnit(unittest.TestCase):

    def test_3er_match_multiplier_grams(self):
        # "4 x 125g" -> 4 * 125g = 500g = 0.5kg
        result = extract_base_unit("4 x 125g")
        self.assertEqual(result, (0.5, "kg"))

    def test_3er_match_multiplier_milliliters(self):
        # "2 x 500ml" -> 2 * 500ml = 1000ml = 1.0l
        result = extract_base_unit("2 x 500ml")
        self.assertEqual(result, (1.0, "l"))

    def test_2er_match_simple_grams(self):
        # "100g" -> 100g = 0.1kg
        result = extract_base_unit("100g")
        self.assertEqual(result, (0.1, "kg"))

    def test_2er_match_simple_kilograms(self):
        # "2kg" -> 2.0kg
        result = extract_base_unit("2kg")
        self.assertEqual(result, (2.0, "kg"))

    def test_2er_match_simple_liters(self):
        # "1l" -> 1.0l
        result = extract_base_unit("1l")
        self.assertEqual(result, (1.0, "l"))

    def test_2er_match_dash_grams(self):
        # "100-g-Pckg" -> 100g = 0.1kg
        result = extract_base_unit("100-g-Pckg")
        self.assertEqual(result, (0.1, "kg"))

    def test_1er_match_per_kg(self):
        # "15.23 / kg" -> 1.0kg
        result = extract_base_unit("15.23 / kg")
        self.assertEqual(result, (1.0, "kg"))

    def test_1er_match_kg_equals(self):
        # "1 kg = ..." -> 1.0kg
        result = extract_base_unit("1 kg = 46.13")
        self.assertEqual(result, (1.0, "kg"))

    def test_1er_match_pro_kg(self):
        # "pro kg" -> 1.0kg
        result = extract_base_unit("pro kg")
        self.assertEqual(result, (1.0, "kg"))

    def test_1er_match_je_liter(self):
        # "je liter" -> 1.0l
        result = extract_base_unit("je liter")
        self.assertEqual(result, (1.0, "liter"))

    def test_no_match(self):
        # Kein Match -> (None, None)
        result = extract_base_unit("keine Einheit hier")
        self.assertEqual(result, (None, None))

    def test_case_insensitive(self):
        # Groß-/Kleinschreibung ignorieren
        result = extract_base_unit("4 X 125g")
        self.assertEqual(result, (0.5, "kg"))

    def test_mixed_units(self):
        # Mehrere Einheiten, aber erster Match zählt
        result = extract_base_unit("100g und 1kg")
        self.assertEqual(result, (0.1, "kg"))

    def test_range(self):
        # Mehrere Einheiten, aber erster Match zählt
        result = extract_base_unit("1kg = 11,63–6,20")
        self.assertEqual(result, (1.0, "kg"))


class TestExtractPriceOfBaseUnit(unittest.TestCase):

    def test_per_kg(self):
        # "15.23 / kg" -> 15.23
        result = extract_price_of_base_unit("15.23 / kg")
        self.assertEqual(result, 15.23)

    def test_kg_equals(self):
        # "1 kg = 15.23" -> 15.23
        result = extract_price_of_base_unit("1 kg = 15.23")
        self.assertEqual(result, 15.23)

    def test_comma_separator(self):
        # "15,23 / kg" -> 15.23
        result = extract_price_of_base_unit("15,23 / kg")
        self.assertEqual(result, 15.23)

    def test_with_eur(self):
        # "15.23 EUR / kg" -> 15.23
        result = extract_price_of_base_unit("15.23 EUR / kg")
        self.assertEqual(result, 15.23)

    def test_with_euro_symbol(self):
        # "15.23 € / kg" -> 15.23
        result = extract_price_of_base_unit("15.23 € / kg")
        self.assertEqual(result, 15.23)

    def test_dash_price(self):
        # "10,- EUR / kg" -> 10.00
        result = extract_price_of_base_unit("10,- EUR / kg")
        self.assertEqual(result, 10.00)

    def test_dot_dash_price(self):
        # "10.- EUR / kg" -> 10.00
        result = extract_price_of_base_unit("10.- EUR / kg")
        self.assertEqual(result, 10.00)

    def test_ml_unit(self):
        # "5.50 / ml" -> 5.50
        result = extract_price_of_base_unit("5.50 / ml")
        self.assertEqual(result, 5.50)

    def test_l_equals(self):
        # "1 l = 2.99" -> 2.99
        result = extract_price_of_base_unit("1 l = 2.99")
        self.assertEqual(result, 2.99)

    def test_no_match(self):
        # Kein Preis gefunden -> None
        result = extract_price_of_base_unit("kein Preis hier")
        self.assertIsNone(result)

    def test_invalid_number(self):
        # Ungültige Zahl -> None
        result = extract_price_of_base_unit("abc / kg")
        self.assertIsNone(result)

    def test_case_insensitive(self):
        # Groß-/Kleinschreibung ignorieren
        result = extract_price_of_base_unit("15.23 / KG")
        self.assertEqual(result, 15.23)

    def test_multiple_matches(self):
        # Mehrere Matches, aber erster zählt
        result = extract_price_of_base_unit("15.23 / kg und 20.00 / l")
        self.assertEqual(result, 15.23)

    def test_range(self):
        # Mehrere Einheiten, aber erster Match zählt
        result = extract_price_of_base_unit("1kg = 11,63–6,20")
        self.assertEqual(result, 6.2)


class TestKaufdaOffers(unittest.TestCase):

    def setUp(self):
        self.item = {
            "id": "offer-1",
            "type": "OFFER",
            "title": "Ungesalzen",
            "brand": "Musterhof",
            "description": "250-g-Packung",
            "publisherName": "Rewe",
            "categories": ["Butter"],
            "categoryPaths": [[{"name": "Milchprodukte"}, {"name": "Butter"}]],
            "parentContent": {"id": "brochure-1"},
            "validFrom": "2026-10-28T23:00:00.000+0000",
            "validUntil": "2026-10-31T23:00:00.000+0000",
            "prices": {
                "mainPrice": 1.590000033378601,
                "secondaryPrice": 3.29,
                "priceRange": False,
                "priceByBaseUnit": "(1 kg = 6.36)",
                "currencyCode": "EUR",
                "conditions": [{"other": "Mit App"}],
            },
            "offerImages": {"url": {"normal": "https://example.com/offer.jpg"}},
        }
        self.request = kaufda.SearchRequest("Butter", ["Butter"], ["vegan"], ["Butter", "Landbutter"])

    def test_api_search_preserves_filters_and_deduplicates(self):
        excluded = dict(self.item, description="vegan", id="excluded")
        wrong_publisher = dict(self.item, publisherName="Kaufland", id="other")
        no_price = dict(self.item, id="no-price", prices={"mainPrice": 0, "secondaryPrice": 1.99})
        duplicate = dict(self.item, description="Verschiedene Sorten, 250-g-Packung", id="duplicate")
        other_week = dict(self.item, id="next-week", validFrom="2026-11-02", validUntil="2026-11-07")
        response = Mock(status_code=200)
        response.json.return_value = {"searchResults": {"contents": {
            "offers": [self.item, excluded, wrong_publisher, no_price, duplicate, other_week],
        }}}
        with patch.object(kaufda, "fetch", return_value=response) as fetch:
            results = kaufda.search_article(self.request, [" REWE "])

        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.kwargs["params"]["query"], "Landbutter")
        self.assertEqual(fetch.call_args.kwargs["params"]["lat"], 47.9656255)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].pub_dates, [(date(2026, 10, 29), date(2026, 10, 31))])
        self.assertEqual(results[0].deals[0].price_max, 1.59)
        self.assertEqual(kaufda.extract_normalized_price(results[0])[1:], (6.36, "kg"))

        with tempfile.TemporaryDirectory() as output:
            html = kaufda.generate_html_table(Path(output) / "index.html", {"Milchprodukte": results}, date(2026, 10, 28))
        self.assertIn("6.36€/kg", html)
        self.assertIn("Musterhof Ungesalzen", html)
        self.assertIn("Do 29.10 - Sa 31.10", html)
        self.assertIn("Mit App", html)
        self.assertEqual(html.count("https://example.com/offer.jpg"), 1)

    def test_api_search_continues_to_the_next_page(self):
        first = Mock(status_code=200)
        first.json.return_value = {"searchResults": {
            "contents": {"offers": [self.item]}, "metadata": {"contentCount": {"offer": 25}},
        }}
        next_offer = dict(self.item, id="offer-2")
        second = Mock(status_code=200)
        second.json.return_value = {"searchResults": {"contents": {"offers": [next_offer]}}}
        with patch.object(kaufda, "fetch", side_effect=[first, second]) as fetch:
            self.assertEqual(kaufda.search_offers("Butter"), [self.item, next_offer])
        self.assertEqual(fetch.call_args.kwargs["params"]["offset"], 24)

    def test_api_search_uses_parent_validity_if_offer_dates_are_missing(self):
        item = dict(self.item, validFrom=None, validUntil=None)
        response = Mock(status_code=200)
        response.json.return_value = {"searchResults": {"contents": {
            "offers": [item], "brochures": [{"content": {
                "contentId": "brochure-1", "validFrom": "2026-10-26", "validUntil": "2026-10-31",
            }}],
        }}}
        with patch.object(kaufda, "fetch", return_value=response):
            result = kaufda.extract_offer(kaufda.search_offers("Butter")[0], self.request)
        self.assertEqual(result.pub_dates, [(date(2026, 10, 26), date(2026, 10, 31))])

    def test_search_uses_regional_html_if_endpoint_is_gone(self):
        page = {"props": {"pageProps": {"pageInformation": {
            "location": {"zip": "83607"}, "offers": {"main": {"items": [self.item]}},
        }}}}
        html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(page)}</script>'
        with patch.object(kaufda, "fetch", side_effect=[Mock(status_code=404), Mock(status_code=200, text=html)]) as fetch:
            self.assertEqual(kaufda.search_offers("Hähnchen Brust"), [self.item])
        self.assertEqual(fetch.call_args.args[0], "https://www.kaufda.de/Holzkirchen-Oberbay/Angebote/Haehnchen-Brust")

    def test_aldi_offers_can_inherit_the_brochure_period(self):
        period = (date(2026, 10, 26), date(2026, 10, 31))
        brochure_offer = {"content": {
            "products": [{"name": "Pflanzliche Butter", "description": [{"paragraph": "vegan"}]},
                         {"name": "Butter", "description": [{"paragraph": "250 g"}]}],
            "deals": [{"type": "SALES_PRICE", "min": 1.25, "priceByBaseUnit": "5 / kg"}],
        }}
        with patch.object(kaufda, "search_offers", return_value=[]):
            result, = kaufda.search_article(self.request, ["aldi süd"], [(brochure_offer, period)])
        self.assertEqual(result.pub_dates, [period])
        self.assertEqual(kaufda.extract_normalized_price(result)[1:], (5, "kg"))

    def test_aldi_brochure_can_be_listed_in_the_viewer_section(self):
        brochure = {"publisher": {"name": "ALDI SÜD"}, "contentId": "aldi-brochure",
                    "validFrom": "2026-10-26", "validUntil": "2026-10-31"}
        page = {"brochures": {"viewer": [brochure], "publisher": []}}
        response = Mock(ok=True)
        response.json.return_value = {"contents": [{"offers": [{"content": {"id": "aldi-offer"}}]}]}
        with patch.object(kaufda, "regional_page", return_value=page), patch.object(kaufda, "fetch", return_value=response) as fetch:
            offers = kaufda.load_aldi_offers()
        self.assertEqual(fetch.call_args.args[0], "https://content-viewer-be.kaufda.de/v1/brochures/aldi-brochure/pages")
        self.assertEqual(offers, [({"content": {"id": "aldi-offer"}}, (date(2026, 10, 26), date(2026, 10, 31)))])

    def test_slash_separated_unit_prices(self):
        self.assertEqual(extract_price_of_base_unit("kg=18.92/16.25/15.10"), 15.10)
        self.assertEqual(extract_base_unit("1.000-g-Packung"), (1.0, "kg"))
        deal = kaufda.Deal("SALES_PRICE", 1.29, 1.49, "kg-Preis", "", [])
        result = kaufda.SearchResult("Lidl", "Ananas", None, (deal,), "Ananas", [])
        self.assertEqual(kaufda.extract_normalized_price(result)[1:], (1.29, "kg"))

    def test_gin_filter_ignores_category_only_matches(self):
        drinks = kaufda.load_config()["articles"]["Getränke🍻"]
        request, = kaufda.SearchRequest.from_config(next(item for item in drinks if isinstance(item, dict) and "Gin" in item))
        self.assertFalse(kaufda.matches_product("Captain Morgan", ["Gin"], [], request))
        self.assertTrue(kaufda.matches_product("Dry Gin", ["Spirituosen"], [], request))


if __name__ == '__main__':
    unittest.main()
