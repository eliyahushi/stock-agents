"""סוכני ההשקעות: סריקת שוק יומית + ניתוח מעמיק של מניה, וכתיבה ל-Firestore.
שימוש:  python agents/run.py --scan   |   python agents/run.py --ticker NVDA"""
import os, re, json, argparse, datetime as dt
import time, urllib.request, urllib.error
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd, yfinance as yf
import firebase_admin
from firebase_admin import credentials, firestore
from sources import collect_ticker, collect_macro, analyst_data, cite

MODEL = os.getenv("MODEL", "claude-sonnet-4-6")
ROUNDS = int(os.getenv("DEBATE_ROUNDS", "1"))      # סבבי ויכוח שור/דוב
DEPTH = int(os.getenv("SCAN_DEPTH", "3"))          # כמה מועמדים עוברים חקירה מלאה בסריקה

UNIVERSE = """SPY QQQ IWM DIA VTI VXUS EEM EFA XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE XLC SMH SOXX IGV ARKK
ITA ICLN TAN URA COPX GDX GLD SLV TLT IBIT BOTZ CIBR LIT INDA EWZ EWJ EIS
NVDA AMD AVGO TSM MSFT GOOGL AMZN META AAPL TSLA NFLX CRM ADBE ORCL PLTR SNOW CRWD PANW NOW SHOP UBER
LLY NVO ISRG VRTX REGN JPM V MA GS COST WMT HD CAT DE GE ETN VRT LMT RTX NEE CEG VST FCX XOM CVX
TEVA CHKP NICE WIX MNDY CYBR ESLT.TA""".split()
MACRO = {"VIX": "^VIX", "תשואת 10Y": "^TNX", "דולר": "DX-Y.NYB", "זהב": "GC=F", "נפט": "CL=F", "S&P500": "SPY", "נאסדק": "QQQ", "אג\"ח ארוכות": "TLT"}

# ---------- נתונים ----------
def rsi(c, n=14):
    d = c.diff(); up = d.clip(lower=0).rolling(n).mean(); dn = (-d.clip(upper=0)).rolling(n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))

def tech(df, spy=None):
    c, v = df["Close"], df["Volume"]
    ma20, sd = c.rolling(20).mean(), c.rolling(20).std()
    bbw = (4 * sd / ma20).dropna()
    macd = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    tr = pd.concat([df.High - df.Low, (df.High - c.shift()).abs(), (df.Low - c.shift()).abs()], axis=1).max(axis=1)
    out = dict(price=float(c.iloc[-1]), rsi=float(rsi(c).iloc[-1]), macd_hist=float((macd - macd.ewm(span=9).mean()).iloc[-1]),
               sma50=float(c.rolling(50).mean().iloc[-1]), sma200=float(c.rolling(200).mean().iloc[-1]) if len(c) >= 200 else None,
               hi52=float(c.tail(252).max()), lo52=float(c.tail(252).min()), atr=float(tr.rolling(14).mean().iloc[-1]),
               squeeze_pctile=float((bbw.tail(120) < bbw.iloc[-1]).mean() * 100),
               vol_ratio=float(v.tail(20).mean() / max(v.tail(60).mean(), 1)), ret10=float(c.iloc[-1] / c.iloc[-11] - 1) * 100,
               ret63=float(c.iloc[-1] / c.iloc[-64] - 1) * 100 if len(c) > 64 else 0)
    if spy is not None and len(spy) > 64: out["rs63"] = out["ret63"] - float(spy.iloc[-1] / spy.iloc[-64] - 1) * 100
    return out

def breakout_score(t):
    s = 0
    s += 2 if t["squeeze_pctile"] < 20 else 0
    d = 1 - t["price"] / t["hi52"]; s += 2 if d < .05 else 1 if d < .12 else 0
    s += 1.5 if t["vol_ratio"] > 1.2 else 0
    s += 1.5 if t.get("rs63", 0) > 0 else 0
    if t["sma200"]: s += 1.5 if t["price"] > t["sma50"] > t["sma200"] else .5 if t["price"] > t["sma50"] else 0
    s += 1 if 50 <= t["rsi"] <= 68 else -1.5 if t["rsi"] > 75 else 0
    s -= 1 if t["ret10"] > 12 else 0
    return round(s, 1)

def prescreen():
    data = yf.download(UNIVERSE, period="1y", group_by="ticker", progress=False, auto_adjust=True)
    spy = data["SPY"]["Close"].dropna(); rows = []
    for t in UNIVERSE:
        try:
            df = data[t].dropna()
            if len(df) < 120: continue
            x = tech(df, spy); rows.append(dict(ticker=t, score=breakout_score(x), price=x["price"]))
        except Exception: pass
    return sorted(rows, key=lambda r: -r["score"])

