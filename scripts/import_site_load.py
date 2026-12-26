#!/usr/bin/env python3
"""Import the BetterSaver site-load CSV into data/finder/*.json.

Usage: python3 -I scripts/import_site_load.py <site_load.csv> <data_as_at YYYY-MM-DD> [page_data_funds.csv] [page_data_schemes.csv]

The optional page-data CSV (bettersaver_page_data_funds_v1 and later) adds the
fields the site file doesn't carry, joined on fund_id: worst calendar year,
holdings count and top-5 coverage. Every figure the site file does carry
(fees, returns, averages, ratings, ethics) still comes from the site file
(Joe, 9 Dec 2026: stay on v78.20 figures).

The optional page-data schemes CSV supplies each scheme's About text (Joe,
9 Dec 2026: use the new About text), matched on the scheme name.

Who pays BetterSaver a fee comes from data/finder/partners.json, never from
the CSV: that list changes and a wrong "doesn't pay us" is a disclosure error.

Generates schemes.json, funds.json, categories.json and updates review.json's
data_as_at. Restricted flags are carried over from the existing schemes.json
(the CSV doesn't carry them); new schemes default to not restricted.
"""
import csv, json, re, sys, os
from datetime import datetime

CSV_PATH, AS_AT = sys.argv[1], sys.argv[2]
PAGE_DATA_PATH = sys.argv[3] if len(sys.argv) > 3 else None
PAGE_SCHEMES_PATH = sys.argv[4] if len(sys.argv) > 4 else None
OUT = os.path.join(os.path.dirname(__file__), '..', 'data', 'finder')

CAT_ORDER = ['Aggressive', 'Growth', 'Balanced', 'Conservative', 'Defensive', 'Other']
# Single-sector funds roll into Other on the public pages (v3 design)

def slugify(s):
    return re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', s.lower())).strip('-')

def short_name(scheme):
    return re.sub(r'\s+KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan)$', '', scheme).strip()

def money(n):
    if n >= 1e9: return f"${n/1e9:.1f} billion".replace('.0 billion', ' billion')
    return f"${n/1e6:.0f} million"

def band_label(v):
    v = (v or '').strip().lower()
    m = {'none': 'None', 'low': 'Low', 'medium': 'Medium', 'high': 'High',
         'very high': 'Highest', 'highest': 'Highest'}
    return m.get(v)


ACCOUNTING_LINE = re.compile(
    r'\b(receivables?|debtors?|creditors?|payables?|unsettled trades?|'
    r'outstanding settlements?|settlement receipts?|net current assets?|'
    r'accrued|accruals?|prepayments?)\b', re.I)

def no_emdash(t):
    """Site-wide copy rule: no em dashes. Split into sentences instead."""
    import re as _re
    t = _re.sub(r'\s+\u2014\s+(\w)', lambda m: '. ' + m.group(1).upper(), t)
    return t.replace('\u2014', '-')


def num(v):
    v = (v or '').strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None

rows = list(csv.DictReader(open(CSV_PATH, newline='', encoding='utf-8-sig')))

page_data = {}
if PAGE_DATA_PATH:
    page_data = {r['fund_id'].strip(): r for r in csv.DictReader(open(PAGE_DATA_PATH, newline='', encoding='utf-8-sig'))}

partners_path = os.path.join(OUT, 'partners.json')
partners_cfg = json.load(open(partners_path)) if os.path.exists(partners_path) else None
paying = {x.strip().lower() for x in (partners_cfg or {}).get('schemes', [])}
# funds inside a paying scheme that don't pay us, as "Scheme name / fund name"
not_paying = {x.strip().lower() for x in (partners_cfg or {}).get('funds_that_do_not_pay', [])}

about_by_scheme, started_by_scheme = {}, {}
if PAGE_SCHEMES_PATH:
    for r in csv.DictReader(open(PAGE_SCHEMES_PATH, newline='', encoding='utf-8-sig')):
        key = r['scheme_name'].strip().lower()
        if (r.get('about') or '').strip():
            about_by_scheme[key] = r['about'].strip()
        # earliest fund start date in the scheme, from Disclose (closed funds included)
        if (r.get('started_year') or '').strip().isdigit():
            started_by_scheme[key] = r['started_year'].strip()

