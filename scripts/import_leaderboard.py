#!/usr/bin/env python3
"""Build data/leaderboard/leaderboard.json for the Leaderboard pages (v3).

Inputs:
  1. The v3 data contract (leaderboard-data.json): pods, rib, funds, colours,
     ext (podium ranks 4-10), asOf/published. Its Growth ribbon includes AE
     KiwiSaver Plan and its 7yr history is marked pending.
  2. The previous data/leaderboard/leaderboard.json: carries the AE-EXCLUDED
     ribbon strings (Joe's call, 30 Nov) and the real 7yr history rows (the
     backfill has in fact landed).
  3. data/finder/funds.json + schemes.json (site-load v78.20): last year's #1
     rank today, and fund-page URLs for podium ranks 1-10 (Joe, 2 Dec: link now;
     the fund pages and this page go live together in the January release).

v3 rules (leaderboard-notes v2): ALL prose is category-independent, computed
across the five categories, so the served text never changes with the selector:
the podium commentary, the cherry sentence, FAQ answers, the quarter hand-over
grid and the reign log. Only tables, ribbon and legend follow the category.
Everything is computed here so Hugo server-renders every sentence.

Usage: python3 -I scripts/import_leaderboard.py <contract.json> [funds.json schemes.json]
"""
import json, math, re, sys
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

as_of = date.fromisoformat(new['asOf'])
published = date.fromisoformat(new['published'])
nm, nyr = as_of.month + 4, as_of.year
if nm > 12: nm -= 12; nyr += 1
next_update = f"mid {MONTHS[nm]} {nyr}"

# display-name rule (same as the contract uses): short provider + fund label,
# trailing " Fund" stripped. Drives both the rank table and the URL map.
def short(scheme_name):
    return re.sub(r'\s+KiwiSaver\s+(Superannuation\s+)?(Scheme|Plan)$', '', scheme_name).strip()

rank_tbl = {}   # risk_type -> [(ret3, display_name)] sorted desc
url_map = {}    # display_name -> fund page URL (dropped on collision)
dup_names = set()
for f in funds_tbl:
    name = f"{short(schemes[f['scheme_slug']])} {f['fund_label']}"
    if name.endswith(' Fund'): name = name[:-5]
    url = f"/kiwisaver-funds/{f['scheme_slug']}/{f['fund_slug']}/"
    if name in url_map and url_map[name] != url:
        dup_names.add(name)
    else:
        url_map[name] = url
    if f.get('ret3_pct') is not None:
        rank_tbl.setdefault(f['risk_type'], []).append((f['ret3_pct'], name))
for n in dup_names: url_map.pop(n, None)
for k in rank_tbl: rank_tbl[k].sort(key=lambda x: -x[0])

old_by_label = {c['label']: c for c in old['categories']}
PERIODS = [('p3', '3 yr', '3 year'), ('p5', '5 yr', '5 year'),
           ('p7', '7 yr', '7 year'), ('p10', '10 yr', '10 year')]

crown_ids = set()
linked = unlinked = 0
out_cats = []
agg = []  # per-cat facts for the aggregate prose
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
        funds['FND927'] = {'name': 'Generate Growth', 'colour': '#8A5A2B'}

    # real 7yr history (contract still says pending; backfill has landed)
    rib['p7'] = oc['rib']['p7']

    for p, seq in rib.items():
        for fid in seq.split():
            if fid not in funds:
                sys.exit(f"{label}: {fid} in rib.{p} missing from funds dict")
            crown_ids.add(fid)

    # pods with fund-page URLs: [id, ret, fee, url]
    pods = {}
    for p, rows in cat['pods'].items():
        pods[p] = []
        for fid, ret, fee in rows:
            if fid not in funds:
                sys.exit(f"{label}: {fid} in pods.{p} missing from funds dict")
            u = url_map.get(funds[fid]['name'], '')
            linked += bool(u); unlinked += not u
            pods[p].append([fid, ret, fee, u])

    # ext (ranks 4-10) with URLs: [name, ret, fee, url]
    ext = {}
    for p, rows in cat.get('ext', {}).items():
        ext[p] = []
        for nm_, ret, fee in rows:
            u = url_map.get(nm_, '')
            linked += bool(u); unlinked += not u
            ext[p].append([nm_, ret, fee, u])

    # per-category stats from the 3yr row
    seq3 = rib['p3'].split()
    chg = sum(1 for i in range(1, len(seq3)) if seq3[i] != seq3[i-1])
    hold = len(set(seq3))
    cad = math.floor((len(seq3) * 3) / chg) if chg else len(seq3) * 3
    ly_name = funds[seq3[-5]]['name']
    ranks = rank_tbl.get(SLUGS[cat['id']], [])
    rank = next((i + 1 for i, (_, n) in enumerate(ranks) if n == ly_name), None)

    # reign log: as-at lead line + every reign per period
    p10w, p3w = pods['p10'][0], pods['p3'][0]
    lead = (f"As at {dlabel(as_of)}, the highest returning {label} fund over 10 years "
            f"was {funds[p10w[0]]['name']} at {p10w[1]:.1f}% a year after fees. "
            f"Over 3 years it was {funds[p3w[0]]['name']} at {p3w[1]:.1f}%.")
    qf = new['quarterLabelsFull']
    reign_rows = []
    for p, _, plong in PERIODS:
        seq = rib[p].split()
        runs, start = [], 0
        for i in range(1, len(seq) + 1):
            if i == len(seq) or seq[i] != seq[start]:
                qa, qb = qf[start], qf[i-1]
                runs.append(f"{funds[seq[start]]['name']} ({qa})" if qa == qb
                            else f"{funds[seq[start]]['name']} ({qa} to {qb})")
                start = i
        reign_rows.append({'per': plong, 'text': '; '.join(runs) + '.'})

    # hand-over cells: newest column vs the one before it
    cells = []
    for p, pshort, _ in PERIODS:
        seq = rib[p].split()
        a, b = seq[-2], seq[-1]
        if a != b:
            cells.append({'per': pshort, 'state': 'changed',
                          'from': funds[a]['name'], 'to': funds[b]['name']})
        else:
            cells.append({'per': pshort, 'state': 'held', 'name': funds[b]['name']})

    # distinct current #1s across the four periods (cherry input)
    distinct_winners = len({pods[p][0][0] for p in ('p3', 'p5', 'p7', 'p10')})

    agg.append({'label': label, 'chg': chg, 'cad': cad, 'rank': rank,
                'ly_name': ly_name, 'winners': distinct_winners})

    meta = {
        'title': f"Best performing {label} KiwiSaver funds | BetterSaver",
        'description': (f"The best performing {label} KiwiSaver funds over 3, 5, 7 and 10 years. "
                        f"As at {dlabel(as_of)} the top {label.lower()} fund over 10 years was "
                        f"{funds[p10w[0]]['name']} at {p10w[1]:.1f}% a year after fees."),
    }

    out_cats.append({
        'id': cat['id'], 'label': label, 'slug': SLUGS[cat['id']],
        'funds': funds, 'pods': pods, 'ext': ext, 'rib': rib,
        'st': {'chg': chg, 'hold': hold, 'cad': cad},
        'lead': lead, 'reigns': reign_rows, 'handover': cells,
        'meta': meta,
    })

