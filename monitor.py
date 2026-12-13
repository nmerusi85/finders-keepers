#!/usr/bin/env python3
"""Monitor Steam Market - Origins Trading Card Game (appid 4429430), solo carte Prestige.

Tre canali Discord (URL dei webhook nelle variabili d'ambiente / Secrets GitHub):
  DISCORD_WEBHOOK       avvisi: nuove inserzioni (o cali di prezzo) che rientrano nelle soglie
  DISCORD_WEBHOOK_TOP   recap di tutte le Grade 10 Enhanced e Grade 1, prezzo crescente
  DISCORD_WEBHOOK_LOW   recap di tutte le Grade 1.5 - 2.5, prezzo crescente
I recap vengono inviati solo quando nel loro elenco c'e' qualcosa di nuovo, modificato o tolto.
Prezzi in USD: Steam senza login mostra solo i dollari.

Uso: python3 monitor.py [--state PATH] [--dry-run]  -> stampa un riepilogo JSON su stdout.
     Con --dry-run non invia nulla, non salva lo stato e scrive i messaggi in preview.txt.
"""
import json, re, sys, time, html, urllib.request, urllib.parse, urllib.error, os, datetime

APPID = 4429430
BASE = "https://steamcommunity.com/market"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
DELAY = 4.0
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
if "--state" in sys.argv:
    STATE = sys.argv[sys.argv.index("--state") + 1]
DRY = "--dry-run" in sys.argv
PREVIEW = os.environ.get("PREVIEW_FILE", "preview.txt")

CONFIG = os.path.join(HERE, "config.json")   # facoltativo: {"DISCORD_WEBHOOK": "...", ...}

def webhook(name):
    v = os.environ.get(name, "").strip()
    if not v and os.path.exists(CONFIG):
        v = (json.load(open(CONFIG, encoding="utf-8")).get(name) or "").strip()
    return v

START = time.time()
BUDGET = float(os.environ.get("TIME_BUDGET_SEC", "1080"))  # 18 min, poi chiude e salva

# Un cambio prezzo conta solo sopra questa soglia: sotto e' il cambio valuta (EUR->USD ecc.)
MIN_CHANGE = 0.03

# ---------------- soglie del canale avvisi (prezzi in USD, in centesimi) ----------------
def alert_reasons(x, is_new):
    """Motivi per cui una inserzione va segnalata nel canale avvisi."""
    r = []
    g, enh, p, c = x["g"], x["enh"], x["p"], x["c"]
    if g is None:
        return r
    if g == 1.0 and c < 100_00:
        r.append("Grade 1 sotto $100")
    if g == 10.0 and enh:
        if p == 1 and c < 20_00: r.append("P.I G10 Enhanced sotto $20")
        if p == 2 and c < 60_00: r.append("P.II G10 Enhanced sotto $60")
        if p == 3 and c < 100_00: r.append("P.III G10 Enhanced sotto $100")
    if p == 4 and is_new:
        r.append("nuova Prestige IV")
    if 1.5 <= g <= 2.5 and c < 3_00:
        r.append("Grade 1.5-2.5 sotto $3")
    return r

def in_top(x):   # recap canale TOP
    return x["g"] is not None and ((x["g"] == 10.0 and x["enh"]) or x["g"] == 1.0)

def in_low(x):   # recap canale LOW
    return x["g"] is not None and 1.5 <= x["g"] <= 2.5

# ---------------- lettura Steam ----------------
def log(msg):
    print(f"[{time.time()-START:5.0f}s] {msg}", file=sys.stderr, flush=True)

def get(url, tries=4):
    for i in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < tries - 1:
                log(f"429 troppe richieste da Steam, attendo {30*(i+1)}s")
                time.sleep(30 * (i + 1)); continue
            raise
        except Exception:
            if i < tries - 1:
                time.sleep(10); continue
            raise

def queries(page):
    m = re.search(r'id="valve-ssr-data"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise RuntimeError("SSR data non trovata (layout Steam cambiato?)")
    return json.loads(json.loads(m.group(1))["renderContext"]["queryData"])["queries"]

def find(qs, key):
    for q in qs:
        if q["queryKey"][0] == key:
            return q["state"]["data"]
    return None

def card_types():
    url = f"{BASE}/search?appid={APPID}&count=100&q=Prestige"
    p = find(queries(get(url)), "market_search")["pages"][0]
    types = [(r["strHash"], r["cSellOrders"]) for r in p["results"] if "Prestige" in r["strHash"]]
    return p["total_count"], types

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}

def short_name(hashname):
    n = hashname.replace("_unique", "").replace(" | Myths & Legends", "")
    n = re.sub(r"\s*\|\s*Prestige\s+[IVX]+", "", n)
    return n.replace(" | ", " ")

def prestige(hashname):
    pm = re.search(r"Prestige\s+(IV|III|II|I|V)(?![IVX])", hashname)
    return ROMAN.get(pm.group(1)) if pm else None

