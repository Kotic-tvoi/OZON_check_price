# Local Price Checker — Ozon + Wildberries

Windows desktop app for collecting storefront prices from OZON and WB.

## Current prototype

- Select OZON or WB in the app.
- Enter a seller page and a delivery location. The Excel store label is generated automatically from the seller URL; there is no manual name field.
- Save results as `OZON_JKeratin_DD-MM-YYYY_HH-MM.xlsx` or `WB_JKeratin_DD-MM-YYYY_HH-MM.xlsx` in `exports`. Repeated exports in the same minute receive `_2`, `_3`, etc.
- Google Sheets upload is optional and disabled by default so the first checks run locally.
- WB (experimental): the existing seller-catalog HTTP parser is retained. It first loads a per-Windows-user encrypted cookie cache and requests the catalog as before. If there is no cache or the first request returns HTTP 401/403, it opens a dedicated persistent Chrome profile through the Chrome DevTools Protocol (CDP), refreshes WB cookies, stores them encrypted with Windows DPAPI under `%LOCALAPPDATA%`, and retries the same catalog request once. HTTP 429 is treated as rate limiting and does not trigger a browser refresh. When the app needs to refresh the session, the user signs in or completes the site's normal sign-in/check flow in that dedicated browser and then presses **Готово — продолжить**. The profile is persistent, so the sign-in is normally retained between runs. The app does not read the user's everyday Chrome profile, collect passwords or SMS codes, or automate CAPTCHA. If WB continues to show a challenge or the retried request is denied, collection stops.

For WB, select a saved city from the dropdown. Use **Настроить города WB** to add or remove custom cities and their numeric `dest` values. The list is stored in `%LOCALAPPDATA%\\JKeratinPriceParser-Test\\wb_destinations.json`, so it persists between app updates. Standard cities are Moscow, Saint Petersburg, Kazan and Syktyvkar; default is Moscow (`-1257786`). This selects a region, not a specific pickup point. A true PVZ-level selection needs a separate validation against WB's location flow and should not be inferred from the `dest` code.

## Run on Windows

1. Copy or unpack the project to a stable folder. A local folder is recommended; a network drive can hold the project files if each Windows user has write access.
2. Double-click `ЗАПУСК.bat`. Python and Chrome need to be installed. The first run can download Python packages and Selenium Manager may download ChromeDriver.
3. Choose a marketplace, confirm the store link and location, and click **Проверить цены**.
4. Excel files are saved under `exports` next to the project.

This test branch creates a **separate test virtual environment** at `%LOCALAPPDATA%\JKeratinPriceParser-Test\.venv` for the current Windows user and installs dependencies only there. It does not install packages globally or keep a shared environment on a network drive. The first launch needs internet access to create the environment and download packages.

Each colleague needs their own Windows account/profile and local virtual environment. Do not run two copies of setup that share the same environment. On a network drive, use a folder with stable availability and individual write permissions; simultaneous runs are supported by separate environments, but files should not be edited or replaced while another user is running the app.

## OZON browser

The OZON parser always opens a smaller visible Chrome window positioned on the right-hand side of the desktop. There is no compact-mode checkbox or command-line flag. The GUI shows brief progress statuses without per-stage timings. If OZON displays an access restriction at PVZ selection, the parser stops rather than pretending that prices have been collected.

## WB browser and cookie lifecycle

- The local WB request is aligned with the proven Django `ParseWB` implementation: same `/v4/catalog` endpoint, request parameters (`fbrand=279103`, `mdg=107`, etc.), request headers, and ruble conversion from kopecks.
- The parser first uses the encrypted cookie cache at `%LOCALAPPDATA%\\JKeratinPriceParser-Test\\wb_cookies.dpapi`. Windows DPAPI protects cookie values for the current Windows user; cookies are not written to the project folder or logs.
- If there is no cache, or the first catalog request returns HTTP 401/403, the app launches a dedicated persistent Chrome profile at `%LOCALAPPDATA%\\JKeratinPriceParser-Test\\WB-Chrome-Profile` and attaches over CDP. It reads WB cookies from that profile and refreshes the encrypted cache. The `wbid-sdk-access-token` cookie is also used as the `Authorization: Bearer` header, matching the legacy Django parser. The request is retried once.
- The cache is accepted only when both `x_wbaas_token` and `wbid-sdk-access-token` are present. Cookie values are not written to logs. HTTP 429 does not trigger a refresh. A detected WB protection/challenge page stops the process. If WB asks for SMS verification, the user completes it manually in the dedicated browser; passwords and SMS codes are not captured.
- The dedicated browser profile persists between runs to retain the user's WB session. It is separate from the user's everyday Chrome profile. To reset the test session, close the app and remove the dedicated WB profile and encrypted cache under the current Windows user's LocalAppData.
- A valid-looking cookie cache does not guarantee that WB will accept the request. If the single retry is still denied, the app stops with an explicit error. The normal-user test on Windows is still required; this change has not been validated against a live WB session in this environment.


## Google Sheets

Google upload is currently kept for OZON and remains opt-in. It requires administrator-provided `service-account.json` and `config.local.json` alongside the launcher. These files are ignored by Git. Do not commit, email, or put these credentials in a shared folder unless every person with access is authorized to use the spreadsheet.

WB Google Sheets upload is not implemented in this prototype; first validate WB collection and Excel output locally.

## Pre-release

See [PRE_RELEASE_CHECKLIST.md](PRE_RELEASE_CHECKLIST.md) for the test matrix and security findings.
