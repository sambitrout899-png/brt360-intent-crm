"""Build BRT 360 Bookshelf Volume 1 - Functional Guide - in the BlueRose template."""
import html, json, os, re, sys, pathlib
import pymupdf as fitz
from playwright.sync_api import sync_playwright
import md2html, gen

W = pathlib.Path(__file__).parent
E = lambda s: html.escape(str(s), quote=False)
RELEASE = "Release 2026.12"
DATE = "November 2026"
SCHEMA = "e7c9b1d3f5a8"
SNAPSHOT = "23 November 2026"

PARTS = [
    (1, "Getting Started", "What BRT 360 is, signing in, the workspace, and the two skills every user needs: running intents and working with records.",
     ["01-introducing", "02-signing-in", "03-workspace", "04-intents", "05-records"]),
    (2, "Using the Screens", "A chapter for every page in the navigation menu - and the customer portal: what it shows, every control on it, and step-by-step procedures for the work done there.",
     ["06-dashboard", "07-my-work", "08-analytics", "09-custom-records", "10-csr-desk", "11-customer-360", "12-pipeline", "13-campaigns", "14-orders-billing",
      "15-service-management", "16-field-service", "17-network-inventory", "18-mobile", "19-bulk-orders", "20-catalog", "21-audit-log", "22-architecture",
      "23-learning", "24-portal"]),
    (3, "Business Processes", "Each standard business process as a chain of steps - who does what, which records change state, and a full procedure for every step.", ["@processes"]),
    (4, "Testing Guide", "For functional, system-integration and user-acceptance testers: how to plan and run tests, the built-in test suite, ready-made scenarios with expected results, negative and control tests, and how to record evidence.",
     ["T1-planning", "T2-suite", "@scenarios", "T4-negative", "T5-evidence"]),
]
WORDS = {1: "One", 2: "Two", 3: "Three", 4: "Four"}


class Book:
    def __init__(self):
        self.html = []
        self.toc = []  # (level, anchor, label, number)
        self.chap = 0
        self.part_chapters = {}

    def chapter(self, title, intro_html, body_parts, badge="", eyebrow=None, anchor_key=None, number=None):
        """body_parts: list of ('SEC', title, html) or ('RAW', html)."""
        if number is None:
            self.chap += 1
            number = self.chap
        a = f"ch-{number}"
        sec_titles = [p[1] for p in body_parts if p[0] == "SEC"]
        topics = ""
        if len(sec_titles) > 1:
            topics = '<div class="topics"><div class="lbl">Topics in this chapter</div><ul>' + "".join(
                f"<li><span>{number}.{k}</span>{E(t)}</li>" for k, t in enumerate(sec_titles, 1)) + "</ul></div>"
        b = {"new": '<span class="badge">New in this release</span>', "upd": '<span class="badge upd">Updated</span>'}.get(badge, "")
        ey = eyebrow or f"Chapter {number}"
        self.toc.append((1, a, title, str(number), badge))
        out = [f'<section class="chapter" id="{a}"><div class="ch-head"><div class="ybar"></div><div class="ch-eyebrow">{E(ey)}{b}</div>'
               f'<h1 class="ch">{E(title)}</h1><div class="ch-rule"></div></div>{topics}']
        if intro_html:
            out.append(f'<div class="intro">{intro_html}</div>')
        k = 0
        for part in body_parts:
            if part[0] == "SEC":
                k += 1
                sa = f"{a}-s{k}"
                self.toc.append((2, sa, part[1], f"{number}.{k}", ""))
                out.append(f'<h2 id="{sa}"><span class="num">{number}.{k}</span>{E(part[1])}</h2>{part[2]}')
            else:
                out.append(part[1])
        out.append("</section>")
        self.html.append("".join(out))
        return number

    def md_chapter(self, name):
        text = (W / "src" / f"{name}.md").read_text()
        meta, body = md2html.parse_front(text)
        # split body into intro (before first ##) and sections
        pieces = re.split(r"^## (.+)$", body, flags=re.M)
        intro_md = pieces[0]
        parts = []
        if "{{LIFECYCLE}}" in body:
            pass
        for i in range(1, len(pieces), 2):
            sec_html = md2html.convert(pieces[i + 1].replace("{{LIFECYCLE}}", "@@LC@@"), None, [])
            sec_html = sec_html.replace("<p>@@LC@@</p>", gen.lifecycle_tables())
            parts.append(("SEC", pieces[i].strip(), sec_html))
        intro_html = md2html.convert(intro_md, None, []) if intro_md.strip() else ""
        self.chapter(meta["title"], intro_html, parts, badge=meta.get("badge", ""))

    def part(self, n, title, desc, entries):
        a = f"part-{n}"
        self.toc.append((0, a, f"Part {n}: {title}", "", ""))
        self.html.append(f"@@PART{n}@@")
        self.part_chapters[n] = []
        start = self.chap + 1
        for e in entries:
            before = len([t for t in self.toc if t[0] == 1])
            if e == "@processes":
                for title, intro, body, badge, key in gen.process_chapters():
                    self.chapter(title, f"<p>{intro}</p>", body, badge=badge)
            elif e == "@scenarios":
                secs = gen.scenario_chapter()
                intro = ("<p>The scenarios below are generated from the process definitions in this release. Each step is a test case: run it with the data "
                         "created in the previous step, then compare with the expected result. Record the audit entry number as evidence. Scenario IDs follow "
                         "<code>TS-&lt;process&gt;</code> and case IDs <code>TC-&lt;process&gt;-&lt;nn&gt;</code>.</p>")
                self.chapter("End-to-End Test Scenarios", intro, [("SEC", t, h) for t, h in secs], badge="upd")
            else:
                self.md_chapter(e)
        chs = [t for t in self.toc if t[0] == 1]
        self.part_chapters[n] = [(t[2], t[1], t[3]) for t in chs[start - 1:]]

    def build_html(self, pages, toc_pages_est):
        """pages: anchor -> printed page (or {})."""
        body = "".join(self.html)
        for n, title, desc, _ in PARTS:
            body = body.replace(f"@@PART{n}@@", divider(n, title, desc, self.part_chapters[n], pages))
        front = cover() + about() + toc_html(self.toc, pages)
        return f'<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="style.css"></head><body>{front}{body}{back()}</body></html>'