# --- categories ---
cats = []
for label in CAT_ORDER:
    sub = [r for r in rows if (('Other' if r['category'].strip() in ('', 'Single-sector') else r['category'].strip())) == label]
    # Other never carries averages: mixed sectors make a single comparator
    # meaningless (v78.20 ships a blanket 7.19 on Other rows; ignored by design)
    ret = next((num(r['peer_avg_return_5yr']) for r in sub if num(r['peer_avg_return_5yr']) is not None), None) if label != 'Other' else None
    fee = next((num(r['peer_avg_fee_pct']) for r in sub if num(r['peer_avg_fee_pct']) is not None), None) if label != 'Other' else None
    def _pavg(col):
        vals = [num(r[col]) for r in sub if num(r.get(col)) is not None]
        return round(sum(vals) / len(vals), 2) if vals and label != 'Other' else None
    cats.append({'risk_type': slugify(label), 'label': label, 'fund_count': len(sub),
                 'group_avg_ret5': ret, 'group_avg_fee': fee,
                 'group_avg_ret3': _pavg('return_3yr_pct'),
                 'group_avg_ret7': _pavg('return_7yr_pct'),
                 'group_avg_ret10': _pavg('return_10yr_pct'),
                 'group_avg_vol': _pavg('vol_5yr'),
                 # range of 5-year volatility in the category, for the fund page's
                 # "ups and downs" gauge (fewest to most)
                 'vol_min': (min(v for v in (num(r.get('vol_5yr')) for r in sub) if v is not None) if label != 'Other' and any(num(r.get('vol_5yr')) is not None for r in sub) else None),
                 'vol_max': (max(v for v in (num(r.get('vol_5yr')) for r in sub) if v is not None) if label != 'Other' and any(num(r.get('vol_5yr')) is not None for r in sub) else None)})

# --- restricted carry-over ---
restricted_slugs = set()
old_path = os.path.join(OUT, 'schemes.json')
if os.path.exists(old_path):
    for s in json.load(open(old_path)):
        if s.get('restricted'):
            restricted_slugs.add(s['scheme_slug'])

