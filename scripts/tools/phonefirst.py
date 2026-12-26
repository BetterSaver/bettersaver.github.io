"""Rewrite a desktop-first stylesheet as phone-first.

Every declaration is keyed by (selector, property, non-width conditions). For
each key the winning value at every width interval is worked out from the
original cascade (source order, !important). The phone value becomes a base
(unconditional) declaration; each later change becomes a min-width
declaration. Placement keeps source order: each declaration sits no earlier
than the original declaration that wins at that width, and no earlier than
any declaration of the same key that is also active there.

Keys whose value disappears at wider widths (set only for phones, nothing on
the same selector to fall back to) are restored from the same selector's
shorthand or longhand family where possible, else listed as UNRESOLVED.

Usage: phonefirst.py in.css out.css
"""
import re, sys

src = open(sys.argv[1]).read()

# ---------- tokenising helpers ----------
def find_block_end(s, j):
    """s[j] == '{'; return index just past the matching '}'."""
    d = 0; k = j; q = None
    while True:
        c = s[k]
        if q:
            if c == q and s[k-1] != '\\': q = None
        elif s.startswith('/*', k):
            k = s.index('*/', k) + 2; continue
        elif c in '"\'': q = c
        elif c == '{': d += 1
        elif c == '}':
            d -= 1
            if d == 0: return k + 1
        k += 1

def split_decls(body):
    out = []; cur = ''; depth = 0; q = None; k = 0
    while k < len(body):
        c = body[k]
        if q:
            cur += c
            if c == q and body[k-1] != '\\': q = None
        elif body.startswith('/*', k):
            e = body.index('*/', k) + 2; k = e; continue
        elif c in '"\'': q = c; cur += c
        elif c == '(': depth += 1; cur += c
        elif c == ')': depth -= 1; cur += c
        elif c == ';' and depth == 0: out.append(cur); cur = ''
        else: cur += c
        k += 1
    if cur.strip(): out.append(cur)
    res = []
    for d in out:
        d = d.strip()
        if not d: continue
        p, v = d.split(':', 1)
        v = v.strip(); imp = False
        m = re.search(r'\s*!\s*important\s*$', v)
        if m: imp = True; v = v[:m.start()].strip()
        res.append((p.strip().lower(), v, imp))
    return res

def parse(s):
    """Return list of nodes: ('comment', text) | ('rule', sel, decls) |
    ('at', prelude, children or raw-body, is_group)."""
    nodes = []; i = 0; n = len(s)
    while i < n:
        while i < n and s[i].isspace(): i += 1
        if i >= n: break
        if s.startswith('/*', i):
            e = s.index('*/', i) + 2; nodes.append(('comment', s[i:e])); i = e; continue
        j = i; q = None
        while True:  # find '{' or ';' for at-statements
            c = s[j]
            if q:
                if c == q: q = None
            elif c in '"\'': q = c
            elif c in '{;': break
            j += 1
        pre = s[i:j].strip()
        if s[j] == ';':
            nodes.append(('stmt', pre)); i = j + 1; continue
        e = find_block_end(s, j)
        body = s[j+1:e-1]
        if pre.startswith('@media') or pre.startswith('@supports'):
            nodes.append(('at', pre, parse(body), True))
        elif pre.startswith('@'):
            nodes.append(('at', pre, body, False))
        else:
            nodes.append(('rule', pre, split_decls(body)))
        i = e
    return nodes

INF = 10**6
def width_cond(pre):
    m = re.fullmatch(r'@media\s*\(\s*max-width\s*:\s*(\d+)px\s*\)', pre)
    if m: return (0, int(m.group(1)))
    m = re.fullmatch(r'@media\s*\(\s*min-width\s*:\s*(\d+)px\s*\)', pre)
    if m: return (int(m.group(1)), INF)
    return None

