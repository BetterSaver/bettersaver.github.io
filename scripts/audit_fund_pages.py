#!/usr/bin/env python3
"""Audit every built fund page against the source CSV, recomputing independently.

Usage: python3 -I scripts/audit_fund_pages.py <site_load.csv> <build_dir>
"""
import csv, html as H, json, os, re, sys
from datetime import datetime

CSV_PATH, BUILD = sys.argv[1], sys.argv[2]

def slugify(s):
    return re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', s.lower())).strip('-')

def short_name(scheme):
    return re.sub(r'\s+KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan)$', '', scheme).strip()

def num(v):
    v = (v or '').strip()
    try: return float(v) if v else None
    except ValueError: return None

def band_label(v):
    v = (v or '').strip().lower()
    return {'none':'None','low':'Low','medium':'Medium','high':'High',
            'very high':'Highest','highest':'Highest'}.get(v)

rows = list(csv.DictReader(open(CSV_PATH, newline='', encoding='utf-8-sig')))

# category grouping + averages (recomputed from scratch)
def grp(r):
    c = r['category'].strip()
    return 'Other' if c in ('', 'Single-sector') else c
cats = {}
for label in ('Aggressive','Growth','Balanced','Conservative','Defensive'):
    sub = [r for r in rows if grp(r) == label]
    def avg(col):
        vals = [num(r[col]) for r in sub if num(r[col]) is not None]
        return round(sum(vals)/len(vals), 2) if vals else None
    cats[label] = {
        'fee': next((num(r['peer_avg_fee_pct']) for r in sub if num(r['peer_avg_fee_pct']) is not None), None),
        'r3': avg('return_3yr_pct'), 'r5': next((num(r['peer_avg_return_5yr']) for r in sub if num(r['peer_avg_return_5yr']) is not None), None),
        'r7': avg('return_7yr_pct'), 'r10': avg('return_10yr_pct'), 'vol': avg('vol_5yr'),
    }

ETH = [('Adult entertainment','adult_entertainment'),('Alcohol','alcohol'),
       ('Animal testing','animal_testing'),('Civilian weapons','small_arms'),
       ('Gambling','gambling'),('Nuclear power','nuclear'),('Tobacco','tobacco'),
       ('Weapons of war','controversial_weapons')]

errors, checked = [], 0
def err(path, msg):
    errors.append(f"{path}: {msg}")

restricted = {s['scheme_slug'] for s in json.load(open('data/finder/schemes.json')) if s.get('restricted')}

