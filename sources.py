"""איסוף מקורות מגוונים: תקשורת כלכלית בישראל ובעולם, סקירות מומחים ונתוני אנליסטים.
הכול דרך RSS/ספריות סטנדרטיות, בלי תלויות נוספות. מקור שנכשל מדולג ומודפס ללוג."""
import re, urllib.request, urllib.parse, email.utils, datetime as dt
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

def parse(root, kind, default_src=None, limit=12):
    out = []
    if root is None: return out
    for it in list(root.iter("item"))[:limit]:
        title = (it.findtext("title") or "").strip(); link = (it.findtext("link") or "").strip()
        src = (it.findtext("source") or default_src or "").strip()
        if src and title.endswith(" - " + src): title = title[: -len(src) - 3].strip()
        if not src and " - " in title: title, src = title.rsplit(" - ", 1)
        try: d = email.utils.parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
        except Exception: d = ""
        if title and link: out.append(dict(title=title, url=link, source=src or "לא ידוע", date=d, kind=kind))
    return out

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
    return curate(run(jobs), 36)

def collect_macro():
    jobs = [(gnews("global stock markets outlook"), "news"), (gnews("Federal Reserve interest rates inflation"), "news"),
            (gnews("oil gold dollar commodities markets"), "news"), (gnews("China economy trade tariffs markets"), "news"),
            (gnews("AI semiconductors energy investment trend"), "news"), (gnews("וול סטריט בורסה ריבית שוק ההון", "he"), "il"),
            (gnews(f"בנק ישראל ריבית שקל בורסה {IL_SITES}", "he"), "il"),
            (gnews(f"market outlook strategist forecast ({BANKS})"), "expert")]
    jobs += [(u, k, s) for u, s, k in DIRECT]
    return curate(run(jobs), 24)

def cite(S, kinds=None):
    return "\n".join(f"[{i}] ({s['source']}, {s['date']}) {s['title']}" for i, s in enumerate(S, 1) if not kinds or s["kind"] in kinds)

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
        ud = tk.upgrades_downgrades.head(8); rows = []
        for i, r in ud.iterrows():
            rows.append(dict(date=str(i.date()), firm=str(r.get("Firm", "")), to=str(r.get("ToGrade", "")), frm=str(r.get("FromGrade", "")), action=str(r.get("Action", ""))))
        out["changes"] = rows
    except Exception: pass
    return out
