#!/usr/bin/env python3
"""Import the leaderboard history CSV into data/leaderboard/leaderboard.json.

Usage: python3 -I scripts/import_leaderboard.py <leaderboard_history.csv>

The CSV is the append-only record: top 3 funds per category x period (3/5/10
years) per quarter, from the Disclose Register. History is append only; this
importer never reorders or rewrites published quarters, it only re-expresses
the CSV as the page's data contract (leaderboard-data v3 shape: per-category
funds {id: {name, colour}}, pods, rib arrays, quarter label arrays).

Colours: one colour per fund within its category, identical across ribbon,
podium bars and legend. Assignments are pinned in scripts/leaderboard_colours.json
(the approved design's map); a fund not yet in the seed gets the next palette
colour not used in its category, and the seed should then be updated so the
assignment stays stable quarter to quarter.
"""
import csv, json, os, re, sys

CSV_PATH = sys.argv[1]
HERE = os.path.dirname(__file__)
OUT = os.path.join(HERE, '..', 'data', 'leaderboard')
SEED_PATH = os.path.join(HERE, 'leaderboard_colours.json')

CATS = [('def', 'Defensive'), ('con', 'Conservative'), ('bal', 'Balanced'),
        ('gro', 'Growth'), ('agg', 'Aggressive')]
PERIODS = [('p3', '3'), ('p5', '5'), ('p7', '7'), ('p10', '10')]

# Provider brand colours, taken from each provider's own site (Nov 2026):
# dominant saturated colour in their stylesheets, or their stated theme colour.
# Funds inherit their provider's colour; same-provider siblings take lightness
# variants, and a per-category pass nudges any two winners that would be hard
# to tell apart in the ribbon.
BRAND = {
    'Milford': '#163959', 'Simplicity': '#FF5B00', 'Generate': '#215F9D',
    'Fisher Funds': '#00447C', 'Pathfinder': '#E58571', 'Kernel': '#0F5C53',
    'Booster': '#007ABC', 'OneAnswer': '#006BDE', 'Westpac': '#DA1710',
    'ASB': '#FDB913', 'Sharesies': '#E50072', 'Pie': '#2B7FDA',
    'QuayStreet': '#348899', 'MAS': '#003478', 'NZ Funds': '#13294B',
    'Summer': '#00AEEF', 'Smart': '#29338C', 'GoalsGetter': '#4B2994',
    'InvestNow': '#009640', 'AMP': '#007DBD', 'SBS Wealth': '#FF6900',
    'New Zealand Defence Force': '#003D7D',
}
PALETTE = ['#00D671', '#E8795A', '#4C6FFF', '#8A5A2B', '#5E6E9E', '#D14FA2',
           '#2E8B8B', '#C9A227', '#B05BD6']


def hex_to_hls(h):
    import colorsys
    h = h.lstrip('#')
    r, g, b = (int(h[i:i+2], 16)/255 for i in (0, 2, 4))
    return colorsys.rgb_to_hls(r, g, b)


def hls_to_hex(h, l, s):
    import colorsys
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return '#%02X%02X%02X' % (round(r*255), round(g*255), round(b*255))

def short_name(scheme):
    return re.sub(r'\s+KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan)$', '', scheme).strip()


def display_name(r):
    f = r['fund'].strip()
    p = short_name(r['provider'])
    if not f.lower().startswith(p.lower()):
        f = p + ' ' + f
    return re.sub(r'\s+Fund$', '', f)


rows = list(csv.DictReader(open(CSV_PATH, newline='', encoding='utf-8-sig')))
quarters = sorted({r['quarter_end'] for r in rows})
latest = quarters[-1]
by_id = {}
for r in rows:
    by_id.setdefault(r['fund_id'], r)

seed = json.load(open(SEED_PATH)) if os.path.exists(SEED_PATH) else {}

y0, m0 = int(quarters[0][:4]), int(quarters[0][5:7])
q0 = (m0 + 2) // 3
labels, labels_full = [], []
for i in range(len(quarters)):
    t = (y0 * 4 + q0 - 1) + i
    q, y = t % 4 + 1, t // 4
    labels.append(f"Q{q} {str(y)[2:]}")
    labels_full.append(f"Q{q} {y}")