# ---------- flatten into events ----------
# Each output "slot" is a position in the original order. Rules keep their slot.
events = []      # (slot, sel, prop, val, imp, lo, hi, extra)
slots = []       # slot -> ('rule', extra, sel) | ('raw', text, extra)
def walk(nodes, lo, hi, extra):
    for nd in nodes:
        if nd[0] == 'comment':
            slots.append(('raw', nd[1], extra))
        elif nd[0] == 'stmt':
            slots.append(('raw', nd[1] + ';', extra))
        elif nd[0] == 'rule':
            slot = len(slots); slots.append(('rule', extra, nd[1]))
            sel = re.sub(r'\s+', ' ', nd[1]).strip()
            for p, v, imp in nd[2]:
                events.append((slot, sel, p, v, imp, lo, hi, extra))
        elif nd[0] == 'at' and nd[3]:
            wc = width_cond(nd[1])
            if wc:
                walk(nd[2], max(lo, wc[0]), min(hi, wc[1]), extra)
            else:
                walk(nd[2], lo, hi, extra + (nd[1],))
        else:
            slots.append(('raw', nd[1] + '{' + nd[2] + '}', extra))

walk(parse(src), 0, INF, ())

thresholds = sorted({lo for *_, lo, hi, x in [(e[5], e[6], e[7]) for e in events] if lo > 0} |
                    {hi + 1 for *_, lo, hi, x in [(e[5], e[6], e[7]) for e in events] if hi < INF})
bounds = [0] + thresholds

from collections import defaultdict
bykey = defaultdict(list)
for idx, e in enumerate(events):
    bykey[(e[1], e[2], e[7])].append(e)

# assignments: slot -> list of (minwidth, sel, prop, val, imp)
place = defaultdict(list)
unresolved = []
FAMILY = lambda p: re.sub(r'-(top|right|bottom|left|start|end|width|style|color|block|inline|x|y|areas|columns|rows)(-.*)?$', '', p)

for key, evs in bykey.items():
    sel, prop, extra = key
    prev = None; last_slot = -1
    for b in bounds:
        act = [e for e in evs if e[5] <= b <= e[6]]
        if act:
            imps = [e for e in act if e[4]]
            win = (imps or act)[-1]
            cur = (win[3], win[4])
        else:
            win = None; cur = None
        if cur == prev:
            continue
        if cur is None:
            unresolved.append((sel, prop, extra, b))
            prev = cur; continue
        # must come after every earlier-placed declaration of this key
        slot = max(win[0], last_slot)
        place[slot].append((b, sel, prop, cur[0], cur[1], extra))
        last_slot = slot
        prev = cur

