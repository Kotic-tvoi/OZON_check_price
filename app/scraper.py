"""Read prices from one Ozon seller catalog; never visit individual product pages."""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from typing import Callable

from config import (DEFAULT_PVZ, DEFAULT_STORE, LOAD_TIMEOUT, IDLE_LIMIT,
                    MAX_SCROLLS, CAPTCHA_MAX_ATTEMPTS, SCROLL_POLL_INTERVAL,
                    PAGE_LOAD_TIMEOUT, PVZ_READY_TIMEOUT,
                    PVZ_POLL_INTERVAL, PVZ_CLICK_TIMEOUT, PVZ_RETRY_TIMEOUT,
                    STORE_READY_TIMEOUT, STORE_POLL_INTERVAL)
from core import pvz_url, store_url
from runtime_paths import user_data_dir

LOG = logging.getLogger('ozon.storefront')

# The container is Ozon's seller catalog, not its recommendation section.
EXTRACT = r"""
const root = document.querySelector('#contentScrollPaginator');
if (!root) return {ready:false,items:[],boundary:false,visible:0};
const items = [];
for (const tile of root.querySelectorAll('.tile-root')) {
  const a = tile.querySelector('a[href*="/product/"]');
  if (!a) continue;
  let path;
  try { path = new URL(a.href).pathname; } catch { continue; }
  const id = path.match(/(?:-|\/)(\d{7,12})\/?$/)?.[1];
  if (!id) continue;
  // Prefer the current displayed price, not the crossed-out old price.
  const priceNode = tile.querySelector('.c35_6_0-a0 span.c35_6_0-a1') ||
    [...tile.querySelectorAll('span')].find(s =>
      /^\s*[\d\s\u2009\u202f\u00a0]+\s*₽\s*$/.test(s.textContent||'') &&
      !s.closest('s,del,[style*="line-through"]'));
  const digits = (priceNode?.textContent||'').replace(/\D/g,'');
  items.push({article:id,price:digits?Number(digits):null});
}
const header = [...document.querySelectorAll('h1,h2,h3,span')]
  .find(el => el.textContent?.trim() === 'Возможно, вам понравится');
const boundary = !!header && header.getBoundingClientRect().top <= innerHeight;
const rootBottom = root.getBoundingClientRect().bottom;
return {ready:true,items,boundary,visible:root.querySelectorAll('.tile-root').length,
        end_visible:rootBottom <= innerHeight,scroll_y:scrollY};
"""

SCROLL = r"""
const root = document.querySelector('#contentScrollPaginator');
if (!root) return;
const cards = root.querySelectorAll('.tile-root');
(cards.length ? cards[cards.length-1] : root).scrollIntoView({block:'end',behavior:'instant'});
"""


class AccessError(RuntimeError):
    pass


class CatalogError(RuntimeError):
    pass


@dataclass
class Catalog:
    store_url: str
    pvz_url: str
    pvz_address: str
    items: list[dict]
    complete: bool
    elapsed_seconds: float

    def as_dict(self) -> dict:
        return {
            'store_url': self.store_url, 'pvz_url': self.pvz_url,
            'pvz_address': self.pvz_address, 'complete': self.complete,
            'summary': {'total': len(self.items),
                        'with_price': sum(x['price'] is not None for x in self.items)},
            'items': self.items,
        }


def compact_chrome_geometry() -> tuple[int, int, int, int]:
    """Position a modest-sized visible Chrome in the right-hand screen corner."""
    if os.name != "nt":
        return 1100, 760, 20, 20
    try:
        import ctypes

        class Rect(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        work = Rect()
        ok = ctypes.windll.user32.SystemParametersInfoW(
            0x0030, 0, ctypes.byref(work), 0
        )
        if not ok or work.right <= work.left or work.bottom <= work.top:
            raise OSError("Cannot read Windows work area")
        available_width = work.right - work.left
        available_height = work.bottom - work.top
        width = min(1100, max(600, available_width - 24))
        height = min(760, max(480, available_height - 24))
        x = max(work.left, work.right - width - 8)
        y = max(work.top, work.bottom - height - 8)
        return width, height, x, y
    except (OSError, AttributeError):
        return 1100, 760, 20, 20


def create_driver():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    data = user_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="ozon_chrome_", dir=str(data))
    try:
        options = Options()
        width, height, x, y = compact_chrome_geometry()
        options.add_argument(f'--window-size={width},{height}')
        options.add_argument(f'--window-position={x},{y}')
        options.add_argument(f'--user-data-dir={profile}')
        # Keep Chrome visible; headless mode caused access problems on the test machine.
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--no-proxy-server')
        options.add_argument('--disable-extensions')
        options.add_experimental_option('prefs', {
            'profile.managed_default_content_settings.images': 2,
        })
        options.page_load_strategy = 'eager'
        if os.getenv('OZON_CHROME_BINARY'):
            options.binary_location = os.environ['OZON_CHROME_BINARY']
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)
        driver._price_checker_profile_dir = profile
        return driver
    except Exception:
        shutil.rmtree(profile, ignore_errors=True)
        raise