def parse_listing(l, hashname):
    d = l["description"]
    grade = card_id = None
    for desc in d.get("descriptions", []):
        v = desc.get("value", "")
        gm = re.search(r"grade:\s*([^\n<]+)", v)
        if gm: grade = html.unescape(gm.group(1)).strip()
        cm = re.search(r"Id:\s*(\d+)", v)
        if cm and not card_id: card_id = cm.group(1)
    g, enh = None, False
    if grade:
        m = re.search(r"Grade\s+(\d+(?:\.\d+)?)", grade, re.I)
        g = float(m.group(1)) if m else None
        enh = "enhanced" in grade.lower()
    return {
        "id": l["listingid"], "card": card_id, "h": hashname, "n": short_name(hashname),
        "p": prestige(hashname), "grade": grade, "g": g, "enh": enh,
        "c": int(l.get("unPrice", 0)) + int(l.get("unFee", 0)),
    }

def listings_page(hashname, start):
    url = f"{BASE}/listings/{APPID}/" + urllib.parse.quote(hashname)
    if start:
        url += f"?start={start}&count=100"
    for attempt in range(3):
        pages = (find(queries(get(url)), "market_item_search") or {}).get("pages") or []
        if pages and (pages[0].get("listings") or pages[0].get("total_count", 1) == 0):
            return pages[0]
        time.sleep(DELAY * 3)
    raise RuntimeError(f"nessun dato a start={start}")

def listings_for(hashname):
    out, start = [], 0
    while True:
        p = listings_page(hashname, start)
        ls = p.get("listings", [])
        out += [parse_listing(l, hashname) for l in ls]
        if not p.get("more") or not ls or len(out) >= 500:
            return out
        start += len(ls)
        time.sleep(DELAY)

# ---------------- confronto con il giro precedente ----------------
def url_of(x):
    return f"{BASE}/listings/{APPID}/" + urllib.parse.quote(x["h"])

def usd(c):
    return f"${c/100:,.2f}"

def changed(old, new):
    return abs(new - old) / max(old, 1) >= MIN_CHANGE

def diff(prev, cur, failed):
    """Per ogni inserzione attuale: 'new' | 'mod' (con prezzo precedente) | None. Piu' le tolte."""
    prev_card = {v["card"]: v for v in prev.values() if v.get("card")}
    status, oldp = {}, {}
    for k, v in cur.items():
        o = prev.get(k) or (prev_card.get(v["card"]) if v.get("card") else None)
        if o is None:
            status[k] = "new"
        elif changed(o["c"], v["c"]):
            status[k], oldp[k] = "mod", o["c"]
        else:
            status[k] = None
    cur_cards = {v["card"] for v in cur.values() if v.get("card")}
    gone = [v for k, v in prev.items()
            if k not in cur and v.get("card") not in cur_cards and v["h"] not in failed]
    return status, oldp, gone

# ---------------- Discord ----------------
def post(url, content):
    if DRY:
        with open(PREVIEW, "a") as f:
            f.write(content + "\n\n========\n\n")
        return "dry-run"
    if not url:
        return "nessun webhook"
    body = json.dumps({"content": content, "username": "Origins TCG Monitor",
                       "allowed_mentions": {"parse": []}, "flags": 4}).encode()
    for i in range(3):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json",
                                                              "User-Agent": UA})
        try:
            urllib.request.urlopen(req, timeout=30).read(); time.sleep(1.2); return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5); continue
            return f"errore Discord {e.code}"
    return "errore Discord 429"

def send_blocks(url, header, lines, codeblock=True):
    """Invia le righe spezzandole in messaggi sotto il limite di 2000 caratteri di Discord."""
    groups, cur, size = [], [], len(header) + 10
    for ln in lines:
        if cur and size + len(ln) + 1 > 1900:
            groups.append(cur); cur, size = [], 10
        cur.append(ln); size += len(ln) + 1
    if cur: groups.append(cur)
    msgs = [("```\n" + "\n".join(g) + "\n```") if codeblock else "\n".join(g) for g in groups]
    if not msgs: msgs = ["(nessuna carta)"]
    msgs[0] = header + "\n" + msgs[0]
    res = "ok"
    for m in msgs:
        r = post(url, m)
        if r != "ok": res = r
    return res

def gtxt(x):
    if x["g"] is None: return "?"
    v = f"{x['g']:g}"
    return f"G{v}E" if x["enh"] else f"G{v}"

PNAME = {1: "P.I", 2: "P.II", 3: "P.III", 4: "P.IV", 5: "P.V"}
MARK = {"new": "🟢", "mod": "🟡", None: "⚪", "gone": "🔴"}

def line(x, st, extra=""):
    col = f"{usd(x['c']):>9}  {gtxt(x):<5} {PNAME.get(x['p'], ''):<5}"
    return f"{MARK[st]} `{col}` [{x['n']}](<{url_of(x)}>){extra}"