# ---------- restore keys that vanish at wider widths ----------
# For a phone-only declaration R (selector S, property P) there is nothing on S
# to fall back to on wider screens: the value there came from OTHER rules T.
# Re-apply every T that sets P (or a related shorthand/longhand) at that width,
# in original order, as T:is(S) right after R. :is(S) adds S's specificity, so
# the re-applied rules beat R, keep their relative order and only touch S's
# elements. Which T can share elements with S is checked in a browser on the
# test pages, plus a static class-overlap check for elements not on them.
SH = {
 'font': ['font-style','font-variant','font-weight','font-stretch','font-size','line-height','font-family'],
 'padding': ['padding-top','padding-right','padding-bottom','padding-left'],
 'margin': ['margin-top','margin-right','margin-bottom','margin-left'],
 'background': ['background-color','background-image','background-position','background-size','background-repeat','background-attachment','background-origin','background-clip'],
 'gap': ['row-gap','column-gap'], 'grid-gap': ['row-gap','column-gap'],
 'grid-area': ['grid-row-start','grid-column-start','grid-row-end','grid-column-end'],
 'grid-row': ['grid-row-start','grid-row-end'], 'grid-column': ['grid-column-start','grid-column-end'],
 'grid-template': ['grid-template-rows','grid-template-columns','grid-template-areas'],
 'grid': ['grid-template-rows','grid-template-columns','grid-template-areas'],
 'animation': ['animation-name','animation-duration','animation-timing-function','animation-delay','animation-iteration-count','animation-direction','animation-fill-mode','animation-play-state','animation-timeline','animation-range'],
 'inset': ['top','right','bottom','left'],
 'flex': ['flex-grow','flex-shrink','flex-basis'], 'flex-flow': ['flex-direction','flex-wrap'],
 'border-radius': ['border-top-left-radius','border-top-right-radius','border-bottom-right-radius','border-bottom-left-radius'],
 'border': ['border-width','border-style','border-color','border-top','border-right','border-bottom','border-left'],
 'place-items': ['align-items','justify-items'], 'place-content': ['align-content','justify-content'], 'place-self': ['align-self','justify-self'],
 'text-decoration': ['text-decoration-line','text-decoration-color','text-decoration-style','text-decoration-thickness'],
 'overflow': ['overflow-x','overflow-y'], 'transition': ['transition-property','transition-duration','transition-timing-function','transition-delay'],
 'list-style': ['list-style-type','list-style-position','list-style-image'],
 'outline': ['outline-color','outline-style','outline-width'],
}
SH.update({'grid-column': ['grid-column-start','grid-column-end'], 'grid-row': ['grid-row-start','grid-row-end']})
def longhands(p):
    if p not in SH: return {p}
    out = set()
    for q in SH[p]: out |= longhands(q)
    return out
def related(a, b):
    return a == b or bool(longhands(a) & longhands(b))

def split_sel(sel):
    out, cur, d = [], '', 0
    for c in sel:
        if c in '([': d += 1
        elif c in ')]': d -= 1
        if c == ',' and d == 0: out.append(cur.strip()); cur = ''
        else: cur += c
    out.append(cur.strip()); return [x for x in out if x]
def pseudo_split(sel):
    m = re.search(r'(::?(before|after|placeholder|marker|-webkit-details-marker))$', sel)
    return (sel[:m.start()], m.group(1)) if m else (sel, '')

def last_classes(sel):
    comp = re.split(r'[\s>+~]+', pseudo_split(sel)[0].strip())[-1]
    return set(re.findall(r'\.([\w-]+)', comp)), re.match(r'^[a-zA-Z]+', comp)

still = []
pairs_needed = set()
plan = []   # (slot, b, extra, S, [events T])
runs = defaultdict(list)
for sel, prop, extra, b in unresolved:
    runs[(sel, prop, extra)].append(b)
for (sel, prop, extra), starts in runs.items():
    rslot = max([sl for sl, lst in place.items() for (bb, s2, p2, _v, _i, x2) in lst if s2 == sel and p2 == prop and x2 == extra])
    evs = bykey[(sel, prop, extra)]
    rimp = any(e[4] for e in evs)
    for b0 in starts:
        prev_sig = None
        for b in [x for x in bounds if x >= b0]:
            if any(e[5] <= b <= e[6] for e in evs): break
            # T from any non-width condition: hover rules matter too
            T = [e for e in events if e[5] <= b <= e[6] and related(e[2], prop) and not (e[1] == sel and e[2] == prop)
                 and all(x in e[7] for x in extra)]
            sig = tuple((e[1], e[2], e[3], e[4], e[7]) for e in T)
            if sig == prev_sig: continue
            prev_sig = sig
            plan.append((rslot, b, extra, sel, prop, T, rimp))
            for e in T:
                for t in split_sel(e[1]):
                    for s_ in split_sel(sel):
                        pairs_needed.add((t, s_))

# browser check: which (t, s) pairs share an element on the test pages
import json as _json
pairs = sorted(pairs_needed)
cand = []
for t, s_ in pairs:
    tb, tp = pseudo_split(t); sb, sp = pseudo_split(s_)
    if tp != sp: continue
    cand.append((t, s_, tb, sb))