# --- funds + schemes ---
funds, schemes = [], {}
for r in rows:
    scheme = r['provider'].strip()
    sslug = slugify(scheme)
    prov = short_name(scheme)
    cat_label = r['category'].strip()
    if cat_label in ('', 'Single-sector'): cat_label = 'Other'
    rtype = slugify(cat_label)
    rec = r['bettersaver_rating'].strip() == 'Recommended'
    ret5 = num(r['return_5yr_pct'])
    peer = num(r['peer_avg_return_5yr'])
    # Other has no comparator group by design, whatever the CSV ships (v78.20
    # puts a blanket 7.19 on Other rows): the verdict must stay "Not rated"
    if cat_label == 'Other':
        peer = None
    fee = num(r['fee_pct'])

    name = r['fund_name'].strip()
    label = name
    if name.lower() == scheme.lower():
        # named-after-scheme fund: display as provider + generic label
        name = ''
        label = re.sub(r'^.*?(KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan))$', r'\1', scheme)
    elif name.lower().startswith(prov.lower() + ' '):
        name = name[len(prov) + 1:]
        label = name

    # brand casing: the source has one fund as "Kiwisaver Cash Fund"
    name = re.sub(r'\bKiwisaver\b', 'KiwiSaver', name)
    label = re.sub(r'\bKiwisaver\b', 'KiwiSaver', label)

    variant = ''
    launch_label = expected_label = None
    if not rec:
        if peer is None:
            variant = 'no_group'
        elif ret5 is not None:
            variant = 'failed_check'
        else:
            variant = 'under_5_years'
            d = (r['inception_date'] or '').strip()
            if d:
                try:
                    dt = datetime.strptime(d.split()[0], '%d/%m/%Y')
                    launch_label = dt.strftime('%B %Y')
                    expected_label = dt.replace(year=dt.year + 5, day=1).strftime('%B %Y')
                except ValueError:
                    pass

    growth = num(r.get('growth_target_pct')) 
    if growth is None: growth = num(r.get('growth_actual_pct'))
    risk = (r.get('risk_indicator') or '').strip()
    f = {
        'fund_slug': slugify(r['fund_name']),
        'scheme_slug': sslug,
        'fund_name': name,
        'fund_label': label,
        'risk_type': rtype,
        'public_rating': 'recommended' if rec else 'not_recommended',
        'verdict_variant': variant,
        'fee_pct': fee,
        'ret5_pct': ret5,
        'partnered': r['is_partner'].strip() == 'yes',
        'ret3_pct': num(r.get('return_3yr_pct')),
        'ret7_pct': num(r.get('return_7yr_pct')),
        'ret10_pct': num(r.get('return_10yr_pct')),
        'growth_pct': (round(growth) if growth is not None else None),
        'risk': (int(risk) if risk.isdigit() else None),
        'restricted': sslug in restricted_slugs,
        'status': 'open',
        # ordering key for the partner-fund cards only; never shown
        'score': num(r.get('bettersaver_score')),
    }
    if partners_cfg is not None:
        f['pays_fee'] = (scheme.lower() in paying
                         and f"{scheme} / {r['fund_name'].strip()}".lower() not in not_paying)
    if launch_label: f['launch_label'] = launch_label
    if expected_label: f['rating_expected_label'] = expected_label
    # --- fund-page detail fields (stage 2; pages build when the design lands) ---
    detail = {
        'blurb': no_emdash((r.get('blurb') or '').strip()),
        'grade_explainer': no_emdash((r.get('grade_explainer') or '').strip()),
        'vol_5yr': num(r.get('vol_5yr')),
        'worst_year_pct': num(r.get('worst_year_pct')),
        'value_nzd': num(r.get('total_fund_value_nzd')),
        'members': int(num(r.get('num_investors')) or 0),
        'growth_target_pct': num(r.get('growth_target_pct')),
        'growth_actual_pct': num(r.get('growth_actual_pct')),
        'drift_flag': (r.get('drift_flag') or '').strip(),
        'pds': (r.get('PDS') or '').strip(),
        'join_url': (r.get('provider_join_url') or '').strip(),
        'commission_text': no_emdash((r.get('commission_text') or '').strip()),
        'inception_label': launch_label or '',
        'sus_band': band_label(r.get('sustainability_band')),
        'nz_holdings_band': band_label(r.get('nz_holdings_band')),
    }
    # started year + compact fund-size label for the fund-page facts strip
    d0 = (r['inception_date'] or '').strip()
    if d0:
        try:
            detail['started_year'] = datetime.strptime(d0.split()[0], '%d/%m/%Y').year
        except ValueError:
            pass
    v = detail['value_nzd']
    if v:
        if v >= 1e9: detail['size_label'] = (f"${v/1e9:.1f}b").replace('.0b', 'b')
        elif v >= 1e6: detail['size_label'] = f"${v/1e6:.0f}m"
        else: detail['size_label'] = f"${v/1e3:.0f}k"
    if not launch_label:
        d0 = (r['inception_date'] or '').strip()
        if d0:
            try:
                detail['inception_label'] = datetime.strptime(d0.split()[0], '%d/%m/%Y').strftime('%B %Y')
            except ValueError:
                pass
    alloc = []
    for part in (r.get('asset_allocation') or '').split(';'):
        part = part.strip()
        if part and ' ' in part:
            lbl, _, pct = part.rpartition(' ')
            try: alloc.append({'label': lbl, 'pct': float(pct)})
            except ValueError: pass
    detail['allocation'] = alloc
    holdings = []
    for i in range(1, 11):
        nm = (r.get(f'holding{i}_name') or '').strip()
        pc = num(r.get(f'holding{i}_pct'))
        nm = ' '.join(nm.split())
        # zero or negative lines are accounting entries (Admin Fees, Creditors,
        # Net Current Assets, prepaid applications), not investments; and named
        # accounting lines drop out too (Joe's 8 Dec data rule, dev notes 9 Dec).
        # Bank and cash accounts, cash funds and futures/derivatives stay in.
        if nm and pc is not None and pc > 0 and not ACCOUNTING_LINE.search(nm):
            holdings.append({'name': nm.title() if nm.isupper() else nm, 'pct': pc})
    detail['holdings'] = holdings
    eth = {}
    for lbl, pref in (('Adult entertainment','adult_entertainment'),('Alcohol','alcohol'),('Animal testing','animal_testing'),('Civilian weapons','small_arms'),('Gambling','gambling'),('Nuclear power','nuclear'),('Tobacco','tobacco'),('Weapons of war','controversial_weapons')):
        eth[lbl] = band_label(r.get(pref + '_band'))
    detail['ethics'] = eth
    # --- page-data enrichment (fields the site file doesn't carry) ---
    pd = page_data.get(r['fund_id'].strip())
    if pd:
        wc = num(pd.get('worst_calendar_year_pct'))
        wy = (pd.get('worst_calendar_year') or '').strip()
        if wc is not None and wy:
            detail['worst_cal_pct'] = wc
            detail['worst_cal_year'] = wy
        hc = num(pd.get('holdings_count'))
        if hc: detail['holdings_count'] = int(hc)
        # blank in the page data where the top 5 sum past 100% (hedged and
        # single-holding funds): no coverage line for those
        detail['top5_cov_ok'] = bool((pd.get('top5_holdings_pct') or '').strip())
    # dollar context box: 40000 * ((1 + r5)^5 - (1 + a5)^5), whole dollars,
    # from the same figures the page shows (advice-screen formula)
    if ret5 is not None and peer is not None:
        detail['dollar_vs_avg_5yr'] = int(round(40000 * ((1 + ret5 / 100) ** 5 - (1 + peer / 100) ** 5)))
    f['detail'] = detail
    reason = no_emdash((r.get('fund_list_reason') or '').strip())
    if reason: f['reason'] = reason
    funds.append(f)

    s = schemes.setdefault(sslug, {
        'scheme_slug': sslug, 'scheme_name': scheme, 'provider_name': prov,
        'members': 0, 'value_nzd': 0.0,
        'about': no_emdash(about_by_scheme.get(scheme.lower()) or r['provider_description'].strip()),
        'partner_flags': [], 'restricted': sslug in restricted_slugs, 'status': 'open',
    })
    s['members'] += int(num(r['num_investors']) or 0)
    s['value_nzd'] += num(r['total_fund_value_nzd']) or 0.0
    s['partner_flags'].append(r['is_partner'].strip() == 'yes')