def recap(url, title, items, status, oldp, gone, baseline, now_local):
    st = {} if baseline else status
    n_new = sum(1 for x in items if st.get(x["id"]) == "new")
    n_mod = sum(1 for x in items if st.get(x["id"]) == "mod")
    if not baseline and not (n_new or n_mod or gone):
        return "nessun cambiamento"
    lines = []
    for x in sorted(items, key=lambda x: x["c"]):
        s = st.get(x["id"])
        lines.append(line(x, s, f"  (era {usd(oldp[x['id']])})" if s == "mod" else ""))
    if gone:
        lines.append("**—— tolte / vendute ——**")
        lines += [line(x, "gone") for x in sorted(gone, key=lambda x: x["c"])]
    head = (f"**{title}** · {now_local} · {len(items)} carte in vendita\n"
            f"🟢 nuove {n_new} · 🟡 prezzo cambiato {n_mod} · 🔴 tolte/vendute {len(gone)}")
    return send_blocks(url, head, lines, codeblock=False)

def alert_text(x, kind, reasons, old=None):
    head = "🆕 **Nuova**" if kind == "new" else f"💲 **Prezzo sceso** ({usd(old)} → {usd(x['c'])})"
    return (f"{head} · {', '.join(reasons)}\n{x['n']} {PNAME.get(x['p'], '')} — {x['grade']} — "
            f"**{usd(x['c'])}**\n<{url_of(x)}>\n")

# ---------------- main ----------------
def main():
    raw = json.load(open(STATE)) if os.path.exists(STATE) else {}
    prev = raw.get("listings")          # None = primo giro con questo formato
    baseline = prev is None
    prev = prev or {}
    for v in prev.values():
        v["p"] = prestige(v["h"])

    total, types = card_types()
    log(f"{len(types)} tipi di carta Prestige da controllare")
    cur, errors, failed = {}, [], set()
    for idx, (h, n) in enumerate(types, 1):
        if time.time() - START > BUDGET:
            errors.append(f"{h}: saltata per limite di tempo"); failed.add(h); continue
        time.sleep(DELAY)
        log(f"{idx}/{len(types)} {h} ({n} inserzioni)")
        try:
            for x in listings_for(h):
                cur[x["id"]] = x
        except Exception as e:
            errors.append(f"{h}: {e}"); failed.add(h)
    # carte non lette: tengo lo stato precedente, cosi' non risultano ne' nuove ne' tolte
    for k, v in prev.items():
        if v["h"] in failed and k not in cur:
            cur[k] = v

    if baseline:
        status, oldp, gone = {k: None for k in cur}, {}, []
    else:
        status, oldp, gone = diff(prev, cur, failed)

    # ---- canale avvisi: nuove che rientrano nelle soglie, o scese di prezzo sotto soglia
    alerts = []
    for k, x in cur.items():
        st = status.get(k)
        if st == "new":
            r = alert_reasons(x, True)
            if r: alerts.append((x["c"], alert_text(x, "new", r)))
        elif st == "mod" and x["c"] < oldp[k]:
            r = alert_reasons(x, False)
            if r: alerts.append((x["c"], alert_text(x, "mod", r, oldp[k])))
    alerts.sort(key=lambda a: a[0])
    res = {"avvisi": "nessun avviso"}
    if alerts:
        res["avvisi"] = send_blocks(webhook("DISCORD_WEBHOOK"),
                                    "**Steam Market — Origins TCG · avvisi**",
                                    [a[1] for a in alerts], codeblock=False)

    # ---- recap
    rome = datetime.timezone(datetime.timedelta(hours=1))
    now_local = datetime.datetime.now(rome).strftime("%d/%m %H:%M")
    top = [x for x in cur.values() if in_top(x)]
    low = [x for x in cur.values() if in_low(x)]
    res["recap_top"] = recap(webhook("DISCORD_WEBHOOK_TOP"), "Recap Grade 10 Enhanced + Grade 1",
                             top, status, oldp, [x for x in gone if in_top(x)], baseline, now_local)
    res["recap_low"] = recap(webhook("DISCORD_WEBHOOK_LOW"), "Recap Grade 1.5 – 2.5",
                             low, status, oldp, [x for x in gone if in_low(x)], baseline, now_local)

    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    if not DRY:
        with open(STATE, "w") as f:
            f.write('{"updated": "%s", "listings": {\n' % now)
            f.write(",\n".join(json.dumps(k) + ": " + json.dumps(v, ensure_ascii=False, sort_keys=True)
                               for k, v in sorted(cur.items())))
            f.write("\n}}\n")
    print(json.dumps({"time": now, "baseline": baseline, "card_types": len(types), "listings": len(cur),
                      "alerts": len(alerts), "top": len(top), "low": len(low),
                      "new": sum(1 for s in status.values() if s == "new"),
                      "mod": sum(1 for s in status.values() if s == "mod"), "gone": len(gone),
                      "discord": res, "errors": errors}, indent=1, ensure_ascii=False))

if __name__ == "__main__":
    main()
