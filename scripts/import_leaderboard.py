#!/usr/bin/env python3
"""Build data/leaderboard/leaderboard.json for the Leaderboard pages.

Inputs:
  1. The v2 data contract (leaderboard-data_2.json): pods, rib, funds, colours,
     asOf/published/attribution. Its Growth ribbon includes AE KiwiSaver Plan.
  2. The previous data/leaderboard/leaderboard.json: carries the AE-EXCLUDED
     ribbon strings (Joe's call, 30 Nov) and the real 7yr history rows (the
     contract still ships 7yr as "pending"; the backfill has in fact landed).
  3. data/finder/funds.json (site-load v78.20): where last year's #1 ranks today.

Everything dynamic is computed here, nothing hardcoded: stats, the commentary,
the cherry-picking sentence, the FAQ answer and the as-at summary sentence, so
the Hugo build server-renders every sentence (SEO rule 1 in the notes).

Usage: python3 -I scripts/import_leaderboard.py <contract.json>
"""
import json, math, sys
from datetime import date

CONTRACT = sys.argv[1]
OLD_PATH = 'data/leaderboard/leaderboard.json'
# finder data lives on the provider-pages branch until the branches merge;
# pass explicit paths when running from the leaderboard branch
FUNDS_PATH = sys.argv[2] if len(sys.argv) > 2 else 'data/finder/funds.json'
SCHEMES_PATH = sys.argv[3] if len(sys.argv) > 3 else 'data/finder/schemes.json'
OUT = 'data/leaderboard/leaderboard.json'

MONTHS = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July',
          'August', 'September', 'October', 'November', 'December']
SLUGS = {'def': 'defensive', 'con': 'conservative', 'bal': 'balanced',
         'gro': 'growth', 'agg': 'aggressive'}
RISK_TYPES = {'def': 'defensive', 'con': 'conservative', 'bal': 'balanced',
              'gro': 'growth', 'agg': 'aggressive'}

new = json.load(open(CONTRACT))
old = json.load(open(OLD_PATH))
funds_tbl = json.load(open(FUNDS_PATH))
schemes = {s['scheme_slug']: s['provider_name'] for s in json.load(open(SCHEMES_PATH))}

def dlabel(d):
    return f"{d.day} {MONTHS[d.month]} {d.year}"