out_schemes = []
for s in sorted(schemes.values(), key=lambda x: x['scheme_name']):
    flags = s.pop('partner_flags')
    s['partner_state'] = 'all' if all(flags) else ('some' if any(flags) else 'none')
    # disclosure line: only when partners.json exists; otherwise hidden
    if partners_cfg is not None:
        s['pays_fee'] = s['scheme_name'].strip().lower() in paying
        # funds in a paying scheme that don't pay, for the scheme-level line
        s['non_paying_funds'] = sorted(f['fund_label'] for f in funds
                                       if f['scheme_slug'] == s['scheme_slug'] and s['pays_fee'] and not f.get('pays_fee'))
    s['partnered'] = any(flags)
    v = s.pop('value_nzd')
    s['total_value'] = money(v)
    s['total_value_m'] = round(v / 1e6, 1)
    out_schemes.append(s)


# --- ethics / sustainability (simple average of normalised scores across funds) ---
ETHICS = [
    ('Adult entertainment', 'adult_entertainment'),
    ('Alcohol', 'alcohol'),
    ('Animal testing', 'animal_testing'),
    ('Civilian weapons', 'small_arms'),
    ('Gambling', 'gambling'),
    ('Nuclear power', 'nuclear'),
    ('Tobacco', 'tobacco'),
    ('Weapons of war', 'controversial_weapons'),
]

def band_of(avg):
    if avg is None: return None
    if avg <= 0.0: return 'None'
    if avg <= 25.0: return 'Low'
    if avg <= 50.0: return 'Medium'
    if avg <= 75.0: return 'High'
    return 'Highest'

def mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None

def sus_score(r):
    v = (r.get('sustainability_score') or '').strip()
    try: return float(v)
    except ValueError: return None

def norm_score(r, prefix):
    v = (r.get(prefix + '_score_normalised') or '').strip()
    try: return float(v)
    except ValueError: return None

market = {'ethics': {}, 'avg_fee_pct': round(mean([num(r['fee_pct']) for r in rows]), 2)}
for label, prefix in ETHICS:
    market['ethics'][label] = band_of(mean([norm_score(r, prefix) for r in rows]))
market_sus_mean = mean([sus_score(r) for r in rows])
market['sustainability_mean'] = round(market_sus_mean, 1) if market_sus_mean is not None else None

by_scheme = {}
for r in rows:
    by_scheme.setdefault(slugify(r['provider'].strip()), []).append(r)