# ---------- special pages ----------
LOGO = "logo.png"


def ffoot(left, right):
    return f'<div class="z ffoot"><div class="l"><span class="chip"><img src="{LOGO}"></span>{left}</div><div>{right}</div></div>'


def cover():
    vols = [("Volume 1", "Functional Guide", True), ("Volume 2", "Configuration &amp; Development", False),
            ("Volume 3", "Deployment &amp; Operations", False), ("Volume 4", "Security Guide", False)]
    v = "".join(f'<div class="vol{" on" if on else ""}"><b>{a}</b>{t}</div>' for a, t, on in vols)
    return f'''<div class="full map" id="cover">
<div class="z" style="left:40pt;top:40pt"><div class="logobox"><img src="{LOGO}"></div></div>
<div class="z tag" style="right:40pt;top:50pt"><b>BRT 360</b>Intent CRM Bookshelf</div>
<div class="z" style="left:40pt;right:60pt;top:250pt">
 <div class="ybar"></div>
 <div class="eyebrow" style="margin:16pt 0 10pt">BRT 360 Bookshelf &middot; Volume 1 of 4</div>
 <h1>BRT 360 Intent CRM<br>Functional Guide</h1>
 <p class="lead" style="margin-top:16pt;max-width:440pt">Using BRT 360 Intent CRM day to day &mdash; every screen, every business process, and how to test it.</p>
</div>
<div class="z" style="left:40pt;right:40pt;top:520pt">
 <div class="card"><div class="lbl">Written for</div><div class="small">Business users &mdash; sales, presales, sales operations, order control, installation, CSR and contact centre, network operations, billing, field service, product data stewards, marketing and managers &mdash; and functional and acceptance testers.</div></div>
 <div style="display:flex;gap:8pt;margin-top:8pt">
  <div class="card t" style="flex:1"><div class="lbl">Release</div><div class="small">{RELEASE[8:]} &middot; {DATE}</div></div>
  <div class="card t" style="flex:1"><div class="lbl">Schema revision</div><div class="small">{SCHEMA}</div></div>
  <div class="card t" style="flex:1"><div class="lbl">Source snapshot</div><div class="small">{SNAPSHOT}</div></div>
 </div>
 <div class="vols" style="margin-top:26pt">{v}</div>
</div>
<div class="z ffoot"><div>BlueRose Technologies Pvt. Ltd. &middot; {DATE}</div><div>&copy; BRT 2026. Confidential. All Rights Reserved</div></div>
</div>'''


