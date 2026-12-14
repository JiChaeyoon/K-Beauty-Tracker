# Korea Trade Tracker

A single-page site that pulls Korea Customs Service (관세청) export/import data by HS code × country from the data.go.kr Open API and shows it as charts and tables that copy straight into Excel.

- Live: https://jichaeyoon.github.io/Import-Export-Tracker/ (GitHub Pages, `main` branch, root). The path is case-sensitive.
- Everything is in `index.html` (HTML + CSS + JS, no build step, no external libraries). Keep it that way: the page is used on a locked-down work PC where CDNs may be blocked.
- Pushing to `main` deploys in 1–2 minutes; tell the user to hard-refresh (Ctrl+F5).

## How the user works with it

- Opened in a browser on an office PC that has internet but no Python. Results are moved to another PC as pasted text or an .xlsx file, so **Copy table** and **Download Excel** must keep working.
- UI language is English. Dark theme by default, with a Light/Dark toggle.
- Excel style: Roboto 10pt, no gridlines, number formats (`#,##0.0`), header row bold, last row `Source: Korea Customs Service` (source only, no other footnotes).
- The user prefers simple, uncluttered layouts. Show changes as a preview before replacing the live site when the change is large.

## Data source (data.go.kr)

One service key (the "Decoding" key from data.go.kr My Page) works for both APIs, but each API needs its own 활용신청 (approval):

| Use | Endpoint | Params |
|---|---|---|
| By country | `https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList` (관세청_품목별 국가별 수출입실적(GW)) | `serviceKey`, `strtYymm`, `endYymm` (YYYYMM, max 12 months per call), `hsSgn`, `cntyCd` (required, ISO-2) |
| World total | `https://apis.data.go.kr/1220000/Itemtrade/getItemtradeList` (관세청_품목별 수출입실적(GW)) | same, no `cntyCd` |

- Response is XML. Rows are `<item>` with `year` = `YYYY.MM`, `expDlr`, `impDlr` (US$), `expWgt`, `impWgt`, `statKor` (product name), `hsCd`. A `총계` (total) row is included and must be skipped.
- A request can return several rows per month (sub-codes); the app sums them per month.
- Key/approval errors come back as **HTTP 403 with XML** (`returnAuthMsg` such as `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`); the app turns these into a short message naming which API needs approval. `LIMITED_NUMBER…` means the daily limit (10,000 calls on a development key).
- Browser calls to data.go.kr work directly (no CORS proxy needed) from the office PC.
- Months not yet published come back empty; the app trims trailing all-zero months.

## App structure (index.html)

- **Query row**: Products (chips + grouped suggestion list, custom 4–10 digit codes allowed), Countries (chips + list ranked by 2025 Korean cosmetics exports, then A–Z; `ALL` = World), Period (two `<input type=month>`), API key (saved/change), Load.
- **Load** fetches only product×country pairs not already cached for the same period; period change or "Reload all" refetches everything. Calls run 4 at a time, 12-month chunks. On a failed refresh, previously cached data for that pair is kept.
- **Tabs**: Trend (one series: bars + YoY line, table with YoY/MoM), Compare (stacked by country incl. "Rest of world" = World − selected countries, or by sub-codes of a selected parent HS code; Value/Share %), Table (pivot: products or countries as columns).
- Values are stored in US$ thousand; display unit US$ k / US$ mn.
- Charts are hand-drawn SVG with a ResizeObserver; the .xlsx writer is a small built-in zip/OOXML generator at the bottom of the script.

### localStorage keys

`ch_key` (API key), `ch_theme`, `ch2_sel` (selected products/countries), `ch2_custom` (custom codes), `ch2_period`, `ch2_view` (tab and toggles), `ch2_cache` (loaded data). Never put the key in code or in the repo — this repo is public.

## Lists to keep in sync

- `HS_CAT`: suggested products. Currently cosmetics (3304 and sub-codes, 330300), personal care (3305, 3306, 3307, 3401, 9616), food (190230).
- `CN_TOP`: 2025 Korean cosmetics export ranking (MFDS figures via press): 1 US, 2 China, 3 Japan, 4 Hong Kong, 5 Vietnam, 6 Russia, 7 Taiwan, 8 UAE, 9 Poland, 11 UK, 12 Canada, 18 France. Ranks 10 and 13–17 were not published, so those countries sit in `CN_OTHER` (A–Z). Update when the user provides a full ranking.

## Testing

There is no test suite. Before pushing, run the page in headless Chromium (Playwright is available in Claude's cloud sessions) with `page.route('https://apis.data.go.kr/**', ...)` returning fake XML, and check: load, incremental load after adding a country, 403 key error message, Excel download (open with openpyxl), no horizontal scroll at 400px, no page errors.

## Open items

- Confirm on the real API that the World endpoint's fields match the country endpoint (it was built from the same field names without a live sample).
- Optional: let the user reorder or rename products and countries; full 2025 country ranking.
