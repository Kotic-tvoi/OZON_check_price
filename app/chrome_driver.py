"""Find Chrome and download a matching ChromeDriver into project-local user data."""
from __future__ import annotations

import ctypes
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from runtime_paths import user_data_dir

VERSION_RE = re.compile(r"(\d+\.\d+\.\d+\.\d+)")
BUILD_API = "https://googlechromelabs.github.io/chrome-for-testing/latest-patch-versions-per-build-with-downloads.json"
MILESTONE_API = "https://googlechromelabs.github.io/chrome-for-testing/latest-versions-per-milestone-with-downloads.json"


class ChromeDriverError(RuntimeError):
    pass


def find_chrome() -> str:
    candidates = [
        os.environ.get("PRICE_CHECKER_CHROME"),
        os.environ.get("OZON_CHROME_BINARY"),
        shutil.which("chrome"),
    ]
    if os.name == "nt":
        import winreg
        key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view) as key:
                        value, _ = winreg.QueryValueEx(key, None)
                        candidates.append(str(value).strip('"'))
                except OSError:
                    pass
    candidates.extend([
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ])
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise ChromeDriverError(
        "Google Chrome не найден. Установите Chrome или задайте "
        "PRICE_CHECKER_CHROME с полным путём к chrome.exe."
    )


def chrome_version(chrome: str) -> str:
    if os.name == "nt":
        from ctypes import wintypes

        class FixedInfo(ctypes.Structure):
            _fields_ = [
                ("signature", wintypes.DWORD), ("structure_version", wintypes.DWORD),
                ("file_ms", wintypes.DWORD), ("file_ls", wintypes.DWORD),
                ("product_ms", wintypes.DWORD), ("product_ls", wintypes.DWORD),
                ("flags_mask", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("os", wintypes.DWORD), ("type", wintypes.DWORD),
                ("subtype", wintypes.DWORD), ("date_ms", wintypes.DWORD),
                ("date_ls", wintypes.DWORD),
            ]

        dll = ctypes.WinDLL("version", use_last_error=True)
        size_fn = dll.GetFileVersionInfoSizeW
        size_fn.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        size_fn.restype = wintypes.DWORD
        dummy = wintypes.DWORD()
        size = size_fn(chrome, ctypes.byref(dummy))
        if not size:
            raise ChromeDriverError("Не удалось определить версию chrome.exe.")
        buffer = ctypes.create_string_buffer(size)
        info_fn = dll.GetFileVersionInfoW
        info_fn.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        info_fn.restype = wintypes.BOOL
        if not info_fn(chrome, 0, size, ctypes.cast(buffer, ctypes.c_void_p)):
            raise ChromeDriverError("Не удалось прочитать версию chrome.exe.")
        query_fn = dll.VerQueryValueW
        query_fn.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                             ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
        query_fn.restype = wintypes.BOOL
        pointer, length = ctypes.c_void_p(), wintypes.UINT()
        if not query_fn(ctypes.cast(buffer, ctypes.c_void_p), "\\",
                        ctypes.byref(pointer), ctypes.byref(length)):
            raise ChromeDriverError("В chrome.exe нет информации о версии.")
        value = ctypes.cast(pointer, ctypes.POINTER(FixedInfo)).contents
        return ".".join(map(str, (
            value.file_ms >> 16, value.file_ms & 0xFFFF,
            value.file_ls >> 16, value.file_ls & 0xFFFF,
        )))
    result = subprocess.run([chrome, "--version"], capture_output=True,
                            text=True, timeout=8, check=False)
    match = VERSION_RE.search((result.stdout or "") + " " + (result.stderr or ""))
    if not match:
        raise ChromeDriverError("Не удалось определить версию Chrome.")
    return match.group(1)


def _json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "JKeratin-PriceChecker"})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ChromeDriverError("Сервис Chrome for Testing вернул неверные данные.")
    return payload


def _select(metadata: dict, version: str) -> str | None:
    build = ".".join(version.split(".")[:3])
    record = (metadata.get("builds") or {}).get(build)
    if record is None:
        record = (metadata.get("milestones") or {}).get(version.split(".")[0])
    if not isinstance(record, dict):
        return None
    for item in (record.get("downloads") or {}).get("chromedriver", []):
        if item.get("platform") == "win64":
            return item.get("url")
    return None


def _compatible(executable: Path, chrome: str) -> bool:
    try:
        result = subprocess.run([str(executable), "--version"], capture_output=True,
                                text=True, timeout=8, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        match = VERSION_RE.search((result.stdout or "") + " " + (result.stderr or ""))
        return bool(match and match.group(1).split(".")[0] == chrome.split(".")[0])
    except (OSError, subprocess.SubprocessError):
        return False


def resolve_chromedriver(chrome_path: str | None = None, progress=None) -> tuple[str, str]:
    chrome = chrome_path or find_chrome()
    version = chrome_version(chrome)
    driver = user_data_dir() / "drivers" / version / "chromedriver.exe"
    if driver.is_file() and _compatible(driver, version):
        return chrome, str(driver)
    driver.unlink(missing_ok=True)
    if progress:
        progress(f"Подбираем ChromeDriver для Chrome {version}...")
    try:
        url = _select(_json(BUILD_API), version)
        if not url:
            url = _select(_json(MILESTONE_API), version)
        if not url:
            raise ChromeDriverError(f"Для Chrome {version} не найден подходящий ChromeDriver.")
        request = urllib.request.Request(url, headers={"User-Agent": "JKeratin-PriceChecker"})
        with urllib.request.urlopen(request, timeout=60) as response:
            archive_bytes = response.read()
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            member = next((name for name in archive.namelist()
                           if name.casefold().endswith("chromedriver.exe")), None)
            if not member:
                raise ChromeDriverError("В архиве Google нет chromedriver.exe.")
            binary = archive.read(member)
        driver.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="driver_", suffix=".tmp", dir=str(driver.parent))
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(binary)
            os.replace(temporary, driver)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        if not _compatible(driver, version):
            driver.unlink(missing_ok=True)
            raise ChromeDriverError("Загруженный ChromeDriver не подходит к установленному Chrome.")
    except ChromeDriverError:
        raise
    except Exception as exc:
        raise ChromeDriverError(
            "Не удалось загрузить совместимый ChromeDriver. Проверьте доступ к интернету "
            "и сайтам Google Chrome for Testing. Подробности: " + str(exc)
        ) from exc
    if progress:
        progress(f"ChromeDriver для Chrome {version} загружен и сохранён в папке проекта.")
    return chrome, str(driver)