def divider(n, title, desc, chapters, pages):
    cls = "navy" if n % 2 else "blue"
    items = "".join(f'<div class="pli"><span class="n">{num}</span><span class="t">{E(t)}</span><span class="p">{pages.get(a, "")}</span></div>'
                    for t, a, num in chapters)
    one = " one" if len(chapters) <= 7 else ""
    top = 430 if len(chapters) > 7 else 450
    return f'''<div class="full {cls}{one}" id="part-{n}">
<div class="big">{n:02d}</div>
<div class="z tag" style="right:40pt;top:40pt"><b>BRT 360</b>Functional Guide</div>
<div class="z" style="left:40pt;right:60pt;top:{170 if len(chapters) > 14 else 200}pt">
 <div class="eyebrow">Part {WORDS[n]}</div>
 <div class="ybar" style="margin:12pt 0 18pt"></div>
 <h2>{E(title)}</h2>
 <p class="lead" style="margin-top:14pt;max-width:430pt;font-size:11.5pt">{E(desc)}</p>
</div>
<div class="z" style="left:40pt;right:40pt;top:{top - (60 if len(chapters) > 14 else 0)}pt">
 <div class="lbl" style="color:#7fdbe6">In this part</div>
 <div class="plist">{items}</div>
</div>
{ffoot("BlueRose Technologies &middot; BRT 360 Intent CRM &middot; Functional Guide", "")}
</div>'''


def back():
    return f'''<div class="full navy" id="back">
<div class="z" style="left:40pt;top:40pt"><div class="logobox"><img src="{LOGO}"></div></div>
<div class="z" style="left:40pt;right:60pt;top:300pt">
 <div class="ybar"></div>
 <h2 style="margin-top:20pt;font-weight:600">Let&rsquo;s put BRT 360 to work<br>for your teams.</h2>
 <p class="lead" style="margin-top:14pt;font-size:11pt;max-width:420pt">For licensing, training, implementation support or a guided walkthrough of BRT 360 Intent CRM, talk to the BlueRose team.</p>
 <div style="display:flex;gap:8pt;margin-top:26pt">
  <div class="card" style="width:190pt"><div class="lbl">Get in touch</div><div class="small">info@bluerose-tech.com</div></div>
  <div class="card t" style="width:190pt"><div class="lbl">Visit us</div><div class="small">www.bluerose-tech.com</div></div>
 </div>
 <div class="small" style="margin-top:30pt;color:rgba(255,255,255,.65)">connect@bluerose-tech.com &nbsp;&middot;&nbsp; +1 786.782.0492 &nbsp;&middot;&nbsp; LinkedIn: BRT Technologies &nbsp;&middot;&nbsp; linkedin/brtindia</div>
</div>
<div class="z ffoot"><div>BRT 360 Bookshelf &middot; Volume 1 &middot; Functional Guide &middot; {RELEASE}</div><div>&copy; BRT 2026. Confidential. All Rights Reserved</div></div>
</div>'''


def about():
    return (W / "src" / "00-about.html").read_text().replace("@@RELEASE@@", RELEASE).replace("@@DATE@@", DATE).replace("@@SCHEMA@@", SCHEMA).replace("@@SNAPSHOT@@", SNAPSHOT)


def toc_html(toc, pages):
    rows = []
    for lvl, a, label, num, badge in toc:
        pg = pages.get(a, "000")
        cls = {0: "part", 1: "ch", 2: "sec"}[lvl]
        lab = f"{num} {label}" if num and lvl else label
        nb = ' <span class="badge">New</span>' if badge == "new" and lvl == 1 else ""
        rows.append(f'<a class="row {cls}" href="#{a}"><span class="t">{E(lab)}{nb}</span><span class="dots"></span><span class="pg">{pg}</span></a>')
    return f'<section class="fm" style="break-before:page"><h1>Contents</h1><div class="toc">{"".join(rows)}</div></section>'


# ---------- render ----------
def render(html_text, out):
    (W / "book.html").write_text(html_text)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(f"file://{W}/book.html")
        pg.wait_for_timeout(1500)
        pg.pdf(path=str(out), prefer_css_page_size=True, print_background=True)
        b.close()


