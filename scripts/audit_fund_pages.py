#!/usr/bin/env python3
"""Audit every built fund page against the source CSV, recomputing independently.

Usage: python3 -I scripts/audit_fund_pages.py <site_load.csv> <build_dir> [page_data_funds.csv]

With the page-data CSV it also checks the fields that come from it (worst
calendar year, holdings count, coverage). Partners come from
data/finder/partners.json, mix copy from data/finder/mix_means.json.
"""
import csv, html as H, json, os, re, sys
from datetime import datetime

CSV_PATH, BUILD = sys.argv[1], sys.argv[2]
PD_PATH = sys.argv[3] if len(sys.argv) > 3 else None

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

pd = {}
if PD_PATH:
    pd = {r['fund_id'].strip(): r for r in csv.DictReader(open(PD_PATH, newline='', encoding='utf-8-sig'))}
_pc = json.load(open('data/finder/partners.json'))
paying = {x.strip() for x in _pc['schemes']}
not_paying = {x.strip().lower() for x in _pc.get('funds_that_do_not_pay', [])}
mix = json.load(open('data/finder/mix_means.json'))

def band_of(a):
    if a is None: return None
    if a <= 0: return 'None'
    if a <= 25: return 'Low'
    if a <= 50: return 'Medium'
    if a <= 75: return 'High'
    return 'Highest'
