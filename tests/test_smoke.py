"""No-network smoke checks for the combined local price checker.

Run from the project root:
  py -3 -m unittest discover -s tests -v
"""
import sys
import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from gui import suggest_store_name
from wb_scraper import normalize_destination, normalize_store_url, _read_products
from wb_cookie_store import (active_cookie_records, has_required_wb_cookie,
                              bearer_from_wb_cookies)
from wb_destinations import load_destinations, save_destinations
from xlsx_export import to_xlsx
from runtime_paths import app_dir, user_data_dir
from google_sheets import TABS, normalize as normalize_sheet_rows


class SmokeTests(unittest.TestCase):
    def test_runtime_paths_are_inside_project(self):
        root = app_dir().resolve()
        data = user_data_dir().resolve()
        self.assertEqual(data.parent, root / "user_data")
        self.assertTrue(data.is_relative_to(root))

    def test_google_sheets_normalization_for_both_markets(self):
        self.assertEqual(TABS["OZON"], "Проверка цен OZON")
        self.assertEqual(TABS["WB"], "Проверка цен WB")
        self.assertEqual(
            normalize_sheet_rows([
                {"article": "1234567", "price": 1250},
                {"article": "7654321", "price": None},
            ]),
            {"1234567": 1250, "7654321": None},
        )

    def test_defaults_and_store_names(self):
        self.assertEqual(suggest_store_name("WB", "https://www.wildberries.ru/seller/215484/"), "JKeratin")
        self.assertEqual(suggest_store_name("OZON", "https://www.ozon.ru/seller/jkeratin/"), "JKeratin")
        self.assertEqual(suggest_store_name("WB", "https://www.wildberries.ru/seller/1234/"), "seller_1234")

    def test_wb_url_validation(self):
        self.assertEqual(normalize_store_url("https://www.wildberries.ru/seller/215484/"), "https://www.wildberries.ru/seller/215484/")
        for invalid in ("http://www.wildberries.ru/seller/215484/", "https://other.example/seller/1/", "https://www.wildberries.ru/seller/1/?x=2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_store_url(invalid)

    def test_destination_validation(self):
        self.assertEqual(normalize_destination("-1257786"), "-1257786")
        with self.assertRaises(ValueError):
            normalize_destination("Москва")

    def test_wb_prices_are_kopecks(self):
        result = _read_products({"products": [
            {"id": 1234567, "name": "Тест", "sizes": [{"price": {"product": 123400, "basic": 234500}}]},
            {"id": 4567890, "name": "Тест 2", "sizes": []}
        ]})
        self.assertEqual(result[0]["price"], 1234)
        self.assertEqual(result[0]["old_price"], 2345)
        self.assertIsNone(result[1]["price"])

    def test_wb_cookie_filtering(self):
        rows = active_cookie_records([
            {"name": "good", "value": "secret", "domain": ".wildberries.ru", "expires": 0},
            {"name": "expired", "value": "old", "domain": ".wildberries.ru", "expires": 99},
            {"name": "other", "value": "x", "domain": ".example.com", "expires": 0},
        ], now=100)
        self.assertEqual([row["name"] for row in rows], ["good"])
        self.assertEqual(rows[0]["value"], "secret")

    def test_wb_bearer_is_read_from_access_token_cookie(self):
        cookies = [
            {"name": "x_wbaas_token", "value": "wbaas-placeholder", "domain": ".wildberries.ru"},
            {"name": "wbid-sdk-access-token", "value": "bearer-placeholder", "domain": ".wildberries.ru"},
        ]
        self.assertEqual(bearer_from_wb_cookies(cookies), "bearer-placeholder")
        self.assertTrue(has_required_wb_cookie(cookies))

    def test_wb_auth_cookie_marker(self):
        self.assertTrue(has_required_wb_cookie([
            {"name": "x_wbaas_token", "value": "token", "domain": ".wildberries.ru"},
            {"name": "wbid-sdk-access-token", "value": "access", "domain": ".wildberries.ru"},
        ]))
        self.assertFalse(has_required_wb_cookie([
            {"name": "x_wbaas_token", "value": "token", "domain": ".wildberries.ru"}
        ]))
        self.assertFalse(has_required_wb_cookie([
            {"name": "session", "value": "anonymous", "domain": ".wildberries.ru"}
        ]))

    def test_wb_destination_storage(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wb_destinations.json"
            initial = load_destinations(path)
            self.assertEqual(initial["Москва"], "-1257786")
            initial["Тестовый город"] = "123456"
            save_destinations(initial, path)
            loaded = load_destinations(path)
            self.assertEqual(loaded["Тестовый город"], "123456")
            self.assertEqual(loaded["Казань"], "-2133462")

    def test_excel_can_be_parsed(self):
        binary = to_xlsx([{"article": "1234567", "price": 1250}], sheet_name="Цены WB")
        with ZipFile(BytesIO(binary)) as zf:
            workbook = ET.fromstring(zf.read("xl/workbook.xml"))
            sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        self.assertEqual(workbook.find(f".//{namespace}sheet").attrib["name"], "Цены WB")
        self.assertIsNotNone(sheet.find(f".//{namespace}sheetData"))


if __name__ == "__main__":
    unittest.main()