cats_out = []
for cid, clabel in CATS:
    sub = [r for r in rows if r['category'] == clabel]
    pods, rib = {}, {}
    used_ids = []  # order of first appearance: ribbons oldest-first, then podiums
    for pk, py in PERIODS:
        prs = [r for r in sub if r['period_yrs'] == py]
        seq = []
        for q in quarters:
            win = next(r for r in prs if r['quarter_end'] == q and r['rank'] == '1')
            seq.append(win['fund_id'])
            if win['fund_id'] not in used_ids:
                used_ids.append(win['fund_id'])
        rib[pk] = ' '.join(seq)
        cur = sorted((r for r in prs if r['quarter_end'] == latest), key=lambda r: int(r['rank']))
        pod = []
        for r in cur:
            e = [r['fund_id'], float(r['return_pa_pct']), float(r['fee_now_pct'])]
            pod.append(e)
            if r['fund_id'] not in used_ids:
                used_ids.append(r['fund_id'])
        pods[pk] = pod

    cat_seed = seed.get(cid, {})
    funds = {}
    prov_seen = {}
    import colorsys as _cs
    for fid in used_ids:
        r = by_id[fid]
        pshort = short_name(r['provider'])
        base = BRAND.get(pshort)
        if base:
            k = prov_seen.get(pshort, 0)
            prov_seen[pshort] = k + 1
            h, l, s = hex_to_hls(base)
            steps = [0, 0.20, -0.14, 0.32, -0.24, 0.12]
            l2 = min(0.84, max(0.16, l + steps[k % len(steps)]))
            colour = hls_to_hex(h, l2, s)
        else:
            colour = cat_seed.get(fid) or next(c for c in PALETTE if c not in funds.values())
            print(f"NOTE: no brand colour for {pshort} ({fid}); using palette {colour}")
        funds[fid] = {'name': display_name(r), 'colour': colour}

    # legibility pass: ribbon winners in this category must stay tellable
    # apart. Greedy, ordered by quarters held: the funds that dominate the
    # ribbon keep their true brand colour; lesser winners shift.
    from collections import Counter as _Counter
    held = _Counter(f for pk, _ in PERIODS for f in rib[pk].split(' '))
    def _rgb(hx):
        hx = hx.lstrip('#')
        return tuple(int(hx[i:i+2], 16) for i in (0, 2, 4))
    def _dist(a, b):
        return sum((x-y)**2 for x, y in zip(_rgb(a), _rgb(b))) ** 0.5
    placed = []
    for fid, _n in held.most_common():
        orig = funds[fid]['colour']
        if all(_dist(orig, p) >= 72 for p in placed):
            placed.append(orig)
            continue
        h, l, s = hex_to_hls(orig)
        cands = []
        for dh in (0, 0.03, -0.03, 0.06, -0.06, 0.1, -0.1, 0.15, -0.15):
            for l2 in [x/100 for x in range(18, 85, 6)]:
                for s2 in (s, min(1.0, s+0.2), max(0.3, s-0.2)):
                    c = hls_to_hex((h+dh) % 1.0, l2, s2)
                    if all(_dist(c, p) >= 72 for p in placed):
                        cands.append((_dist(c, orig), c))
        if cands:
            cands.sort()
            funds[fid]['colour'] = cands[0][1]
        placed.append(funds[fid]['colour'])

    eligible = int(next(r for r in sub if r['quarter_end'] == latest and r['period_yrs'] == '3')['eligible_funds'])
    notes = {r['fund_id']: r['note'].strip() for r in sub
             if r['quarter_end'] == latest and (r['note'] or '').strip()}
    cat = {'id': cid, 'label': clabel, 'eligible': eligible, 'funds': funds,
           'pods': pods, 'rib': rib}
    if notes:
        cat['notes'] = notes
    cats_out.append(cat)

out = {
    'asOf': latest,
    'quarters': len(quarters),
    'firstQuarter': {'q': q0, 'year': y0},
    'quarterLabels': labels,
    'quarterLabelsFull': labels_full,
    'categories': cats_out,
}

os.makedirs(OUT, exist_ok=True)
json.dump(out, open(os.path.join(OUT, 'leaderboard.json'), 'w'), indent=1)
print(f"quarters: {len(quarters)} ({quarters[0]} -> {latest})")
for c in cats_out:
    print(' ', c['label'], 'funds:', len(c['funds']))