def headlines(tk, n=10):
    out = []
    for it in (tk.news or [])[:n]:
        c = it.get("content", it); t = c.get("title"); s = c.get("summary", "")
        if t: out.append(f"{t} - {s[:160]}")
    return out

def financial_snapshot(tk):
    """Best-effort quarterly statements; missing rows are omitted rather than estimated."""
    specs = {
        "income": ("quarterly_financials", ["Total Revenue", "Gross Profit", "Operating Income", "Net Income", "Diluted EPS"]),
        "balance": ("quarterly_balance_sheet", ["Total Assets", "Total Debt", "Cash And Cash Equivalents", "Stockholders Equity"]),
        "cashflow": ("quarterly_cashflow", ["Operating Cash Flow", "Free Cash Flow", "Capital Expenditure"]),
    }
    out = {}
    for label, (attr, rows) in specs.items():
        try:
            frame = getattr(tk, attr)
            if frame is None or frame.empty: continue
            section = {}
            for row in rows:
                if row not in frame.index: continue
                values = []
                for col in list(frame.columns)[:4]:
                    value = frame.loc[row, col]
                    if pd.isna(value): continue
                    try: period = col.date().isoformat()
                    except Exception: period = str(col)
                    values.append({"period": period, "value": float(value)})
                if values: section[row] = values
            if section: out[label] = section
        except Exception as e:
            print("דוחות כספיים לא זמינים:", label, e)
    return out

def etf_snapshot(tk):
    """Best-effort ETF holdings, sector and asset allocation from yfinance."""
    out = {}
    try:
        fd = tk.funds_data
        try:
            holdings = fd.top_holdings
            if holdings is not None and not holdings.empty:
                out["top_holdings"] = json.loads(holdings.head(10).reset_index().to_json(orient="records"))
        except Exception: pass
        try:
            sectors = fd.sector_weightings
            if sectors: out["sector_weightings"] = sectors
        except Exception: pass
        try:
            assets = fd.asset_classes
            if assets: out["asset_classes"] = assets
        except Exception: pass
        try:
            overview = fd.fund_overview
            if overview: out["fund_overview"] = overview
        except Exception: pass
    except Exception as e:
        print("נתוני הרכב קרן לא זמינים:", e)
    return out

def gather(ticker):
    tk = yf.Ticker(ticker); df = tk.history(period="1y", auto_adjust=True).dropna()
    market_data_date = df.index[-1].date() if not df.empty else None
    today = dt.datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    data_age_days = (today - market_data_date).days if market_data_date else None
    data_fresh = data_age_days is not None and 0 <= data_age_days <= 7
    spy = yf.Ticker("SPY").history(period="1y", auto_adjust=True)["Close"]
    info = tk.info or {}; keys = ["longName", "quoteType", "currency", "sector", "industry", "marketCap", "trailingPE", "forwardPE", "pegRatio", "profitMargins",
            "revenueGrowth", "earningsGrowth", "debtToEquity", "returnOnEquity", "freeCashflow", "targetMeanPrice", "recommendationKey", "category", "expenseRatio"]
    facts = {k: info.get(k) for k in keys if info.get(k) is not None}
    candles = [[int(i.timestamp()), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2)] for i, r in df.tail(90).iterrows()]
    return dict(name=facts.get("longName", ticker), facts=facts, financials=financial_snapshot(tk), etf_details=etf_snapshot(tk) if facts.get("quoteType") == "ETF" else {}, tech=tech(df, spy), market_data_date=market_data_date.isoformat() if market_data_date else None, data_age_days=data_age_days, data_fresh=data_fresh, sources=collect_ticker(ticker, facts.get("longName", ticker)), analysts=analyst_data(tk), candles=candles)

def macro_snapshot():
    rows = {}
    for k, s in MACRO.items():
        try:
            c = yf.Ticker(s).history(period="3mo")["Close"].dropna()
            rows[k] = dict(last=round(float(c.iloc[-1]), 2), m1=round((c.iloc[-1] / c.iloc[-22] - 1) * 100, 1), m3=round((c.iloc[-1] / c.iloc[0] - 1) * 100, 1))
        except Exception: pass
    return rows, collect_macro()

# ---------- סוכנים ----------
# ---------- מנוע השפה: Gemini (חינמי) כברירת מחדל, Claude אופציונלי ----------
PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
GKEY = os.getenv("GEMINI_API_KEY", "")
GDELAY = float(os.getenv("GEMINI_DELAY", "6"))     # השהיה בין קריאות, כדי לא לחצות את מגבלת הדקה בחבילה החינמית
GAPI = "https://generativelanguage.googleapis.com/v1beta"
_models, _claude = [], None

