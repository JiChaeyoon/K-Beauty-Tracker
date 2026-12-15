# K-Beauty Tracker

## Google Trends

- The **Google Search** section reads `data/trends.json`.
- `.github/workflows/trends.yml` runs `scripts/fetch_trends.py` when started (Update button on the site, or *Run workflow* on the Actions tab) and commits the new data. It takes about 10 minutes. Search terms, regions and topic ids are at the top of the script; terms are fetched as Google topics where one matches.
- Google can refuse automated requests. A request that fails keeps the previous data.
