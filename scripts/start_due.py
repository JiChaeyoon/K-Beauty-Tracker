"""Start the daily updates that are due and have not run yet.

Called by steam-hourly.yml, which an outside alarm (and GitHub's own schedule as a backup) starts every half hour or so.
GitHub's schedule alone starts runs hours late or not at all, so the other workflows have no schedule of their own:
this script starts them at their set times. A slot that was missed is caught up by the next call, and a slot is never
started twice, because the list of runs on GitHub is the record of what has been started.
Never fails the run: a problem is printed as a warning.
"""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

REPO, TOKEN, REF = os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], os.environ.get('GITHUB_REF_NAME', 'main')
API = f'https://api.github.com/repos/{REPO}/actions/workflows'
# workflow file, input name, input value, set times (UTC, minutes of the day), hours a missed slot is still caught up
SLOTS = [
    ('trends.yml', 'industry', 'beauty', [21 * 60], 20),        # Google Search: every half hour from 06:00 to 08:30 in Korea,
    ('trends.yml', 'industry', 'kpop', [21 * 60 + 30], 20),     # one at a time (Google refuses many requests in a row)
    ('trends.yml', 'industry', 'kgame', [22 * 60], 20),
    ('trends.yml', 'industry', 'kmed', [22 * 60 + 30], 20),
    ('trends.yml', 'industry', 'telco', [23 * 60], 20),
    ('trends.yml', 'industry', 'net', [23 * 60 + 30], 20),
    ('krx.yml', None, 'all', [5 * 60 + 40], 20),                # stock prices: 14:40 in Korea
    ('games.yml', 'source', 'all', [h * 60 + 17 for h in (0, 6, 12, 18)], 5),   # App Store ranks, Steam reviews: 4 times a day
]


def call(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method='POST' if body is not None else 'GET',
                                 headers={'Authorization': f'Bearer {TOKEN}', 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
    with urllib.request.urlopen(req, timeout=30) as r:
        t = r.read()
    return json.loads(t) if t else {}


def automatic(run):   # started by this script or by GitHub's schedule, not by the Update button
    who = (run.get('triggering_actor') or run.get('actor') or {}).get('login', '')
    return run.get('event') == 'schedule' or who.endswith('[bot]')


def main():
    now, runs, trends_started = datetime.now(timezone.utc), {}, False
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for wf, key, val, times, keep in SLOTS:
        slot = max(t for k in (-1, 0) for m in times for t in [day + timedelta(days=k, minutes=m)] if t <= now)
        if now - slot > timedelta(hours=keep):
            continue
        if wf not in runs:
            runs[wf] = call(f'{API}/{wf}/runs?per_page=60').get('workflow_runs', [])
        mine = [r for r in runs[wf] if (r.get('display_title') or '').rstrip().endswith(f'({val})')]
        if any(automatic(r) and r['created_at'] >= slot.strftime('%Y-%m-%dT%H:%M:%SZ') for r in mine):
            continue   # this slot has been started
        if wf == 'trends.yml' and (trends_started or any(r.get('status') != 'completed' for r in runs[wf])):
            print(f'{wf} {val}: due, waiting for the Google Search run before it')   # one at a time; the next call starts it
            continue
        call(f'{API}/{wf}/dispatches', {'ref': REF, 'inputs': {key: val} if key else {}})
        trends_started = trends_started or wf == 'trends.yml'
        print(f'Started {wf} {val} (due {slot:%Y-%m-%d %H:%M} UTC)')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print(f'::warning::Could not start the updates that are due: {e}')