def is_blocked(driver) -> bool:
    """Recognize Ozon anti-bot pages, including errors where JS is unavailable."""
    markers = ('captcha', 'antibot', 'похоже, нет соединения',
               'сопоставьте пазл', 'двигая ползунок',
               'подтвердите, что вы не робот', 'fab_chlg_')
    try:
        title = (driver.title or '').casefold()
        if any(marker in title for marker in markers):
            return True
        text = (driver.execute_script(
            "return (document.body?.innerText||'').slice(0,1500)") or '').casefold()
        return any(marker in text for marker in markers)
    except Exception:
        # Chrome's error pages may block execute_script. Preserve title detection.
        return any(marker in title for marker in markers) if 'title' in locals() else False


def _address(title: str) -> str | None:
    match = re.search(r'пункт\s+ozon\s*:\s*(.+?)(?:\s+-\s+|\s+—\s+|$)', title, re.I)
    return match.group(1).strip() if match else None


def _matches(address: str, header: str) -> bool:
    # Require identifiable street and house; city-only matches are unsafe.
    tokens = re.findall(r'[а-яёa-z0-9]+', address.casefold())
    words = [x for x in tokens if len(x) >= 5 and x not in
             {'россия','москва','петербург','санкт','улица','озон','ozon','область','пункт'}]
    numbers = re.findall(r'\b\d+[а-я]?\b', address.casefold())
    if not words or not numbers:
        return False
    normalized = ' '.join(re.findall(r'[а-яёa-z0-9]+', header.casefold()))
    return any(word in normalized and re.search(rf'\b{re.escape(numbers[-1])}\b', normalized)
               for word in words)


def _header_text(driver) -> str:
    return driver.execute_script("""
       return [...document.querySelectorAll('header,[data-widget*="Header"],'
         + '[data-widget*="Address"],[data-widget*="address"],'
         + '[data-widget*="Location"],[data-widget*="location"]')]
         .filter(e => e.getBoundingClientRect().width)
         .map(e => e.innerText).filter(Boolean).join(' | ').slice(0,12000);
    """) or ''


def set_pvz(driver, url: str) -> str:
    """Choose PVZ without opening tabs; storefront will verify actual selection."""
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.common.exceptions import TimeoutException, StaleElementReferenceException

    driver.get(url)
    xpath = ("//*[self::button or self::a or @role='button']"
             "[contains(normalize-space(.),'Сохранить адрес') and contains(normalize-space(.),'покупкам')]")

    def ready(d):
        address = _address(d.title or '')
        if not address:
            return False
        for element in d.find_elements(By.XPATH, xpath):
            try:
                if element.is_displayed() and element.is_enabled():
                    return address, element
            except StaleElementReferenceException:
                continue
        return False

    try:
        address, button = WebDriverWait(driver, PVZ_READY_TIMEOUT, poll_frequency=PVZ_POLL_INTERVAL).until(ready)
    except TimeoutException as exc:
        if is_blocked(driver):
            raise AccessError('OZON показывает страницу ограничения при выборе ПВЗ') from exc
        raise CatalogError('Не удалось найти адрес и кнопку выбора ПВЗ') from exc

    def applied(d):
        if '/geo/' not in d.current_url:
            return True
        for el in d.find_elements(By.XPATH, xpath):
            try:
                if el.is_displayed() and el.is_enabled():
                    return False
            except StaleElementReferenceException:
                return False
        return True

    for _ in range(2):
        try:
            button.click()
            WebDriverWait(driver, PVZ_CLICK_TIMEOUT, poll_frequency=PVZ_POLL_INTERVAL).until(applied)
            return address
        except (TimeoutException, StaleElementReferenceException):
            if is_blocked(driver):
                raise AccessError('OZON требует CAPTCHA при выборе ПВЗ')
            try:
                address, button = WebDriverWait(driver, PVZ_RETRY_TIMEOUT, poll_frequency=PVZ_POLL_INTERVAL).until(ready)
            except TimeoutException:
                if applied(driver):
                    return address
                break
    raise CatalogError('Не удалось подтвердить нажатие кнопки выбора ПВЗ')