def ordinal(n):
    if 10 <= n % 100 <= 20: suf = 'th'
    else: suf = {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return f"{n}{suf}"

def serial(xs):
    return ', '.join(xs[:-1]) + ' and ' + xs[-1] if len(xs) > 2 else ' and '.join(xs)

def old_name(c, fid):
    f = c['funds'][fid]
    return f['name'] if isinstance(f, dict) else f[0]

as_of = date.fromisoformat(new['asOf'])
published = date.fromisoformat(new['published'])
nm, nyr = as_of.month + 4, as_of.year
if nm > 12: nm -= 12; nyr += 1
next_update = f"mid {MONTHS[nm]} {nyr}"

# display-name rule (same as the contract uses): short provider + fund label,
# trailing " Fund" stripped. Builds the rank table from the site-load data.
def short(scheme_name):
    import re
    return re.sub(r'\s+KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan)$', '', scheme_name).strip()

rank_tbl = {}  # risk_type -> [(ret3, display_name)] sorted desc
for f in funds_tbl:
    if f.get('ret3_pct') is None: continue
    name = f"{short(schemes[f['scheme_slug']])} {f['fund_label']}"
    if name.endswith(' Fund'): name = name[:-5]
    rank_tbl.setdefault(f['risk_type'], []).append((f['ret3_pct'], name))
for k in rank_tbl: rank_tbl[k].sort(key=lambda x: -x[0])

old_by_label = {c['label']: c for c in old['categories']}
PERIOD_LABEL = {'p3': '3', 'p5': '5', 'p7': '7', 'p10': '10'}

crown_ids = set()
out_cats = []
for cat in new['categories']:
    label = cat['label']
    oc = old_by_label[label]
    funds = {fid: {'name': v[0], 'colour': v[1]} for fid, v in cat['funds'].items()}
    rib = dict(cat['rib'])

    if label == 'Growth':
        # AE excluded (Joe, 30 Nov): the previous ribbon strings are the record.
        for p in ('p3', 'p5', 'p10'):
            rib[p] = oc['rib'][p]
        if 'FND3138' in funds and not any('FND3138' in rib[p] for p in rib):
            del funds['FND3138']
        # Generate Growth re-enters; it takes the slot AE vacated, matching
        # Generate Focused Growth's colour in Aggressive.
        funds['FND927'] = {'name': 'Generate Growth', 'colour': '#8A5A2B'}

    # real 7yr history (contract still says pending; backfill has landed)
    rib['p7'] = oc['rib']['p7']

    # every rib fund must exist in the funds dict
    for p, seq in rib.items():
        for fid in seq.split():
            if fid not in funds:
                sys.exit(f"{label}: {fid} in rib.{p} missing from funds dict")
            crown_ids.add(fid)
    # pods funds too
    for p, rows in cat['pods'].items():
        for fid, _, _ in rows:
            if fid not in funds:
                sys.exit(f"{label}: {fid} in pods.{p} missing from funds dict")

    # stats from the 3yr row
    seq3 = rib['p3'].split()
    chg = sum(1 for i in range(1, len(seq3)) if seq3[i] != seq3[i-1])
    hold = len(set(seq3))
    cad = math.floor((len(seq3) * 3) / chg) if chg else len(seq3) * 3
    ly_id = seq3[-5]
    ly_name = funds[ly_id]['name']

    ranks = rank_tbl.get(RISK_TYPES[cat['id']], [])
    of = len(ranks)
    rank = next((i + 1 for i, (_, n) in enumerate(ranks) if n == ly_name), None)

    base = (f"Since December 2020 the 3 year #1 in {label} has changed {chg} times "
            f"and been held by {hold} different funds, a new name at the top roughly "
            f"every {cad} months.")
    if rank is None:
        commentary = f"{base} Last year's 3 year #1, {ly_name}, is no longer offered."
    else:
        tail = ", still on top, for now." if rank == 1 else "."
        commentary = (f"{base} Last year's 3 year #1, {ly_name}, today ranks "
                      f"{ordinal(rank)} of {of} {label.lower()} funds{tail}")

    # cherry-picking sentence from the four current #1s
    winners = {}
    for p in ('p3', 'p5', 'p7', 'p10'):
        w = funds[cat['pods'][p][0][0]]['name']
        winners.setdefault(w, []).append(PERIOD_LABEL[p])
    names = list(winners)
    if len(names) == 1:
        cherry = f"{names[0]} tops all four tables right now. Hold that thought until next quarter."
    else:
        parts = []
        for n in names:
            ys = winners[n]
            parts.append(f"{n} tops the {serial(ys)} year tables" if len(ys) > 1
                         else f"{n} tops the {ys[0]} year table")
        cherry = '. '.join(parts) + '.'

    faq_best = (f"It depends on the timeframe you pick. As at {dlabel(as_of)}, in "
                f"{label} funds: {cherry} Ask again next quarter.")

    p10w, p3w = cat['pods']['p10'][0], cat['pods']['p3'][0]
    seo_line = (f"As at {dlabel(as_of)}, the highest returning {label} fund over 10 years "
                f"was {funds[p10w[0]]['name']} at {p10w[1]:.1f}% a year after fees. "
                f"Over 3 years it was {funds[p3w[0]]['name']} at {p3w[1]:.1f}%.")

    # sanity: computed stats vs contract (contract Growth differs by design: AE)
    cst = cat.get('st', {})
    if cst and label != 'Growth':
        for k, v in (('chg', chg), ('hold', hold), ('cad', cad)):
            if cst.get(k) != v:
                print(f"  note: {label} {k} computed {v} != contract {cst.get(k)}")
        if cst.get('rankOrd') and rank and ordinal(rank) != cst['rankOrd']:
            print(f"  note: {label} rank computed {ordinal(rank)} != contract {cst['rankOrd']}")

    meta = {
        'title': f"Best performing {label} KiwiSaver funds | BetterSaver",
        'description': (f"The best performing {label} KiwiSaver funds over 3, 5, 7 and 10 years. "
                        f"As at {dlabel(as_of)} the top {label.lower()} fund over 10 years was "
                        f"{funds[p10w[0]]['name']} at {p10w[1]:.1f}% a year after fees."),
    }

    out_cats.append({
        'id': cat['id'], 'label': label, 'slug': SLUGS[cat['id']],
        'funds': funds, 'pods': cat['pods'], 'rib': rib,
        'st': {'chg': chg, 'hold': hold, 'cad': cad},
        'sentences': {'commentary': commentary, 'cherry': cherry,
                      'faq_best': faq_best, 'seo_line': seo_line},
        'meta': meta,
    })

gro = next(c for c in out_cats if c['id'] == 'gro')
seqg = gro['rib']['p3'].split()
faq_changes = sum(1 for i in range(1, len(seqg)) if seqg[i] != seqg[i-1])

out = {
    'asOf': new['asOf'],
    'asOfLabel': dlabel(as_of),
    'published': new['published'],
    'publishedLabel': dlabel(published),
    'nextUpdateLabel': next_update,
    # Joe's wording (1 Dec) over the contract's "supplied by Morningstar"
    'attribution': 'KiwiSaver fund data from the Disclose Register and Morningstar.',
    'quarterLabels': new['quarterLabels'],
    'quarterLabelsFull': new['quarterLabelsFull'],
    'sinceLabel': 'December 2020',
    'crown_count': len(crown_ids),
    'faq_changes': faq_changes,
    'categories': out_cats,
}
json.dump(out, open(OUT, 'w'), indent=1, ensure_ascii=False)

# regenerate the index page's front matter (meta description per quarter)
gro_p10 = gro['pods']['p10'][0]
idx_desc = (f"Best performing KiwiSaver funds over 3, 5, 7 and 10 years, updated quarterly "
            f"from the Disclose Register. Top 10yr Growth fund as at {dlabel(as_of)}: "
            f"{gro['funds'][gro_p10[0]]['name']}, {gro_p10[1]:.1f}% a year.")
with open('content/kiwisaver-leaderboard/_index.md', 'w') as fh:
    fh.write('---\n')
    fh.write('title: "The KiwiSaver Leaderboard"\n')
    fh.write('seo:\n')
    fh.write('  title: "Best performing KiwiSaver funds | The KiwiSaver leaderboard | BetterSaver"\n')
    fh.write(f'  description: "{idx_desc}"\n')
    fh.write('---\n')
print(f"index meta description ({len(idx_desc)} chars)")
print(f"wrote {OUT}: {len(out_cats)} categories, crown_count={out['crown_count']}, "
      f"faq_changes={faq_changes}")
for c in out_cats:
    print(f"  {c['label']}: chg={c['st']['chg']} hold={c['st']['hold']} cad={c['st']['cad']}")
    print(f"    {c['sentences']['commentary'][:150]}")
