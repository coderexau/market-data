"""Market data robot for Rex's Market Watch.
Downloads every figure straight from its source with code (no copying by hand or by AI),
checks it, and saves one JSON file per series in data/: {"k","d":[dates],"v":[values],"src","fetched"}.
data/manifest.json lists each series with its latest date, row count and any problem."""
import csv, io, json, os, re, sys, time, datetime as dt
import requests

OUT = "data"; os.makedirs(OUT, exist_ok=True)
NOW = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
H = {"User-Agent": "Mozilla/5.0 (market-data robot; personal use)"}
MAN = {"updated": NOW, "series": {}}

FRED = ["DFEDTARU","IRLTLT01AUM156N","DGS2","DGS10","DGS30","DFII10","T10YIE","T10Y2Y","T10Y3M","BAMLH0A0HYM2",
        "BAMLC0A0CM","VIXCLS","NFCI","SP500","NIKKEI225","DEXUSAL","DTWEXBGS","DCOILBRENTEU","PIORECRUSDM",
        "CPIAUCSL","CPILFESL","PAYEMS","UNRATE","SAHMREALTIME","ICSA","LRUNTTTTAUM156S"]
YAHOO = {"AXJO":"^AXJO","GSPC":"^GSPC","N225":"^N225","HSI":"^HSI","SSEC":"000001.SS","GOLD":"GC=F","BRENT":"BZ=F","COPPER":"HG=F"}
STOOQ = {"^AXJO":"^aor","^GSPC":"^spx","^N225":"^nkx","^HSI":"^hsi"}   # backup source for indices
WATCH = [l.strip() for l in open("watchlist.txt") if l.strip() and not l.startswith("#")] if os.path.exists("watchlist.txt") else []
LIMITS = {"DGS10":(0,20),"VIXCLS":(5,100),"GSPC":(1000,20000),"AXJO":(2000,20000),"BAMLH0A0HYM2":(1,25),"UNRATE":(2,25)}

def save(k, rows, src, start="1990-01-01"):
    rows = sorted((d, v) for d, v in rows.items() if d >= start and v is not None)
    prob = []
    if not rows: prob.append("no data")
    else:
        lo, hi = LIMITS.get(k, (None, None))
        if lo is not None and any(not (lo <= v <= hi) for _, v in rows[-20:]): prob.append("value outside normal range")
    json.dump({"k": k, "d": [d for d, _ in rows], "v": [v for _, v in rows], "src": src, "fetched": NOW},
              open(f"{OUT}/{k}.json", "w"), separators=(",", ":"))
    MAN["series"][k] = {"last": rows[-1][0] if rows else None, "rows": len(rows), "src": src, "problem": "; ".join(prob)}

def get(url, tries=5, timeout=60):
    err = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=H, timeout=timeout)
            if r.ok and r.content: return r
            err = "HTTP %s" % r.status_code
        except Exception as e:
            err = type(e).__name__
        time.sleep(5 * (i + 1))   # wait longer each time: 5, 10, 15, 20, 25 seconds
    raise RuntimeError("download failed (%s): %s" % (err, url.split("api_key=")[0]))

def step(name, fn):
    try: fn()
    except Exception as e:
        MAN["series"].setdefault(name, {})["problem"] = (type(e).__name__ + ": " + str(e))[:200]
        print("FAILED", name, e, file=sys.stderr)

# FRED: official US data, full history as CSV
FRED_KEY = os.environ.get("FRED_API_KEY", "").strip()
def fred(sid):
    rows = {}
    if FRED_KEY:   # official FRED data service with a free key: stable, made for programs
        r = get("https://api.stlouisfed.org/fred/series/observations?series_id=%s&file_type=json&observation_start=2000-01-01&api_key=%s" % (sid, FRED_KEY))
        for o in r.json().get("observations", []):
            try: rows[o["date"]] = float(o["value"])
            except ValueError: pass
    else:          # no key: old graph download, slow and sometimes refused
        r = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=2000-01-01")
        for row in csv.reader(io.StringIO(r.text)):
            if len(row) == 2 and re.match(r"\d{4}-\d{2}-\d{2}", row[0]):
                try: rows[row[0]] = float(row[1])
                except ValueError: pass
    save(sid, rows, f"https://fred.stlouisfed.org/series/{sid}", "2000-01-01")
for s in FRED:
    step(s, lambda s=s: fred(s)); time.sleep(1)   # one request a second, so FRED does not throttle us

# Yahoo Finance daily closes, with Stooq as backup for indices
import yfinance as yf
def yahoo(k, sym, src_k=None):
    df = yf.download(sym, period="10y", interval="1d", auto_adjust=False, progress=False, threads=False)
    rows = {}
    if df is not None and len(df):
        col = df["Close"]
        if hasattr(col, "columns"): col = col.iloc[:, 0]
        rows = {d.strftime("%Y-%m-%d"): round(float(v), 4) for d, v in col.dropna().items()}
    src = f"https://finance.yahoo.com/quote/{sym}/history/"
    last = max(rows) if rows else ""
    if sym in STOOQ and (not rows or (dt.date.today() - dt.date.fromisoformat(last)).days > 5):
        r = get(f"https://stooq.com/q/d/l/?s={STOOQ[sym]}&i=d")
        for row in csv.DictReader(io.StringIO(r.text)):
            try: rows[row["Date"]] = float(row["Close"])
            except (KeyError, ValueError): pass
        src = f"https://stooq.com/q/?s={STOOQ[sym]}"
    save(src_k or k, rows, src, "2016-01-01")