for s in out_schemes:
    sub = by_scheme.get(s['scheme_slug'], [])
    eth = {}
    for label, prefix in ETHICS:
        eth[label] = band_of(mean([norm_score(r, prefix) for r in sub]))
    s['ethics'] = eth
    sus = [sus_score(r) for r in sub]
    sus_rated = [v for v in sus if v is not None]
    s['sus_band'] = band_of(mean(sus_rated)) if sus_rated else None
    s['sus_rated'] = len(sus_rated)
    s['sus_above'] = sum(1 for v in sus_rated if market_sus_mean is not None and v > market_sus_mean)
    # optional provider fact columns, pass through when the CSV gains them
    first = sub[0] if sub else {}
    if s['scheme_name'].strip().lower() in started_by_scheme:
        s['provider_started'] = started_by_scheme[s['scheme_name'].strip().lower()]
    for col, key in (('provider_started', 'provider_started'), ('provider_nz_owned', 'nz_owned')):
        v = (first.get(col) or '').strip()
        if v:
            s[key] = v
    # a scheme is a default provider when any of its funds is a default fund
    if any((r.get('is_default_fund') or '').strip() == 'yes' for r in sub):
        s['default_provider'] = 'yes'


# --- v4: per-scheme stats, Stands out / Worth weighing bullets, consider list ---
funds_by_scheme = {}
for f in funds:
    funds_by_scheme.setdefault(f['scheme_slug'], []).append(f)
cat_fee = {c['label']: c['group_avg_fee'] for c in cats}
mkt_fee = market['avg_fee_pct']

def fmt_pct(v):
    s = f"{v:.2f}".rstrip('0').rstrip('.')
    return s + '%'

def sus_band_row(r):
    return band_of(sus_score(r))

for s in out_schemes:
    sub = by_scheme.get(s['scheme_slug'], [])
    sf = funds_by_scheme.get(s['scheme_slug'], [])
    M = len(sf)
    rec_count = sum(1 for f in sf if f['public_rating'] == 'recommended')
    fees = [f['fee_pct'] for f in sf if f['fee_pct'] is not None]
    avg_fee = round(mean(fees), 2) if fees else None
    s['fund_count'] = M
    s['rec_count'] = rec_count
    s['avg_fee_pct'] = avg_fee

    # performance vs category average (rows with both numbers)
    perf = []
    for r, f in zip(sub, sf):
        ret5, peer = num(r['return_5yr_pct']), num(r['peer_avg_return_5yr'])
        if ret5 is not None and peer is not None:
            perf.append((f['fund_label'], ret5, peer))
    rated = len(perf)
    beats = [p for p in perf if p[1] > p[2]]
    trails = [p for p in perf if p[1] < p[2]]
    under5 = sum(1 for f in sf if f['verdict_variant'] == 'under_5_years')

    # fund-level sustainability bands
    sus_bands = [sus_band_row(r) for r in sub]
    sus_rated = [b for b in sus_bands if b is not None]
    sus_high = sum(1 for b in sus_rated if b in ('High', 'Highest'))
    s['sus_high'] = sus_high

    first = sub[0] if sub else {}

    def norm_bullet(t):
        # marketing rules: one five-level scale, singular variants
        t = no_emdash(t.rstrip('.')).replace('Very High', 'Highest').replace('Very high', 'Highest')
        t = t.replace('1 of its 1 funds with a sustainability rating score',
                      'Its only fund with a sustainability rating scores')
        t = re.sub(r'\b1 of its 1 funds\b', 'its only fund', t)
        return t

    s['sw_good'] = [norm_bullet(v) for i in (1, 2, 3)
                    if (v := (first.get(f'provider_positive_{i}') or '').strip())]
    s['sw_warn'] = [norm_bullet(v) for i in (1, 2, 3)
                    if (v := (first.get(f'provider_negative_{i}') or '').strip())]
    # public pages are information only (9 Dec): no line about a list, rating
    # or recommendation
    LISTY = re.compile(r'\b(our list|our recommended list|recommend\w*|rated|rating score|criteria|make[s]? our)\b', re.I)
    s['sw_good'] = [g for g in s['sw_good'] if not LISTY.search(g) or 'sustainability rating' in g]
    s['sw_warn'] = [w for w in s['sw_warn'] if not LISTY.search(w) or 'sustainability rating' in w]
    # a metric appears on one side only: drop the weaker complementary perf claim
    if any('five-year record trail' in w for w in s['sw_warn']):
        s['sw_good'] = [g for g in s['sw_good'] if 'five-year record beat' not in g]