def _wait_store(driver, address: str, timeout: float = STORE_READY_TIMEOUT):
    """Wait for the storefront header and target catalog to render."""
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.common.exceptions import TimeoutException

    def ready(d):
        if not _matches(address, _header_text(d)):
            return False
        return bool(d.execute_script("return document.querySelector('#contentScrollPaginator')"))

    try:
        WebDriverWait(driver, timeout, poll_frequency=STORE_POLL_INTERVAL).until(ready)
    except TimeoutException as exc:
        if is_blocked(driver):
            raise AccessError('OZON показывает страницу ограничения при открытии магазина') from exc
        raise CatalogError('Не подтверждён ПВЗ или отсутствует каталог магазина') from exc


def _snapshot(driver) -> dict:
    return driver.execute_script(EXTRACT)


def collect(store: str = DEFAULT_STORE, pvz: str = DEFAULT_PVZ, *,
            load_timeout: float = LOAD_TIMEOUT, idle_limit: int = IDLE_LIMIT,
            max_scrolls: int = MAX_SCROLLS, max_attempts: int = CAPTCHA_MAX_ATTEMPTS,
            progress: Callable[[str], None] | None = None) -> Catalog:
    """Read all visible/lazy-loaded catalog tiles in one Chrome, no database."""
    store, pvz = store_url(store), pvz_url(pvz)
    if load_timeout <= 0 or idle_limit < 1 or max_scrolls < 1 or max_attempts < 1:
        raise ValueError('Параметры ожидания, прокрутки и попыток должны быть положительными')
    start = time.monotonic()
    def notify(message: str):
        if progress is not None:
            progress(message)
        LOG.info(message)

    for attempt in range(max_attempts):
        driver = None
        try:
            notify("Запускаем Chrome...")
            driver = create_driver()
            notify("Выбираем ПВЗ...")
            address = set_pvz(driver, pvz)
            notify("Открываем каталог OZON...")
            driver.get(store)
            _wait_store(driver, address)
            notify("Собираем цены OZON...")
            collected: dict[str, dict] = {}
            idle = 0
            for step in range(max_scrolls):
                snap = _snapshot(driver)
                if not snap['ready']:
                    raise CatalogError('Контейнер каталога исчез')
                signature = tuple(row['article'] for row in snap['items'])
                before = len(collected)
                for row in snap['items']:
                    prev = collected.get(row['article'])
                    if prev is None or row['price'] is not None:
                        collected[row['article']] = row
                new = len(collected) - before
                idle = 0 if new else idle + 1
                LOG.info('Каталог %s: шаг %d, товаров %d (+%d), карточек %d',
                         store, step, len(collected), new, snap['visible'])
                if idle >= idle_limit:
                    break
                driver.execute_script(SCROLL)
                # Poll for a different window of cards, not a larger DOM tile count:
                # Ozon virtualizes the list and can keep only ~40 tiles in DOM.
                deadline = time.monotonic() + load_timeout
                while time.monotonic() < deadline:
                    time.sleep(SCROLL_POLL_INTERVAL)
                    fresh = _snapshot(driver)
                    if fresh['ready'] and tuple(x['article'] for x in fresh['items']) != signature:
                        break
            notify(f"Сбор каталога завершён: {len(collected)} товаров")
            if not collected:
                raise CatalogError('В каталоге не найдены товары с артикулами')
            return Catalog(store, pvz, address, sorted(collected.values(),key=lambda x:int(x['article'])),
                           True, round(time.monotonic()-start, 2))
        except AccessError:
            if attempt + 1 >= max_attempts:
                raise
            notify(f'OZON ограничил доступ. Повторная попытка {attempt+2}/{max_attempts}')
        finally:
            if driver is not None:
                profile = getattr(driver, "_price_checker_profile_dir", None)
                try:
                    driver.quit()
                finally:
                    if profile:
                        shutil.rmtree(profile, ignore_errors=True)
    raise CatalogError('Сбор не завершён')