def _gpost(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json", "x-goog-api-key": GKEY})
    with urllib.request.urlopen(req, timeout=120) as r: return json.load(r)

def _pick_models():
    if os.getenv("GEMINI_MODEL"): return [os.getenv("GEMINI_MODEL")]
    bad = ("image", "tts", "live", "audio", "exp", "preview", "vision", "robotics", "computer", "embedding", "learnlm", "gemma")
    ok = [m["name"].split("/")[-1] for m in _gpost(f"{GAPI}/models?pageSize=200")["models"] if "generateContent" in m.get("supportedGenerationMethods", [])]
    ok = sorted([n for n in ok if "flash" in n and not any(b in n for b in bad)], reverse=True)   # הגרסה הגבוהה ראשונה
    ok.sort(key=lambda n: "lite" not in n)                                                         # ו-lite קודם: מגבלות נדיבות יותר
    if not ok: raise RuntimeError("לא נמצא מודל Flash זמין. הגדירו GEMINI_MODEL ידנית.")
    return ok

def llm_call(system, user, tokens):
    global _models, _claude
    if PROVIDER == "anthropic":
        import anthropic
        _claude = _claude or anthropic.Anthropic()
        r = _claude.messages.create(model=MODEL, max_tokens=tokens, system=system, messages=[{"role": "user", "content": user}])
        return r.content[0].text.strip()
    if not GKEY: raise RuntimeError("חסר GEMINI_API_KEY")
    if not _models: _models = _pick_models(); print("Gemini models:", _models[:3])
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": tokens * 4, "temperature": 0.4}}
    for attempt in range(8):
        time.sleep(GDELAY)
        try:
            parts = _gpost(f"{GAPI}/models/{_models[0]}:generateContent", body)["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        except urllib.error.HTTPError as e:
            if e.code == 404 and len(_models) > 1: _models.pop(0); continue
            if e.code in (429, 500, 503): time.sleep(15 * (attempt + 1)); continue
            raise RuntimeError(f"Gemini error {e.code}: {e.read()[:300]}")
        except (KeyError, IndexError):
            time.sleep(5)
    raise RuntimeError("Gemini: אין תשובה אחרי כמה ניסיונות (ייתכן שמכסת היום נגמרה)")

def ask(system, user, tokens=700):
    return llm_call(system + " ענה בעברית, תמציתי וקונקרטי (עד 110 מילים), בלי הקדמות. כל טענה עובדתית נתמכת במקור: ציין את מספרו בסוגריים מרובעים, למשל [3]. אל תמציא מקורות או נתונים. אם מקורות סותרים, ציין זאת במפורש. אם חסר מידע, אמור זאת. העדף מקורות מוסדיים ועדכניים.", user, tokens)

def pjson(t):
    m = re.search(r"\{.*\}", t, re.S)
    try: return json.loads(m.group(0))
    except Exception: return None

def macro_agent(snap, news):
    txt = ask("אתה אסטרטג מאקרו עולמי. זהה מגמות וזרמי כסף גלובליים (ריביות, דולר, סחורות, סקטורים נכנסים/יוצאים) והשלכותיהם על השקעות.",
              f"נתוני שוק (שינוי חודש/3 חודשים באחוזים):\n{json.dumps(snap, ensure_ascii=False)}\nמקורות:\n" + cite(news))
    return txt

def analyze(ticker, macro_txt, macro_src, extra=""):
    g = gather(ticker); T = []; price = g["tech"]["price"]; S = macro_src + g["sources"]
    def say(role, phase, text): T.append(dict(role=role, phase=phase, text=text)); return text
    say("macro", 0, macro_txt)
    ctx = f"מניה/קרן: {ticker} ({g['name']}), מחיר {price:.2f}. {extra}"
    say("fundamentals", 0, ask("אתה אנליסט דוחות וחברה. בחן שווי, צמיחה, רווחיות, חוב ואיכות. עבור קרנות סל בחן הרכב, עלות וחשיפה.", ctx + "\n" + json.dumps({"company_metrics": g["facts"], "quarterly_statements": g["financials"], "etf_holdings_and_exposure": g["etf_details"], "analyst_data": g["analysts"]}, ensure_ascii=False, default=str)))
    say("sentiment", 0, ask("אתה אנליסט סנטימנט. הערך את מצב הרוח סביב הנכס מתוך הכותרות והמומנטום, וציין אם הציבור כבר 'נדבק' (מאוחר) או עדיין לא שם לב (מוקדם).", ctx + "\n" + cite(S) + f"\nמומנטום: {g['tech']['ret10']:.1f}% ב-10 ימים"))
    say("news", 0, ask("אתה אנליסט חדשות. מצא קטליזטורים (דוחות, מוצרים, רגולציה, מגמות עולמיות) והסבר איך האירועים והשינויים בעולם משפיעים על הנכס.", ctx + "\nמאקרו: " + macro_txt + "\nמקורות:\n" + cite(S)))
    say("experts", 0, ask("אתה סוקר מומחים. סכם מה אומרים אנליסטים ומוסדות מובילים בעולם: המלצות, מחירי יעד, שדרוגים והורדות. הצג גם את המחלוקות בין המומחים, ואל תציג דעה אחת כקונצנזוס.", ctx + "\nנתוני אנליסטים: " + json.dumps(g["analysts"], ensure_ascii=False) + "\nסקירות:\n" + cite(S, {"expert"})))
    say("technical", 0, ask("אתה אנליסט גרפים. נתח מגמה, RSI, MACD, ממוצעים, התכווצות תנודתיות (squeeze), נפחים וחוזק יחסי. קבע אם התבנית מוקדמת, בנייה, או מאוחרת מדי, וציין רמות תמיכה והתנגדות.", ctx + "\n" + json.dumps(g["tech"], ensure_ascii=False)))
    base = "\n".join(f"[{t['role']}] {t['text']}" for t in T)
    hist = ""
    for r in range(1, ROUNDS + 1):
        b = say("bull", 1, ask("אתה שור: מציג את הטיעון החזק ביותר לקנייה ומפרק את טיעוני הדוב. סבב %d מתוך %d." % (r, ROUNDS), base + hist)); hist += f"\n[שור] {b}"
        d = say("bear", 1, ask("אתה דוב: מציג את הסיכונים והטיעון החזק ביותר נגד, ומפרק את טיעוני השור. סבב %d מתוך %d." % (r, ROUNDS), base + hist)); hist += f"\n[דוב] {d}"
    tr = say("trader", 2, ask("אתה סוחר. הצע תוכנית עסקה: קנייה/החזקה/הימנעות, מחיר כניסה ויציאה לטווח קצר (שבועות) ולטווח ארוך (שנים), ורמת סטופ.", base + hist + f"\nATR={g['tech']['atr']:.2f}, שיא 52ש={g['tech']['hi52']:.2f}"))
    rk = ""
    for k, who in [("risk_aggr", "אגרסיבי"), ("risk_neutral", "מאוזן"), ("risk_cons", "שמרני")]:
        rk += f"\n[{who}] " + say(k, 2, ask(f"אתה מנהל סיכונים {who}. בחן את תוכנית הסוחר: גודל פוזיציה, סטופ, תרחישי קיצון, ותאם אותה לסגנון שלך.", base + hist + "\nתוכנית הסוחר: " + tr))
    schema = '{"rating":1-10,"action":"קנייה|החזקה|הימנעות","confidence":0-100,"stage":"early|building|extended","horizon_fit":"short|long|both","thesis":"משפט אחד","short":{"entry":0,"exit":0,"stop":0},"long":{"entry":0,"exit":0,"stop":0},"why":["..."],"risks":["..."],"approved":true}'
    out = ask("אתה מנהל התיק. החלטה סופית: אשר או פסול. stage=early רק אם הנכס עוד לא פרץ ויש סימני התכווצות/צבירה. מחירים חייבים להיות ריאליים ביחס למחיר הנוכחי.",
              base + hist + "\nסוחר: " + tr + rk + f"\nמחיר נוכחי {price:.2f}. החזר JSON בלבד בסכמה: {schema}", 900)
    res = pjson(out) or dict(rating=5, action="החזקה", approved=False, thesis=out[:200])
    if not g["data_fresh"] and res.get("action") == "קנייה":
        res["action"] = "הימנעות"
        res["approved"] = False
        res["thesis"] = "המלצת קנייה נחסמה: נתוני הגרף האחרונים ישנים או חסרים. יש להריץ ניתוח מחדש לאחר זמינות נתונים עדכניים."
    say("manager", 2, f"{'מאושר' if res.get('approved') else 'נפסל'}: {res.get('thesis','')}")
    return dict(ticker=ticker, name=g["name"], price=price, currency=g["facts"].get("currency", ""), facts=g["facts"], financials=g["financials"], etfDetails=g["etf_details"], tech=g["tech"], candles=g["candles"], transcript=T, result=res, sources=S, analysts=g["analysts"], dataFreshness={"marketDataDate": g["market_data_date"], "ageDays": g["data_age_days"], "fresh": g["data_fresh"], "maxAgeDays": 7}, asOf=dt.datetime.now(dt.timezone.utc).isoformat())

# ---------- שמירה ----------
def fs():
    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])))
    return firestore.client()