for k, sym in YAHOO.items(): step(k, lambda k=k, sym=sym: yahoo(k, sym))
for sym in WATCH:
    k = "s_" + re.sub(r"[^A-Za-z0-9]", "_", sym)
    step(k, lambda k=k, sym=sym: yahoo(k, sym))

# RBA: cash rate target, AUD 4pm rate, Australian 10 year bond yield (official CSV tables)
def rba(table, match, k, src):
    r = get(f"https://www.rba.gov.au/statistics/tables/csv/{table}-data.csv")
    text = r.content.decode("utf-8-sig", errors="replace")
    rdr = [[c.strip().lstrip("\ufeff") for c in row] for row in csv.reader(text.splitlines())]
    head = next((row for row in rdr if row and row[0].lower() == "title"), None)
    if head is None:
        print("RBA layout", table, rdr[:12], file=sys.stderr); raise RuntimeError("no Title row in " + table)
    col = next((i for i, t in enumerate(head) if i and re.search(match, t, re.I)), None)
    if col is None:
        print("RBA titles", table, head, file=sys.stderr); raise RuntimeError("column not found in " + table)
    rows = {}
    for row in rdr:
        if not row or len(row) <= col or not row[col]: continue
        for fmt in ("%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"):
            try: d = dt.datetime.strptime(row[0], fmt).date().isoformat(); break
            except ValueError: d = None
        if d:
            try: rows[d] = float(row[col])
            except ValueError: pass
    if not rows: print("RBA rows", table, rdr[:15], file=sys.stderr)
    save(k, rows, src, "2000-01-01")
step("RBA", lambda: rba("f1", r"cash rate target", "RBA", "https://www.rba.gov.au/statistics/cash-rate/"))
step("AUD", lambda: rba("f11.1", r"A\$1=USD|AUD/USD", "AUD", "https://www.rba.gov.au/statistics/frequency/exchange-rates.html"))
step("AU10", lambda: rba("f2", r"10 ?years?", "AU10", "https://www.rba.gov.au/statistics/tables/#interest-rates"))

# Shiller monthly S&P 500: trailing PE and CAPE
def shiller():
    r = get("https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv")
    pe, cape, lastE = {}, {}, None
    for row in csv.DictReader(io.StringIO(r.text)):
        d = row["Date"][:10]
        if row.get("Earnings"): lastE = float(row["Earnings"])
        if d < "1950-01-01": continue
        px = float(row["SP500"])
        if lastE: pe[d] = round(px / lastE, 2)
        if row.get("PE10"): cape[d] = round(float(row["PE10"]), 2)
    save("SPPE", pe, "http://www.econ.yale.edu/~shiller/data.htm", "1950-01-01")
    save("SPCAPE", cape, "http://www.econ.yale.edu/~shiller/data.htm", "1950-01-01")
step("SPPE", shiller)

# WorldPERatio: current PE with 5, 10 and 20 year average and spread (Australia via EWA, US via SPY)
def wpr(k, path):
    t = re.sub(r"<[^>]+>", " ", get(f"https://worldperatio.com/{path}/").text)
    t = re.sub(r"\s+", " ", t)
    m = re.search(r"P/E Ratio[^0-9]{0,40}(\d+\.\d+)", t)
    stats = {}
    for w in ("1", "5", "10", "20"):
        mm = re.search(w + r"Y[^0-9]{0,80}?(\d+\.\d+)[^0-9]{0,80}?(\d+\.\d+)", t)
        if mm: stats[w] = [float(mm.group(1)), float(mm.group(2))]
    if not m or len(stats) < 3: raise RuntimeError("page layout changed")
    f = f"{OUT}/{k}.json"; old = json.load(open(f)) if os.path.exists(f) else {"d": [], "v": []}
    rows = dict(zip(old["d"], old["v"])); rows[dt.date.today().isoformat()] = float(m.group(1))
    save(k, rows, f"https://worldperatio.com/{path}/", "2026-01-01")
    d = json.load(open(f)); d["st"] = stats; json.dump(d, open(f, "w"), separators=(",", ":"))
step("AUPE", lambda: wpr("AUPE", "area/australia"))
step("USPE", lambda: wpr("USPE", "index/sp-500"))

bad = {k: v["problem"] for k, v in MAN["series"].items() if v.get("problem")}
MAN["problems"] = bad
json.dump(MAN, open(f"{OUT}/manifest.json", "w"), indent=1)
print(f"{len(MAN['series'])} series, {len(bad)} with problems")
for k, v in bad.items(): print(" ", k, v)
