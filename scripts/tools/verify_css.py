"""Compare every computed style (elements + ::before/::after) between two
stylesheets for finder pages, across widths and interaction states.
usage: verify.py old.css new.css [widths...]"""
import json, sys
from playwright.sync_api import sync_playwright

OLD, NEW = open(sys.argv[1]).read(), open(sys.argv[2]).read()
WIDTHS = [int(x) for x in sys.argv[3:]] or [320, 360, 390, 414, 480, 481, 560, 561, 600, 601, 640, 641, 720, 721, 768, 769, 860, 861, 1023, 1024, 1280, 1440]
PAGES = json.load(open('/tmp/testpages.json'))

HASH = r"""(detail) => {
  const props = Array.from(getComputedStyle(document.body)).sort();
  const h = s => { let x = 0; for (let i = 0; i < s.length; i++) x = (x * 31 + s.charCodeAt(i)) | 0; return x; };
  const out = [];
  document.querySelectorAll('body *').forEach((e, i) => {
    for (const pseudo of [null, '::before', '::after']) {
      const c = getComputedStyle(e, pseudo);
      if (pseudo && (c.content === 'none' || c.content === 'normal')) { out.push(''); continue; }
      const vals = props.map(p => c.getPropertyValue(p));
      if (!pseudo) { const r = e.getBoundingClientRect(); vals.push([r.x, r.y, r.width, r.height].map(Math.round).join(',')); }
      if (detail && detail.includes(out.length)) out.push(JSON.stringify([e.tagName + '.' + e.className + (pseudo || ''), props.map((p, k) => p + '=' + vals[k]).concat(['box=' + vals[vals.length - 1]])]));
      else out.push(String(h(vals.join('|'))));
    }
  });
  return out;
}"""

def expand(pg, url):
    pg.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
    if url.endswith('/kiwisaver-funds/'):
        b = pg.query_selector('.fx-vt[data-view=funds]')
        if b: b.click()
    b = pg.query_selector('.ret-head-btn')
    if b and b.is_visible(): b.click()
    pg.wait_for_timeout(250)

total = 0
seen = {}
with sync_playwright() as p:
    br = p.chromium.launch()
    ctxs = {}
    for mode, css in (('old', OLD), ('new', NEW)):
        ctx = br.new_context(reduced_motion='no-preference')
        ctx.route('**/finder.css', (lambda body: (lambda r, *a: r.fulfill(body=body, content_type='text/css')))(css))
        ctxs[mode] = ctx.new_page()
    for url in PAGES:
        for state in ('default', 'expanded'):
            for w in WIDTHS:
                res = {}
                for mode, pg in ctxs.items():
                    pg.set_viewport_size({'width': w, 'height': 900})
                    pg.goto("http://localhost:4400" + url); pg.add_style_tag(content="*,*::before,*::after{transition:none!important;animation-duration:0s!important;animation-delay:0s!important}"); pg.wait_for_timeout(120)
                    if state == 'expanded': expand(pg, url)
                    res[mode] = pg.evaluate(HASH, None)
                a, b = res['old'], res['new']
                if len(a) != len(b):
                    print('LENGTH', url, state, w, len(a), len(b)); total += 1; continue
                bad = [i for i in range(len(a)) if a[i] != b[i]]
                if not bad: continue
                total += len(bad)
                print('AT', url, state, w, len(bad), flush=True)
                det = {}
                for mode, pg in ctxs.items():
                    pg.set_viewport_size({'width': w, 'height': 900})
                    pg.goto("http://localhost:4400" + url); pg.add_style_tag(content="*,*::before,*::after{transition:none!important;animation-duration:0s!important;animation-delay:0s!important}"); pg.wait_for_timeout(120)
                    if state == 'expanded': expand(pg, url)
                    det[mode] = pg.evaluate(HASH, bad[:600])
                GEO = ('block-size','height','width','inline-size','min-inline-size','min-block-size','perspective-origin','transform-origin','box','grid-template-rows','grid-template-columns','inset','top','left','bottom','right')
                for i in bad[:600]:
                    n1, v1 = json.loads(det['old'][i]); n2, v2 = json.loads(det['new'][i])
                    d = tuple(f'{x} -> {y.split("=",1)[1]}' for x, y in zip(v1, v2) if x != y and not x.split('=')[0].startswith(GEO))
                    if not d: print('   geo', n1[:50], [x for x,y in zip(v1,v2) if x!=y][-1][:80], '->', [y for x,y in zip(v1,v2) if x!=y][-1][-40:])
                    if d:
                        k = (n1[:60], d)
                        seen.setdefault(k, []).append(f'{url.split("/")[-2] or "index"} {state} {w}')
    br.close()
for (n, d), where in seen.items():
    print(n, '|', '; '.join(d)[:300], '|', len(where), where[:3])
print('TOTAL differing boxes', total)