def anchor_pages(pdf):
    """anchor -> physical page index (0-based) via the TOC page links."""
    doc = fitz.open(pdf)
    res = {}
    for pno in range(min(14, doc.page_count)):
        for l in doc[pno].get_links():
            if l.get("kind") in (fitz.LINK_GOTO, fitz.LINK_NAMED) and l.get("nameddest"):
                pass
    # Chromium writes named destinations; resolve them all
    names = doc.resolve_names()
    for k, v in names.items():
        res[k] = v["page"]
    return res, doc.page_count


def build(final=True):
    md2html.FIG["n"] = 0
    bk = Book()
    for n, title, desc, entries in PARTS:
        bk.part(n, title, desc, entries)
    # appendices
    bk.chapter("Intent Reference", "", [("SEC", t, h) for t, h in gen.appendix_a()], eyebrow="Appendix A", number="A", badge="upd")
    g = (W / "src" / "A2-glossary.md").read_text()
    meta, body = md2html.parse_front(g)
    bk.chapter("Glossary", md2html.convert(body, None, []), [], eyebrow="Appendix B", number="B", badge="upd")
    bk.html.append("@@INDEX@@")
    bk.toc.append((1, "index", "Index", "", ""))
    # pass 1
    h = bk.build_html({}, 0).replace("@@INDEX@@", index_html({}))
    render(h, W / "out/pass1.pdf")
    ap, n = anchor_pages(W / "out/pass1.pdf")
    pages = {a: str(p) for a, p in ap.items()}  # printed page = physical index (cover is 0)
    idx = build_index(W / "out/pass1.pdf", ap)
    h = bk.build_html(pages, 0).replace("@@INDEX@@", index_html(idx))
    render(h, W / "out/pass2.pdf")
    ap2, n2 = anchor_pages(W / "out/pass2.pdf")
    moved = [a for a in ap if a in ap2 and ap[a] != ap2[a] and a != "index"]
    print("pages", n, n2, "moved anchors:", moved[:10])
    if moved:  # index length changed something earlier? rerun numbers once more
        pages = {a: str(p) for a, p in ap2.items()}
        idx = build_index(W / "out/pass2.pdf", ap2)
        h = bk.build_html(pages, 0).replace("@@INDEX@@", index_html(idx))
        render(h, W / "out/pass2.pdf")
        ap2, n2 = anchor_pages(W / "out/pass2.pdf")
    finish(W / "out/pass2.pdf", bk.toc, ap2, W / "out/BRT360_Vol1_Functional_Guide.pdf")


# ---------- index ----------
def index_terms():
    terms = set(json.loads((W / "index_terms.json").read_text()))
    for c, i in gen.I.items():
        terms.add(i["label"])
    return sorted(terms, key=str.lower)


def build_index(pdf, ap):
    doc = fitz.open(pdf)
    start = min(v for k, v in ap.items() if k.startswith("part-"))
    end = ap.get("ch-B", doc.page_count)
    texts = {p: doc[p].get_text().replace("\n", " ") for p in range(start, end + 1)}
    out = {}
    for t in index_terms():
        hits = [p for p, tx in texts.items() if t.lower() in tx.lower()]
        if hits:
            if len(hits) > 9:
                hits = hits[:9]
            out[t] = hits
    return out


def index_html(idx):
    if not idx:
        idx = {"Placeholder": [1]}
    groups = {}
    for t, pgs in idx.items():
        L = t[0].upper() if t[0].isalpha() else "#"
        groups.setdefault(L, []).append((t, pgs))
    body = []
    for L in sorted(groups):
        body.append(f'<div class="L">{L}</div>')
        for t, pgs in sorted(groups[L], key=lambda x: x[0].lower()):
            body.append(f"<p>{E(t)}, <span>{', '.join(map(str, pgs))}</span></p>")
    return f'<section class="chapter" id="index"><div class="ch-head"><div class="ybar"></div><div class="ch-eyebrow">Index</div><h1 class="ch">Index</h1><div class="ch-rule"></div></div><div class="index">{"".join(body)}</div></section>'


