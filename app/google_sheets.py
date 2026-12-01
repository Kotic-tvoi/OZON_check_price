"""Direct Google Sheets API export for Ozon and Wildberries."""
import json
import re
from pathlib import Path
from urllib.parse import quote
from runtime_paths import app_dir

DOCUMENT = "Проверка цен"
TABS = {"OZON": "Проверка цен OZON", "WB": "Проверка цен WB"}
API = "https://sheets.googleapis.com/v4/spreadsheets"
SKU = re.compile(r"\d{7,12}\Z")

def load_connection() -> dict:
    config_file = app_dir() / "config.local.json"
    secret = app_dir() / "service-account.json"
    if not config_file.is_file() or not secret.is_file():
        raise ValueError("Положите config.local.json и service-account.json рядом с программой.")
    try:
        config = json.loads(config_file.read_text(encoding="utf-8-sig"))
        key = json.loads(secret.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Не удалось прочитать настройки Google.") from exc
    sid = config.get("spreadsheet_id", "") if isinstance(config, dict) else ""
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,}", sid):
        raise ValueError("В config.local.json указан неверный spreadsheet_id.")
    if not isinstance(key, dict) or key.get("type") != "service_account" or not key.get("client_email"):
        raise ValueError("service-account.json не является ключом сервисного аккаунта.")
    return {"sheet_id": sid, "key": secret}

def session_for(connection):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    credentials = service_account.Credentials.from_service_account_file(
        str(connection["key"]), scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return AuthorizedSession(credentials)

def response_json(response, action):
    try:
        data = response.json()
    except ValueError as exc:
        raise ValueError("Неожиданный ответ Google: " + action) from exc
    if not response.ok:
        message = data.get("error", {}).get("message", str(response.status_code)) if isinstance(data, dict) else str(response.status_code)
        raise ValueError(f"Ошибка Google ({action}): {message}")
    return data

def check_target(session, sid, tab):
    meta = response_json(session.get(API + "/" + sid, params={
        "fields": "properties(title),sheets(properties(title))"}, timeout=30), "проверка документа")
    if meta.get("properties", {}).get("title") != DOCUMENT:
        raise ValueError(f"Подключена не та Google Таблица. Ожидается «{DOCUMENT}».")
    tabs = {x.get("properties", {}).get("title") for x in meta.get("sheets", [])}
    if tab not in tabs:
        response_json(session.post(API + "/" + sid + ":batchUpdate", timeout=30,
            json={"requests": [{"addSheet": {"properties": {"title": tab}}}]}), "создание листа")

def read_range(session, sid, tab, area):
    url = API + "/" + sid + "/values/" + quote("'" + tab + "'!" + area, safe="!")
    return response_json(session.get(url, timeout=30), "чтение таблицы").get("values", [])

def normalize(items):
    output = {}
    for row in items:
        article, price = row.get("article"), row.get("price")
        if not isinstance(article, str) or not SKU.fullmatch(article):
            raise ValueError("Неверный артикул.")
        if price is not None and (type(price) is not int or price < 0):
            raise ValueError("Некорректная цена товара " + article)
        output[article] = price
    if not output:
        raise ValueError("Нет товаров для выгрузки.")
    return output

def upload_catalog(connection, catalog, marketplace="OZON"):
    market = str(marketplace).upper()
    tab = TABS.get(market)
    if not tab:
        raise ValueError("Неизвестный маркетплейс.")
    items = [[int(sku), "Нет данных" if price is None else price]
             for sku, price in sorted(normalize(catalog.items).items(), key=lambda x: int(x[0]))]
    session = session_for(connection)
    try:
        sid = connection["sheet_id"]
        check_target(session, sid, tab)
        old = read_range(session, sid, tab, "A2:A")
        count = max(len(old), len(items))
        rows = [["Артикул товара", "Конечная цена"]] + items
        rows.extend([["", ""]] * (count - len(items)))
        url = API + "/" + sid + "/values:batchUpdate"
        response_json(session.post(url, timeout=60, json={
            "valueInputOption": "RAW",
            "data": [{"range": "'" + tab + f"'!A1:B{count+1}", "values": rows}],
        }), "запись цен")
        return {"checked": len(catalog.items), "rows": len(items), "sheet": tab}
    finally:
        session.close()
