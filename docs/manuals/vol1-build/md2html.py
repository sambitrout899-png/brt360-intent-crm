"""Tiny BRT Bookshelf markdown dialect -> HTML."""
import re, html
import markdown

FIG = {"n": 0}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def inline(s):
    s = re.sub(r"\{\{kbd:([^}]+)\}\}", lambda m: "+".join(f"<kbd>{html.escape(k.strip())}</kbd>" for k in m.group(1).split("+")), s)
    s = re.sub(r"\{\{say:([^}]+)\}\}", lambda m: f'<span class="say">{html.escape(m.group(1).strip())}</span>', s)
    s = re.sub(r"\{\{new\}\}", '<span class="badge">New</span>', s)
    s = re.sub(r"\{\{upd\}\}", '<span class="badge upd">Updated</span>', s)
    return s


def parse_front(text):
    meta = {}
    if text.startswith("---"):
        _, fm, text = text.split("---", 2)
        key = None
        for line in fm.strip().splitlines():
            m = re.match(r"^(\w+):\s*(.*)$", line)
            if m:
                key = m.group(1); meta[key] = m.group(2).strip()
            elif key:
                meta[key] += " " + line.strip()
    return meta, text.strip()


def convert(text, chap_no, sections_out):
    """markdown body -> html; fills sections_out with (anchor, number, title)."""
    lines = text.splitlines()
    out = []
    sec = 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("## "):
            sec += 1
            title = ln[3:].strip()
            num = f"{chap_no}.{sec}" if chap_no else ""
            a = f"s-{slug(str(chap_no))}-{sec}"
            sections_out.append((a, num, title))
            out.append(f'\n<h2 id="{a}"><span class="num">{num}</span>{inline(html.escape(title, quote=False))}</h2>\n')
        elif ln.startswith("▸ "):
            out.append(f'\n<h4 class="proc">{inline(ln[2:].strip())}</h4>\n')
        elif re.match(r"^> \[!(NOTE|TIP|CAUTION|WARNING|NEW|TESTERS)\]", ln):
            m = re.match(r"^> \[!(\w+)\]\s*(.*)$", ln)
            kind, title = m.group(1), m.group(2) or m.group(1)
            body = []
            i += 1
            while i < len(lines) and lines[i].startswith(">"):
                body.append(lines[i][1:].lstrip()); i += 1
            cls = {"NOTE": "note", "TIP": "tip", "CAUTION": "caution", "WARNING": "warning", "NEW": "new", "TESTERS": "note"}[kind]
            inner = markdown.markdown(inline("\n".join(body)), extensions=["tables"])
            out.append(f'\n<div class="callout {cls}"><div class="ct">{html.escape(title)}</div>{inner}</div>\n')
            continue
        elif re.match(r"^!\[(.*)\]\((.*)\)(\{half\})?\s*$", ln):
            m = re.match(r"^!\[(.*)\]\((.*)\)(\{half\})?\s*$", ln)
            FIG["n"] += 1
            cls = ' class="half"' if m.group(3) else ""
            out.append(f'\n<figure{cls}><img src="{m.group(2)}"><figcaption><b>Figure {FIG["n"]}.</b> {inline(m.group(1))}</figcaption></figure>\n')
        else:
            out.append(inline(ln))
        i += 1
    md = "\n".join(out)
    h = markdown.markdown(md, extensions=["tables", "md_in_html"])
    h = h.replace("<ol>", '<ol class="steps">')
    return h