def save(db, a, date):
    # Stable latest record for the live UI + immutable record for every execution.
    aid = f"{date}_{a['ticker'].replace('.', '-')}"
    payload = {**a, "id": aid, "date": date, "createdAt": firestore.SERVER_TIMESTAMP}
    db.collection("analyses").document(aid).set(payload)
    db.collection("analysis_history").document().set(payload)
    return aid

def pick(a, aid):
    r = a["result"]
    return dict(ticker=a["ticker"], name=a["name"], price=a["price"], currency=a.get("currency", ""), analysisId=aid, **{k: r.get(k) for k in ["rating", "action", "confidence", "stage", "horizon_fit", "thesis", "short", "long", "approved"]})

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--scan", action="store_true"); ap.add_argument("--ticker")
    a = ap.parse_args()
    db = fs()
    date = dt.datetime.now(ZoneInfo("Asia/Jerusalem")).date().isoformat()
    started = time.monotonic()
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + __import__("uuid").uuid4().hex[:8]
    run_ref = db.collection("research_runs").document(run_id)
    mode = "ticker" if a.ticker else "scan"
    ticker = a.ticker.upper().strip() if a.ticker else None
    run_ref.set({"runId": run_id, "date": date, "mode": mode, "ticker": ticker,
                 "status": "running", "startedAt": firestore.SERVER_TIMESTAMP,
                 "attempted": 0, "succeeded": 0, "failed": 0, "failures": []})

    def finish(status, **extra):
        duration = round(time.monotonic() - started, 1)
        run_ref.set({"status": status, "completedAt": firestore.SERVER_TIMESTAMP,
                     "durationSeconds": duration, **extra}, merge=True)
        return duration

    try:
        snap, msrc = macro_snapshot()
        mtxt = macro_agent(snap, msrc)
        if ticker:
            if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=-]{0,14}", ticker):
                raise SystemExit("סימול לא תקין. השתמשו באותיות, ספרות, נקודה או מקף (עד 15 תווים).")
            run_ref.set({"attempted": 1}, merge=True)
            x = analyze(ticker, mtxt, msrc)
            aid = save(db, x, date)
            duration = finish("success", attempted=1, succeeded=1, failed=0, analysisId=aid)
            print(f"Ticker analysis completed: {ticker} in {duration}s")
            return

        ranked = prescreen()
        top = ranked[:DEPTH]
        picks, failures = [], []
        run_ref.set({"universeSize": len(UNIVERSE), "attempted": len(top),
                     "prescreened": len(ranked)}, merge=True)
        for candidate in top:
            symbol = candidate["ticker"]
            try:
                x = analyze(symbol, mtxt, msrc, f"ציון סריקה מקדימה לפני-פריצה: {candidate['score']}/10.")
                picks.append(pick(x, save(db, x, date)))
                run_ref.set({"succeeded": len(picks)}, merge=True)
            except Exception as e:
                message = str(e)[:500]
                failures.append({"ticker": symbol, "error": message})
                print("skip", symbol, message)
                run_ref.set({"failed": len(failures), "failures": failures}, merge=True)

        picks.sort(key=lambda p: -(p.get("rating") or 0))
        status = "success" if not failures else ("partial" if picks else "failed")
        duration = round(time.monotonic() - started, 1)
        watchlist = ranked[DEPTH:DEPTH + 10]
        db.collection("scans").document(date).set(dict(
            date=date, runId=run_id, status=status, attempted=len(top),
            succeeded=len(picks), failed=len(failures), failures=failures,
            durationSeconds=duration, createdAt=firestore.SERVER_TIMESTAMP,
            macro=mtxt, macroData=snap, macroSources=msrc, picks=picks,
            watchlist=watchlist, universeSize=len(UNIVERSE)))
        finish(status, attempted=len(top), succeeded=len(picks), failed=len(failures),
               failures=failures, picksCount=len(picks), watchlistCount=len(watchlist),
               universeSize=len(UNIVERSE), durationSeconds=duration)
        print(f"Market scan {status}: {len(picks)}/{len(top)} analyses completed in {duration}s")
        if status == "failed":
            raise RuntimeError("כל ניתוחי המניות בסריקה נכשלו.")
    except BaseException as e:
        finish("failed", error=str(e)[:1000])
        raise

if __name__ == "__main__": main()