def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None
cat_eth, cat_sus = {}, {}
for label in cats:
    sub = [r for r in rows if grp(r) == label]
    cat_eth[label] = {lbl: band_of(mean([num(r[p + '_score_normalised']) for r in sub])) for lbl, p in ETH}
    sm = mean([num(r['sustainability_score']) for r in sub])
    cat_sus[label] = None if sm is None else ['None','Low','Medium','High','Highest'][int(round(sm / 25))]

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

    # information only (9 Dec): no verdict, list, rating or review wording
    for bad in ('our list', 'Makes our list', 'make our list', 'Not rated', 'Recommended<', 'recommended list',
                'reviewed by', 'Reviewed ', 'How we rate', 'How we review', 'rated on', 'our criteria',
                'Last reviewed', 'Next review', 'fund review'):
        if bad.lower() in text.lower(): err(rel, f'verdict wording on page: {bad}')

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
    if risk and f"{int(risk)} of 7" not in text: err(rel, 'risk indicator missing')
    d0 = (r['inception_date'] or '').strip()
    if d0:
        try:
            yr = datetime.strptime(d0.split()[0], '%d/%m/%Y').year
            # Started tile dropped from the facts strip (Joe, 10 Dec); if shown, it must be right
            m = re.search(r"Started (\d{4})", text)
            if m and m.group(1) != str(yr): err(rel, f'started year wrong (want {yr})')
        except ValueError: pass
    v = num(r['total_fund_value_nzd'])
    if v:
        if v >= 1e9: size = (f"${v/1e9:.1f}b").replace('.0b','b')
        elif v >= 1e6: size = f"${v/1e6:.0f}m"
        else: size = f"${v/1e3:.0f}k"
        if f"Fund size {size}" not in text: err(rel, f'fund size {size} missing')
    inv = int(num(r['num_investors']) or 0)
    if inv > 0:
        if f"Investors {inv:,}" not in text: err(rel, f'investors tile wrong (want {inv:,})')
    elif gtv is not None and f"Growth assets {round(gtv)}%" not in text:
        err(rel, 'growth fallback tile missing')
    if gshow is not None:
        drift = (r['drift_flag'] or '').strip()
        if ga is not None:
            wantn = f"Target mix. Actual growth assets were {ga:.1f}% at"
            if wantn not in text: err(rel, 'mix actual line missing')
            if drift == 'On target' and ', on target.' not in text: err(rel, 'drift wording missing (on target)')
            if drift in ('Mild drift','High drift') and ', drifting from target.' not in text: err(rel, 'drift wording missing (drifting)')
    if not other and gshow is not None:
        me = mix.get(g)
        if me and me.get('approved') and f"What that means: {me['text']}" not in text:
            err(rel, 'What that means box missing')

    # dollar context box, recomputed: 40000 * ((1 + r5)^5 - (1 + a5)^5)
    r5 = num(r['return_5yr_pct'])
    if not other and r5 is not None and cat['r5'] is not None:
        dv = round(40000 * ((1 + r5 / 100) ** 5 - (1 + cat['r5'] / 100) ** 5))
        # shown once, in the returns card
        want = "Worth " + f"${abs(dv):,}" + " " + ("more" if dv >= 0 else "less") + " per $40,000 than the average"
        if want not in text: err(rel, f'dollar line wrong (want {want})')
        if text.count('per $40,000') != 1: err(rel, 'dollar figure shown more than once')
        if "Past performance isn't a reliable indicator of future returns." not in text: err(rel, 'past-performance strip missing')
    elif 'per $40,000' in text:
        err(rel, 'dollar line shown without both figures')

    # returns table (v8 layout, 10 Dec): "N-year return | this fund | category avg"
    for ylab, col, ak in (('3-year return','return_3yr_pct','r3'), ('5-year return','return_5yr_pct','r5'),
                          ('7-year return','return_7yr_pct','r7'), ('10-year return','return_10yr_pct','r10')):
        rv = num(r[col])
        seg = re.search(re.escape(ylab) + r'\s+([\-0-9.]+%)(?:\s+([\-0-9.]+%|\u2013))?', text)
        if rv is None:
            if seg: err(rel, f'{ylab} row shown without data')
            continue
        if not seg: err(rel, f'{ylab} row missing'); continue
        if seg.group(1) != f"{rv:.2f}%": err(rel, f'{ylab} value {seg.group(1)} != {rv:.2f}%')
        if other:
            if seg.group(2): err(rel, f'{ylab} shows avg on Other fund')
        else:
            a = cat[ak]
            want_a = f"{a:.2f}%" if a is not None else "\u2013"
            if seg.group(2) != want_a: err(rel, f'{ylab} avg {seg.group(2)} != {want_a}')
            if a is not None:
                m2 = re.search(re.escape(ylab) + r'</div>\s*<div class="vt-c vt-val (t-good|t-warn)">' + re.escape(f"{rv:.2f}%"), page)
                wantc = 't-good' if rv > a else 't-warn'
                if not m2: err(rel, f'{ylab} colour missing')
                elif m2.group(1) != wantc: err(rel, f'{ylab} colour {m2.group(1)} != {wantc}')

    # worst year / vol
    pr = pd.get(r['fund_id'].strip(), {})
    wc, wcy = num(pr.get('worst_calendar_year_pct')), (pr.get('worst_calendar_year') or '').strip()
    wy = num(r['worst_year_pct'])
    if wc is not None and wcy:
        if f"Worst calendar year since inception: {wc:.1f}% ({wcy})" not in text: err(rel, 'worst calendar year missing/wrong')
    elif wy is not None:
        if f"Worst 12 months since inception: {wy:.1f}%" not in text: err(rel, 'worst 12 months fallback missing/wrong')
        if 'Worst calendar year' in text: err(rel, 'rolling 12 months labelled as calendar year')
    vol = num(r['vol_5yr'])
    if vol is not None:
        if f"Five-year volatility sits at {vol:.1f}" not in text and f"Five-year volatility of {vol:.1f}," not in text:
            err(rel, 'volatility missing/wrong')
        elif not other and cat['vol'] is not None:
            diff = vol - cat['vol']
            word = 'close to' if abs(diff) <= 0.5 else ('above' if diff > 0.5 else 'below')
            gauge = f"Five-year volatility of {vol:.1f}, against {cat['vol']:.1f} for the average {g.lower()} fund"
            if f"{word} the {g.lower()} category average of {cat['vol']:.1f}" not in text and gauge not in text:
                err(rel, f'vol comparison wrong (want {word} {cat["vol"]:.1f})')

    # holdings
    holds = []
    for i in range(1, 11):
        nm = ' '.join((r[f'holding{i}_name'] or '').split()); pc = num(r[f'holding{i}_pct'])
        if nm and pc is not None and pc > 0 and not re.search(
                r'\b(receivables?|debtors?|creditors?|payables?|unsettled trades?|outstanding settlements?|'
                r'settlement receipts?|net current assets?|accrued|accruals?|prepayments?)\b', nm, re.I):
            holds.append(((nm.title() if nm.isupper() else nm), pc))
    holds = holds[:5]
    if holds:
        hw = {5: 'five'}.get(len(holds), str(len(holds)))
        if f"Its {hw} biggest investments" not in text: err(rel, 'holdings head missing')
        for nm, pc in holds:
            if nm not in text: err(rel, f'holding missing: {nm}')
            if f"{pc:.1f}%" not in text: err(rel, f'holding pct missing: {nm} {pc:.1f}%')
        cov = sum(p for _, p in holds)
        hc = num(pr.get('holdings_count'))
        of = f" of {int(hc):,}" if hc and hc >= len(holds) else ''
        cov_ok = bool((pr.get('top5_holdings_pct') or '').strip()) and cov <= 100.05
        m = re.search(r'top ' + str(len(holds)) + re.escape(of) + r' holdings(, ([0-9.]+)% of the fund)?\)', text)
        if not m: err(rel, 'holdings line wrong')
        elif cov_ok and (not m.group(2) or abs(float(m.group(2)) - cov) > 0.1): err(rel, 'holdings coverage wrong')
        elif not cov_ok and m.group(2): err(rel, 'coverage shown where top 5 sum past 100%')

    # ethics
    bands = {lbl: band_label(r[p + '_band']) for lbl, p in ETH}
    if any(bands.values()):
        for lbl, b in bands.items():
            m = re.search(re.escape(lbl) + r'\s+(Highest|High|Medium|Low|None|No data)', text)
            if not m: err(rel, f'ethics row missing: {lbl}')
            elif m.group(1) != (b or 'No data'): err(rel, f'ethics {lbl}: {m.group(1)} != {b or "No data"}')
        if not other:
            if f"{g} average" not in text: err(rel, 'ethics column not vs category average')
            for lbl, _ in ETH:
                m = re.search(re.escape(lbl) + r'\s+(?:Highest|High|Medium|Low|None|No data)\s+(Highest|High|Medium|Low|None|No data)', text)
                if m and m.group(1) != (cat_eth[g][lbl] or 'No data'): err(rel, f'ethics avg {lbl}: {m.group(1)} != {cat_eth[g][lbl]}')
    else:
        if "doesn't publish this fund's holdings in enough detail" not in text:
            err(rel, 'ethics no-data sentence missing')

    sus = band_label(r['sustainability_band'])
    if sus:
        m = re.search(r'Sustainability rating\s+(Highest|High|Medium|Low|None)', text)
        if not m or m.group(1) != sus: err(rel, f'sus band wrong (want {sus})')
        if not other and cat_sus.get(g):
            m = re.search(r'Sustainability rating\s+(?:Highest|High|Medium|Low|None)\s+(Highest|High|Medium|Low|None)', text)
            if not m or m.group(1) != cat_sus[g]: err(rel, f'sus category avg wrong (want {cat_sus[g]})')
    else:
        if "doesn't have a sustainability rating" not in text: err(rel, 'sus no-data sentence missing')

    # FAQ fee dollars
    per40k = int(fee * 400 + 0.5)  # same rounding as Hugo's math.Round
    if f"On a $40,000 balance that is about ${per40k:,} a year" not in text and f"On a $40,000 balance that is about ${per40k} a year" not in text:
        err(rel, 'FAQ $/40k wrong')

    # switch FAQ, buttons, card, disclosure
    if sslug in restricted:
        if 'restricted scheme, generally only open' not in text: err(rel, 'restricted switch FAQ missing')
        if 'data-switch-fund' in raw: err(rel, 'switch button on restricted scheme')
    else:
        if 'Use the Switch to this fund button on this page' not in text: err(rel, 'switch FAQ missing')
        if len(re.findall(r'data-switch-fund="?' + re.escape(fslug) + r'(?=["\s>])', raw)) != 3: err(rel, 'hero button / switch card / sticky bar missing')
        if f"Ready to switch to the {prov}" not in text: err(rel, 'switch card heading missing')
    if 'Not sure this is the right fund?' not in text: err(rel, 'quiz CTA not retitled')
    pays = scheme in paying and f"{scheme} / {r['fund_name'].strip()}".lower() not in not_paying
    # disclosure is partner-only (9 Dec): the line for paying funds, nothing at all otherwise
    shows = sslug not in restricted and pays
    if shows and f"{prov} pays us a fee if you switch." not in text: err(rel, 'disclosure missing (fund pays)')
    if not shows and 'pays us a fee if you switch' in text: err(rel, 'disclosure shown on a non-paying fund')
    if "doesn't pay us a fee" in text: err(rel, 'stale non-partner disclosure line')
    if shows and f"Your fees with {prov} are the same whether you switch through BetterSaver or go direct." not in text:
        err(rel, 'disclosure fees sentence missing')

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
