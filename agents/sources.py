"""איסוף מקורות מגוונים: תקשורת כלכלית בישראל ובעולם, סקירות מומחים ונתוני אנליסטים.
הכול דרך RSS/ספריות סטנדרטיות, בלי תלויות נוספות. מקור שנכשל מדולג ומודפס ללוג."""
import re, urllib.request, urllib.parse, email.utils, datetime as dt, html
from html.parser import HTMLParser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "Mozilla/5.0 (stock-agents)"}
IL_SITES = "site:globes.co.il OR site:calcalist.co.il OR site:themarker.com OR site:bizportal.co.il OR site:timesofisrael.com"
EXPERT_SITES = "site:seekingalpha.com OR site:morningstar.com OR site:barrons.com OR site:fool.com OR site:investors.com OR site:marketwatch.com"
WORLD_SITES = "site:reuters.com OR site:ft.com OR site:wsj.com OR site:bloomberg.com OR site:cnbc.com OR site:economist.com"
BANKS = '"Goldman Sachs" OR "Morgan Stanley" OR JPMorgan OR Citi OR "BlackRock" OR Vanguard OR IMF'
DIRECT = [("https://www.cnbc.com/id/100003114/device/rss/rss.html", "CNBC", "news"),
          ("https://feeds.content.dowjones.io/public/rss/mw_topstories", "MarketWatch", "news")]

def gnews(q, lang="en"):
    loc = "hl=en-US&gl=US&ceid=US:en" if lang == "en" else "hl=he&gl=IL&ceid=IL:he"
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q + ' when:14d')}&{loc}"