# --- fund pages: other funds from BetterSaver partners (dev notes 9 Dec) ---
# Same category, partner funds only (pays_fee, from partners.json), not the fund
# itself, ordered by bettersaver_score high to low (ties: lower fee), top 3.
# None qualify (e.g. Other): the section is hidden. Other has no category to
# match, so it never gets picks.
prov_by_slug = {s['scheme_slug']: s['provider_name'] for s in out_schemes}
seen_paths = set()
for f in funds:
    path = (f['scheme_slug'], f['fund_slug'])
    if path in seen_paths:
        sys.exit(f"duplicate fund URL: {path}")
    seen_paths.add(path)
for f in funds:
    f['detail']['similar'] = []
    if f['risk_type'] == 'other':
        continue
    cands = [g for g in funds
             if g['risk_type'] == f['risk_type'] and g is not f and g.get('pays_fee')
             and not g['restricted'] and g['status'] == 'open']
    cands.sort(key=lambda g: (-(g.get('score') if g.get('score') is not None else -1e9),
                              g['fee_pct'] if g['fee_pct'] is not None else 99))
    f['detail']['similar'] = [{
        'scheme_slug': g['scheme_slug'], 'fund_slug': g['fund_slug'],
        'title': f"{prov_by_slug[g['scheme_slug']]} {g['fund_label']}",
        'fee_pct': g['fee_pct'], 'ret5_pct': g['ret5_pct'],
    } for g in cands[:3]]

# consider: partner schemes, ranked by recommendation rate then size
partners = [s for s in out_schemes if s['partnered']]
partners.sort(key=lambda s: (-(s['rec_count'] / s['fund_count'] if s['fund_count'] else 0), -s['members']))
for s in out_schemes:
    s['consider'] = [p['scheme_slug'] for p in partners if p['scheme_slug'] != s['scheme_slug']][:3]


market['sus_band'] = band_of(market_sus_mean)

# category ethics + sustainability averages for the fund page comparison
# (fund vs ITS OWN category, matching the advice screen's group average)
for c in cats:
    sub = [r for r in rows if slugify('Other' if r['category'].strip() in ('', 'Single-sector') else r['category'].strip()) == c['risk_type']]
    if c['label'] == 'Other' or not sub:
        c['ethics'] = None; c['sus_band'] = None; continue
    c['ethics'] = {label: band_of(mean([norm_score(r, prefix) for r in sub])) for label, prefix in ETHICS}
    # sustainability scores come in five fixed steps (0/25/50/75/100 = None to
    # Highest), so the category average takes the nearest step
    sm = mean([sus_score(r) for r in sub])
    c['sus_band'] = None if sm is None else ['None', 'Low', 'Medium', 'High', 'Highest'][int(round(sm / 25.0))]
json.dump(market, open(os.path.join(OUT, 'market.json'), 'w'), indent=1)

os.makedirs(OUT, exist_ok=True)

def list_wording(o):
    """Public pages say "our list", never "our recommended list" (dev notes, 9 Dec)."""
    if isinstance(o, str):
        o = re.sub(r'\b(?:our|the) recommended list\b', 'our list', o)
        return re.sub(r'\bOur recommended list\b', 'Our list', o)
    if isinstance(o, list): return [list_wording(x) for x in o]
    if isinstance(o, dict): return {k: list_wording(v) for k, v in o.items()}
    return o
out_schemes, funds, cats = list_wording(out_schemes), list_wording(funds), list_wording(cats)
json.dump(out_schemes, open(os.path.join(OUT, 'schemes.json'), 'w'), indent=1)
json.dump(funds, open(os.path.join(OUT, 'funds.json'), 'w'), indent=1)
json.dump(cats, open(os.path.join(OUT, 'categories.json'), 'w'), indent=1)

review_path = os.path.join(OUT, 'review.json')
review = json.load(open(review_path)) if os.path.exists(review_path) else {}
review['data_as_at'] = AS_AT
# dataset version for fine print ("Data: BetterSaver dataset v78.20"), from the file name
_m = re.search(r'_v(\d+(?:\.\d+)*)_site_load', os.path.basename(CSV_PATH))
if _m: review['dataset_version'] = 'v' + _m.group(1)
json.dump(review, open(review_path, 'w'), indent=1)

rec_n = sum(1 for f in funds if f['public_rating'] == 'recommended')
print(f"schemes: {len(out_schemes)}, funds: {len(funds)}, recommended: {rec_n}, data_as_at: {AS_AT}")
for c in cats: print(' ', c['label'], c['fund_count'], c['group_avg_ret5'], c['group_avg_fee'])