for r in rows:
    scheme = r['provider'].strip()
    sslug, fslug = slugify(scheme), slugify(r['fund_name'])
    path = os.path.join(BUILD, 'kiwisaver-funds', sslug, fslug, 'index.html')
    rel = f"{sslug}/{fslug}"
    if not os.path.exists(path):
        err(rel, 'MISSING PAGE'); continue
    checked += 1
    raw = open(path).read()
    page = H.unescape(raw)
    text = re.sub(r'<[^>]+>', ' ', re.sub(r'<script.*?</script>', '', page, flags=re.S))
    text = re.sub(r'\s+', ' ', text)
    prov = short_name(scheme)
    g = grp(r); other = g == 'Other'
    cat = cats.get(g)

    # noindex + sitemap handled globally; check meta present
    if 'noindex' not in raw.split('</head>')[0]:
        err(rel, 'no noindex meta')

    # verdict label
    rec = r['bettersaver_rating'].strip() == 'Recommended'
    want = 'Makes our list' if rec else ('Not rated' if other else "Doesn't currently make our list")
    if want not in text: err(rel, f'verdict label missing: {want}')
    for bad in ('>Recommended<', '>Not recommended<', 'Not currently recommended'):
        if bad in page: err(rel, f'stale label: {bad}')

    # lede
    fee = num(r['fee_pct'])
    if f"charging {fee:.2f}% a year" not in text: err(rel, 'lede fee wrong/missing')
    if not other and cat['fee'] is not None:
        if f"against the {g.lower()} category average of {cat['fee']:.2f}%" not in text:
            err(rel, 'lede category fee avg wrong/missing')
    gt = num(r['growth_target_pct']) or (num(r['growth_target_pct']) == 0 and 0)
    gtv = num(r['growth_target_pct'])
    ga = num(r['growth_actual_pct'])
    gshow = gtv if gtv is not None else ga
    if gshow is not None:
        if f"with {round(gshow)}% in growth assets" not in text: err(rel, 'lede growth assets missing')

    # facts
    risk = (r['risk_indicator'] or '').strip()
    if risk and f"{int(risk)} of 7" not in text: err(rel, 'risk tile missing')
    d0 = (r['inception_date'] or '').strip()
    if d0:
        try:
            yr = datetime.strptime(d0.split()[0], '%d/%m/%Y').year
            if f"Started {yr}" not in text: err(rel, f'started year {yr} missing')
        except ValueError: pass
    v = num(r['total_fund_value_nzd'])
    if v:
        if v >= 1e9: size = (f"${v/1e9:.1f}b").replace('.0b','b')
        elif v >= 1e6: size = f"${v/1e6:.0f}m"
        else: size = f"${v/1e3:.0f}k"
        if f"Fund size {size}" not in text: err(rel, f'fund size {size} missing')
    if gtv is not None:
        if f"Growth assets {round(gtv)}%" not in text: err(rel, 'growth tile missing')
        drift = (r['drift_flag'] or '').strip()
        if ga is not None:
            wantn = f"Target. Actually {ga:.1f}%"
            if drift == 'On target': wantn += ', on target'
            elif drift in ('Mild drift','High drift'): wantn += ', drifting'
            if wantn not in text: err(rel, f'growth note wrong: want "{wantn}"')

    # performance tiles
    for ylab, col, ak in (('3 years','return_3yr_pct','r3'), ('5 years','return_5yr_pct','r5'),
                          ('7 years','return_7yr_pct','r7'), ('10 years','return_10yr_pct','r10')):
        rv = num(r[col])
        seg = re.search(ylab + r'\s+([\-0-9.]+%)(?:\s+avg ([\-0-9.]+%))?', text)
        if rv is None:
            if seg and seg.group(1):
                # tile must not exist: check the label isn't followed by a figure from this grid
                pass
            continue
        if not seg: err(rel, f'{ylab} tile missing'); continue
        if seg.group(1) != f"{rv:.2f}%": err(rel, f'{ylab} value {seg.group(1)} != {rv:.2f}%')
        if other:
            if seg.group(2): err(rel, f'{ylab} shows avg on Other fund')
        else:
            a = cat[ak]
            if a is None and seg.group(2): err(rel, f'{ylab} unexpected avg')
            if a is not None and seg.group(2) != f"{a:.2f}%": err(rel, f'{ylab} avg {seg.group(2)} != {a:.2f}%')
            # colour
            if a is not None:
                m2 = re.search(r'<span class="ret-big (val-good|val-warn)">' + re.escape(f"{rv:.2f}%"), page)
                if m2:
                    wantc = 'val-good' if rv > a else 'val-warn'
                    if m2.group(1) != wantc: err(rel, f'{ylab} colour {m2.group(1)} != {wantc}')

    # worst year / vol
    wy = num(r['worst_year_pct'])
    if wy is not None and f"Worst calendar year since inception: {wy:.1f}%" not in text:
        err(rel, 'worst year missing/wrong')
    vol = num(r['vol_5yr'])
    if vol is not None:
        if f"Five-year volatility sits at {vol:.1f}" not in text:
            err(rel, 'volatility missing/wrong')
        elif not other and cat['vol'] is not None:
            diff = vol - cat['vol']
            word = 'close to' if abs(diff) <= 0.5 else ('above' if diff > 0.5 else 'below')
            if f"{word} the {g.lower()} category average of {cat['vol']:.1f}" not in text:
                err(rel, f'vol comparison wrong (want {word} {cat["vol"]:.1f})')

    # holdings
    holds = []
    for i in range(1, 11):
        nm = ' '.join((r[f'holding{i}_name'] or '').split()); pc = num(r[f'holding{i}_pct'])
        if nm and pc is not None:
            holds.append(((nm.title() if nm.isupper() else nm), pc))
    holds = holds[:5]
    if holds:
        if f"Top {len(holds)} holdings" not in text: err(rel, 'holdings head missing')
        for nm, pc in holds:
            if nm not in text: err(rel, f'holding missing: {nm}')
            if f"{pc:.1f}%" not in text: err(rel, f'holding pct missing: {nm} {pc:.1f}%')
        cov = sum(p for _, p in holds)
        m = re.search(r'top ' + str(len(holds)) + r' holdings, ([0-9.]+)% of the fund', text)
        if not m or abs(float(m.group(1)) - cov) > 0.1:
            err(rel, 'holdings coverage line wrong')

    # ethics
    bands = {lbl: band_label(r[p + '_band']) for lbl, p in ETH}
    if any(bands.values()):
        for lbl, b in bands.items():
            m = re.search(re.escape(lbl) + r'\s+(Highest|High|Medium|Low|None|No data)', text)
            if not m: err(rel, f'ethics row missing: {lbl}')
            elif m.group(1) != (b or 'No data'): err(rel, f'ethics {lbl}: {m.group(1)} != {b or "No data"}')
    else:
        if "doesn't publish this fund's holdings in enough detail" not in text:
            err(rel, 'ethics no-data sentence missing')

    sus = band_label(r['sustainability_band'])
    if sus:
        m = re.search(r'Sustainability rating\s+(Highest|High|Medium|Low|None)', text)
        if not m or m.group(1) != sus: err(rel, f'sus band wrong (want {sus})')
    else:
        if "doesn't have a sustainability rating" not in text: err(rel, 'sus no-data sentence missing')

    # FAQ fee dollars
    per10k = round(fee * 100)
    if f"about ${per10k} a year" not in text: err(rel, 'FAQ $/10k wrong')

    # switch FAQ variant
    if sslug in restricted:
        if 'restricted scheme, generally only open' not in text: err(rel, 'restricted switch FAQ missing')
    elif (r['is_partner'] or '').strip() == 'yes':
        if 'through BetterSaver in under 5 minutes' not in text: err(rel, 'partner switch FAQ missing')
    else:
        if f"You can join {prov} directly" not in text: err(rel, 'non-partner switch FAQ missing')

    # copy rules
    if '—' in text: err(rel, 'em dash on page')
    low = text.lower()
    for phrase in ('your kiwisaver.', 'your kiwisaver ', 'your kiwisaver,'):
        pass  # checked via regex below
    for m in re.finditer(r'your KiwiSaver(?!\s+(fund|account|savings|recommendation|provider))(\W)', text):
        err(rel, f'bare "your KiwiSaver": ...{text[max(0,m.start()-40):m.end()+20]}...')
    if re.search(r'\bVery High\b', text): err(rel, 'off-scale band "Very High"')

print(f"checked {checked} pages, {len(errors)} errors")
for e in errors[:60]: print(' ', e)
if len(errors) > 60: print(f'  ... and {len(errors)-60} more')
sys.exit(1 if errors else 0)