# ---- category-independent prose (one block, identical on every page) ----
tot_chg = sum(a['chg'] for a in agg)
cad_min, cad_max = min(a['cad'] for a in agg), max(a['cad'] for a in agg)
still_top = [a['ly_name'] for a in agg if a['rank'] == 1]
gone = [a['ly_name'] for a in agg if a['rank'] is None]
if len(still_top) == 0:
    ly_line = "none of them is still on top today."
elif len(still_top) == len(agg):
    ly_line = "every one of them is still on top today."
elif len(still_top) == 1:
    ly_line = f"only one of them, {still_top[0]}, is still on top today."
else:
    ly_line = f"only {len(still_top)} of them are still on top today."
if gone:
    ly_line += ' ' + ' '.join(f"{n} is no longer offered." for n in gone)
commentary = (f"Since December 2020 the 3 year #1 spot has changed {tot_chg} times "
              f"across the five categories, a new name at the top roughly every "
              f"{cad_min} to {cad_max} months. Of the five funds that held a "
              f"3 year #1 a year ago, {ly_line}")

max_w = max(a['winners'] for a in agg)
multi = sum(1 for a in agg if a['winners'] > 1)
max_cats = [a['label'] for a in agg if a['winners'] == max_w]
cats_word = ("every one of the five categories" if multi == len(agg)
             else f"{multi} of the five categories")
cherry = (f"In {cats_word}, different periods crown different winners right now. "
          f"{' and '.join(max_cats)}{' have ' if len(max_cats) > 1 else ' alone has '}"
          f"{max_w} different #1s across {'their' if len(max_cats) > 1 else 'its'} four windows.")
faq_best = (f"It depends on the category and the timeframe you pick. {cherry} "
            f"Ask again next quarter.")

last_q, prev_q = new['quarterLabelsFull'][-1], new['quarterLabelsFull'][-2]
slots = sum(len(c['handover']) for c in out_cats)
chg_n = sum(1 for c in out_cats for cell in c['handover'] if cell['state'] == 'changed')
if chg_n == 0:
    handover_title = (f"From {prev_q} to {last_q}, none of the {slots} #1 spots above "
                      f"changed hands. The record simply grew one column longer.")
else:
    handover_title = f"From {prev_q} to {last_q}, {chg_n} of the {slots} #1 spots above changed hands."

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
    'agg': {'commentary': commentary, 'cherry': cherry, 'faq_best': faq_best,
            'handover_title': handover_title},
    'categories': out_cats,
}
json.dump(out, open(OUT, 'w'), indent=1, ensure_ascii=False)

# index front matter: hand-over title + the quarterly cadence (notes SEO #4)
idx_desc = (f"From {prev_q} to {last_q}, {chg_n} of the {slots} KiwiSaver #1 spots "
            f"changed hands. The top 10 funds in every category over 3, 5, 7 and "
            f"10 years, updated quarterly.")
with open('content/kiwisaver-leaderboard/_index.md', 'w') as fh:
    fh.write('---\n')
    fh.write('title: "The KiwiSaver Leaderboard"\n')
    fh.write('seo:\n')
    fh.write('  title: "Best performing KiwiSaver funds | The KiwiSaver leaderboard | BetterSaver"\n')
    fh.write(f'  description: "{idx_desc}"\n')
    fh.write('---\n')

print(f"wrote {OUT}: crown_count={out['crown_count']}, faq_changes={faq_changes}, "
      f"handover {chg_n}/{slots}, links {linked} matched / {unlinked} unmatched")
print('commentary:', commentary)
print('cherry:', cherry)
print(f"index meta ({len(idx_desc)} chars): {idx_desc}")
for c in out_cats:
    nm_ = [cell for cell in c['handover'] if cell['state'] == 'changed']
    print(f"  {c['label']}: chg={c['st']['chg']} cad={c['st']['cad']} handover-changed={len(nm_)}")