def fetch(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
            return ET.fromstring(r.read())
    except Exception as e:
        print("מקור נכשל:", url[:90], e); return None

def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()

def parse(root, kind, default_src=None, limit=12):
    out = []
    if root is None: return out
    for it in list(root.iter("item"))[:limit]:
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src = (it.findtext("source") or default_src or "").strip()
        summary = clean_text(it.findtext("description") or "")
        if src and title.endswith(" - " + src): title = title[: -len(src) - 3].strip()
        if not src and " - " in title: title, src = title.rsplit(" - ", 1)
        try: d = email.utils.parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
        except Exception: d = ""
        if title and link:
            out.append(dict(title=title, url=link, source=src or "לא ידוע", date=d,
                            kind=kind, summary=summary, full_text="", read_status="summary_only"))
    return out

class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.in_p = False
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript"):
            self.skip += 1
        if tag == "p" and self.skip == 0: self.in_p = True
    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript") and self.skip:
            self.skip -= 1
        if tag == "p": self.in_p = False
    def handle_data(self, data):
        text = re.sub(r"\s+", " ", data).strip()
        if text and self.in_p and self.skip == 0 and len(text) > 35:
            self.parts.append(text)

def fetch_article(item):
    try:
        req = urllib.request.Request(item["url"], headers=UA)
        with urllib.request.urlopen(req, timeout=9) as response:
            raw = response.read(1_500_000)
            charset = response.headers.get_content_charset() or "utf-8"
            source = raw.decode(charset, errors="replace")
        parser = ArticleParser()
        parser.feed(source)
        body = clean_text(" ".join(parser.parts))
        if len(body) >= 350:
            item["full_text"] = body[:3200]
            item["read_status"] = "full_text"
        elif item.get("summary"):
            item["read_status"] = "summary_only"
        else:
            item["read_status"] = "title_only"
    except Exception:
        item["read_status"] = "summary_only" if item.get("summary") else "title_only"
    return item

def enrich(items, full_text_limit=8):
    # Read across expert, Israeli and international outlets instead of one source class only.
    chosen = []
    quotas = {"expert": max(1, full_text_limit // 3),
              "il": max(1, full_text_limit // 3),
              "news": max(1, full_text_limit - 2 * (full_text_limit // 3))}
    for kind in ("expert", "il", "news"):
        chosen.extend([x for x in items if x["kind"] == kind][:quotas[kind]])
    chosen = chosen[:full_text_limit]
    with ThreadPoolExecutor(min(6, max(1, len(chosen)))) as ex:
        enriched = list(ex.map(fetch_article, chosen))
    by_url = {x["url"]: x for x in enriched}
    return [by_url.get(x["url"], x) for x in items]

def run(jobs):
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda j: parse(fetch(j[0]), j[1], j[2] if len(j) > 2 else None), jobs))
    return [x for r in res for x in r]

def curate(items, cap, per_outlet=3):
    seen, cnt, out = set(), {}, []
    for x in sorted(items, key=lambda x: x["date"], reverse=True):
        k = re.sub(r"\W+", "", x["title"].lower())[:60]
        if k in seen or cnt.get(x["source"], 0) >= per_outlet: continue
        seen.add(k); cnt[x["source"]] = cnt.get(x["source"], 0) + 1; out.append(x)
    order = {"expert": 0, "il": 1, "news": 2}
    out.sort(key=lambda x: (order.get(x["kind"], 3), ""))   # יציב: מומחים, ישראל, עולם
    return out[:cap]

def collect_ticker(ticker, name):
    q = f'"{name}" OR {ticker}'
    jobs = [(gnews(q + " stock"), "news"), (gnews(f"{ticker} {WORLD_SITES}"), "news"),
            (gnews(f"{q} מניה"), "il"), (gnews(f"{ticker} {IL_SITES}", "he"), "il"),
            (gnews(f"{ticker} (analyst OR \"price target\" OR upgrade OR downgrade OR outlook) {EXPERT_SITES}"), "expert"),
            (gnews(f"{name} analyst \"price target\" ({BANKS})"), "expert")]
    return enrich(curate(run(jobs), 36), 10)

def collect_macro():
    jobs = [(gnews("global stock markets outlook"), "news"), (gnews("Federal Reserve interest rates inflation"), "news"),
            (gnews("oil gold dollar commodities markets"), "news"), (gnews("China economy trade tariffs markets"), "news"),
            (gnews("AI semiconductors energy investment trend"), "news"), (gnews("וול סטריט בורסה ריבית שוק ההון", "he"), "il"),
            (gnews(f"בנק ישראל ריבית שקל בורסה {IL_SITES}", "he"), "il"),
            (gnews(f"market outlook strategist forecast ({BANKS})"), "expert")]
    jobs += [(u, k, s) for u, s, k in DIRECT]
    return enrich(curate(run(jobs), 24), 8)

def cite(S, kinds=None):
    rows = []
    for i, item in enumerate(S, 1):
        if kinds and item["kind"] not in kinds: continue
        excerpt = item.get("full_text") or item.get("summary") or ""
        excerpt = excerpt[:420]
        status = item.get("read_status", "title_only")
        rows.append(f"[{i}] ({item['source']}, {item['date']}, {status}) {item['title']}\\nתקציר/טקסט: {excerpt}")
    return "\\n".join(rows)

def analyst_data(tk):
    out = {}
    try:
        t = tk.analyst_price_targets or {}
        out["targets"] = {k: round(float(v), 2) for k, v in t.items() if v is not None}
    except Exception: pass
    try:
        out["recs"] = tk.recommendations_summary.head(2).to_dict("records")
    except Exception: pass
    try:
        ud = tk.upgrades_downgrades; rows = []
        cutoff = dt.date.today() - dt.timedelta(days=30)
        ud = ud[ud.index.date >= cutoff].head(12)
        for i, r in ud.iterrows():
            rows.append(dict(date=str(i.date()), firm=str(r.get("Firm", "")), to=str(r.get("ToGrade", "")), frm=str(r.get("FromGrade", "")), action=str(r.get("Action", ""))))
        out["changes"] = rows
    except Exception: pass
    return out
