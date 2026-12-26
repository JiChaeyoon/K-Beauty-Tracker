"""Bonus share issues (무상증자) of the tracked companies, from their DART filings, saved in data/bonus.json as
{stock code: [[record date YYYYMMDD, new shares per share held, DART receipt number], ...]}.

On the ex-rights day the share price falls by itself (one new share per share = half the price) while the new shares are listed
weeks later, so the price file alone cannot tell it from a real fall. The Stocks pages adjust the earlier prices with this file.
Runs after fetch_krx.py every day. A problem here never fails the run: the saved file simply stays as it is.
"""
import glob
import io
import json
import os
import re
import signal
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from fetch_krx import INDUSTRIES, ROOT

KEY = os.environ.get('DART_API_KEY', '').strip()
API = 'https://opendart.fss.or.kr/api/'
OUT = os.path.join(ROOT, 'data', 'bonus.json')
KINDS = {'fricDecsn': '', 'pifricDecsn': 'fric_'}  # bonus issue; rights offering and bonus issue decided together


def get(ep, **p):
    err = None
    for k in range(4):
        try:
            return urllib.request.urlopen(API + ep + '?' + urllib.parse.urlencode({**p, 'crtfc_key': KEY}), timeout=60).read()
        except Exception as e:
            err = type(e).__name__  # not the message: it can hold the address with the key
            time.sleep(3 * (k + 1))
    raise RuntimeError(f'{ep}: {err}')


def main():
    old = {}
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as f:
            old = json.load(f)
    codes, corp = [c for _, codes in INDUSTRIES.values() for c in codes], {}
    for f in glob.glob(os.path.join(ROOT, 'data', '**', 'dart.json'), recursive=True):  # the DART codes are saved with the earnings data
        with open(f, encoding='utf-8') as h:
            corp.update({c['stock_code']: c['corp_code'] for c in json.load(h)['companies']})
    if any(c not in corp for c in codes):  # DART's own company list is a large, sometimes very slow download: only for a new company
        z = zipfile.ZipFile(io.BytesIO(get('corpCode.xml')))
        corp = {(c.findtext('stock_code') or '').strip(): c.findtext('corp_code') for c in ET.fromstring(z.read(z.namelist()[0])).iter('list')}
    out = dict(old)
    for code in codes:
        try:
            got = {}
            for ep, pre in KINDS.items():
                d = json.loads(get(ep + '.json', corp_code=corp[code], bgn_de='20190901', end_de=time.strftime('%Y%m%d')))
                if d.get('status') not in ('000', '013'):  # 013 = no such filing
                    raise RuntimeError(f"{ep}: {d.get('status')}")
                for x in d.get('list', []):
                    day = re.findall(r'\d+', x.get(pre + 'nstk_asstd') or '')
                    try:
                        ratio = float((x.get(pre + 'nstk_ascnt_ps_ostk') or '').replace(',', ''))
                    except ValueError:
                        continue
                    if len(day) == 3 and ratio > 0:
                        got['%s%02d%02d' % (day[0], int(day[1]), int(day[2]))] = [ratio, x['rcept_no']]
            out.pop(code, None)
            if got:
                out[code] = [[k, *got[k]] for k in sorted(got)]
        except Exception as e:
            print(f'{code} FAILED {e}', flush=True)
    print('bonus issues:', out)
    if out != old:
        with open(OUT, 'w', encoding='utf-8') as f:
            json.dump(out, f, separators=(',', ':'))


def too_slow(*_):
    print('bonus issues not checked: DART is too slow today', flush=True)
    os._exit(0)


if __name__ == '__main__':
    signal.signal(signal.SIGALRM, too_slow)
    signal.alarm(300)  # the share prices wait for this step to be saved
    try:
        main() if KEY else print('no DART key: bonus issues not checked')
    except Exception as e:
        print('bonus issues not checked:', type(e).__name__, str(e)[:100])