# ---------- stamp running header / footer, bookmarks ----------
NAVY, TEAL_D, MUTED, LINE, TEAL = (0x10/255, 0x41/255, 0x6b/255), (0x0b/255, 0x6b/255, 0x77/255), (0x6e/255, 0x84/255, 0x94/255), (0xc9/255, 0xe3/255, 0xee/255), (0x0e/255, 0xb2/255, 0xc5/255)


def finish(src, toc, ap, out):
    doc = fitz.open(src)
    N = doc.page_count
    full = {ap.get("cover", 0), N - 1} | {v for k, v in ap.items() if k.startswith("part-")}
    FR, FS = str(W / "Montserrat-Regular.ttf"), str(W / "Montserrat-SemiBold.ttf")
    fr, fs = fitz.Font(fontfile=FR), fitz.Font(fontfile=FS)
    logo = (W / "logo.png").read_bytes()
    total = N - 2
    # running chapter title per page
    ch_at = sorted((ap[a], lab) for lvl, a, lab, num, b in toc if lvl == 1 and a in ap)
    for i in range(N):
        if i in full:
            continue
        pg = doc[i]
        R = pg.rect
        x0, x1 = 54, R.width - 54
        pg.insert_font(fontname="MR", fontfile=FR)
        pg.insert_font(fontname="MS", fontfile=FS)
        x = x0
        for chh in "BRT 360 BOOKSHELF  ·  VOLUME 1":
            pg.insert_text((x, 30), chh, fontname="MS", fontsize=6.2, color=TEAL_D)
            x += fs.text_length(chh, 6.2) + 1.1
        cur = ""
        for p0, lab in ch_at:
            if p0 <= i:
                cur = lab
        rt = (cur[:70] + "…") if len(cur) > 71 else cur
        if i < ap.get("part-1", 99):
            rt = "Functional Guide  ·  " + RELEASE
        pg.insert_text((x1 - fr.text_length(rt, 6.6), 30), rt, fontname="MR", fontsize=6.6, color=MUTED)
        pg.draw_line((x0, 37), (x1, 37), color=LINE, width=0.6)
        pg.draw_rect(fitz.Rect(x0, 36.2, x0 + 26, 38), color=None, fill=TEAL, width=0)
        pg.draw_line((x0, 803), (x1, 803), color=LINE, width=0.6)
        lh = 10.5
        pg.insert_image(fitz.Rect(x0, 810, x0 + lh * 574 / 135, 810 + lh), stream=logo)
        lab = "BlueRose Technologies  ·  BRT 360 Intent CRM  ·  Functional Guide  ·  " + RELEASE
        pg.insert_text((x0 + lh * 574 / 135 + 9, 818.3), lab, fontname="MR", fontsize=6.3, color=MUTED)
        pn = f"Page {i} of {total}"
        cp = "© BRT 2026. Confidential."
        w = fs.text_length(pn, 7)
        pg.insert_text((x1 - w, 818.3), pn, fontname="MS", fontsize=7, color=NAVY)
        pg.insert_text((x1 - w - 12 - fr.text_length(cp, 6.2), 818.3), cp, fontname="MR", fontsize=6.2, color=MUTED)
    # bookmarks
    bm = [[1, "Cover", 1], [1, "About this book", ap.get("about", 1) + 1], [1, "Contents", ap.get("contents", 2) + 1]]
    for lvl, a, lab, num, b in toc:
        if a not in ap:
            continue
        title = lab if lvl == 0 else (f"{num} {lab}" if num else lab)
        L = 1 if a in ("ch-A", "ch-B", "index") else (lvl + 1 if lvl < 2 or not a.startswith(("ch-A", "ch-B")) else 2)
        bm.append([L, title, ap[a] + 1])
    # add procedure-level bookmarks (to sign in ...) under sections? keep 3 levels
    doc.set_toc(bm)
    doc.set_metadata({"title": "BRT 360 Intent CRM — Functional Guide (Volume 1)", "author": "BlueRose Technologies Pvt. Ltd.",
                      "subject": f"BRT 360 Bookshelf · Volume 1 · {RELEASE}", "creator": "BRT 360 Bookshelf", "keywords": "BRT 360, Intent CRM, functional guide"})
    doc.subset_fonts()
    doc.save(out, garbage=3, deflate=True)
    print("saved", out, N, "pages")


if __name__ == "__main__":
    build()