from playwright.sync_api import sync_playwright
hit = set()
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page()
    for url in _json.load(open('/tmp/testpages.json')):
        for st in (0, 1):
            pg.goto('http://localhost:4400' + url)
            if st:
                pg.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
                b_ = pg.query_selector('.fx-vt[data-view=funds]')
                if b_: b_.click()
                # every sort/selected state the scripts can set
                pg.evaluate("document.querySelectorAll('.fx-sorth,.ret-opt').forEach(e=>e.classList.add('fx-sorth-on','ret-opt-on'))")
                b_ = pg.query_selector('.ret-head-btn')
                if b_ and b_.is_visible(): b_.click()
            res = pg.evaluate("""(c) => c.map(([tb, sb]) => { try { return !!document.querySelector(tb.replace(/:hover|:focus-visible|:focus|:active/g,'') + ':is(' + sb.replace(/:hover|:focus-visible|:focus|:active/g,'') + ')'); } catch (e) { return true; } })""", [[c[2], c[3]] for c in cand])
            for c, r in zip(cand, res):
                if r: hit.add((c[0], c[1]))
    br.close()
for t, s_, tb, sb in cand:
    tc, tt = last_classes(t); sc, stg = last_classes(s_)
    if tc & sc: hit.add((t, s_))

def boost(t, s_):
    tb, tp = pseudo_split(t); sb, sp = pseudo_split(s_)
    return f'{tb}:is({sb}){tp}'

nrules = 0
for rslot, b, extra, sel, prop, T, rimp in plan:
    # first hand the property back to the browser default, then re-apply the
    # rules that originally styled these elements at this width
    place[rslot].append((b, sel, prop, 'revert-layer', rimp, extra))
    hits = 0
    for e in T:
        sels = [boost(t, s_) for t in split_sel(e[1]) for s_ in split_sel(sel) if (t, s_) in hit]
        if not sels: continue
        place[rslot].append((b, ','.join(sels), e[2], e[3], e[4] or rimp, e[7])); nrules += 1; hits += 1
    if not hits:
        still.append((sel, prop, extra, b))
print('re-applied declarations', nrules)
still = sorted(set(still))
# ---------- emit ----------
def decl(p, v, imp):
    return f'{p}:{v}{"!important" if imp else ""}'
def wrap(text, extra, b):
    if b:
        text = f'@media(min-width:{b}px){{{text}}}'
    for x in reversed(extra):
        text = f'{x}{{{text}}}'
    return text

GROUPED = len(sys.argv) > 3 and sys.argv[3] == 'grouped'
out = []
later = defaultdict(list)   # b -> list of text, in slot order
for slot, sd in enumerate(slots):
    if sd[0] == 'raw':
        out.append(wrap(sd[1], sd[2], 0)); continue
    items = place.get(slot, [])
    groups = []
    for b, sel, p, v, imp, extra in items:
        if groups and groups[-1][0] == (b, extra, sel):
            groups[-1][1].append(decl(p, v, imp))
        else:
            groups.append(((b, extra, sel), [decl(p, v, imp)]))
    groups.sort(key=lambda g: g[0][0])
    for (b, extra, sel), ds in groups:
        if GROUPED and b:
            later[b].append(wrap(f'{sel}{{{";".join(ds)}}}', extra, 0))
        else:
            out.append(wrap(f'{sel}{{{";".join(ds)}}}', extra, b))
if GROUPED:
    for b in sorted(later):
        out.append(f'\n/* ===== FROM {b}px UP ===== */\n@media(min-width:{b}px){{\n' + '\n'.join(later[b]) + '\n}')
open(sys.argv[2], 'w').write('\n'.join(out) + '\n')
print('thresholds', thresholds)
print('events', len(events), 'keys', len(bykey), 'keys with nothing to re-apply (browser default is right)', len(still))
for u in still: print('  DEFAULT', u)

