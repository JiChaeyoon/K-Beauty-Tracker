# Import-Export-Tracker

## Google Trends

- The **Google Trends** and **Search vs exports** tabs read `data/trends.json`.
- `.github/workflows/trends.yml` runs `scripts/fetch_trends.py` every Monday 07:00 KST (or press *Run workflow* on the Actions tab) and commits the new data. Search terms and regions are at the top of the script.
- Google can refuse automated requests. A request that fails keeps the previous data. As a backup, **Upload CSV** on the Google Trends tab takes files downloaded from trends.google.com; they are kept in that browser only.
