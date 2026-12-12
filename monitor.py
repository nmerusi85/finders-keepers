#!/usr/bin/env python3
"""Monitor Steam Market - Origins Trading Card Game (appid 4429430).
Segnala: nuove inserzioni con grade "Grade 10 Enhanced" o grade 1, cambi di prezzo
(Steam non permette di modificare il prezzo: un cambio = stessa carta (Id) rimessa
in vendita a un prezzo diverso), e ogni nuova inserzione di "Obliterate".
Uso: python3 monitor.py [--state PATH]   -> stampa JSON con eventi su stdout.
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

START = time.time()
BUDGET = float(os.environ.get("TIME_BUDGET_SEC", "1080"))  # 18 min, poi chiude e salva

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
    url = f"{BASE}/search?appid={APPID}&count=100&q=Unique"
    data = find(queries(get(url)), "market_search")
    p = data["pages"][0]
    return p["total_count"], [(r["strHash"], r["cSellOrders"]) for r in p["results"]]

def parse_listing(l, hashname):
    d = l["description"]
    grade = card_id = None
    for desc in d.get("descriptions", []):
        v = desc.get("value", "")
        g = re.search(r"grade:\s*([^\n<]+)", v)
        if g: grade = html.unescape(g.group(1)).strip()
        c = re.search(r"Id:\s*(\d+)", v)
        if c and not card_id: card_id = c.group(1)
    cents = int(l.get("unPrice", 0)) + int(l.get("unFee", 0))
    return {
        "listingid": l["listingid"], "card_id": card_id, "grade": grade,
        "name": d.get("market_name") or d.get("name"), "hash": hashname,
        "price_cents": cents, "price": l.get("strSubtotal"), "currency": l.get("eCurrency"),
        "url": f"{BASE}/listings/{APPID}/" + urllib.parse.quote(hashname),
    }

def listings_page(hashname, start):
    url = f"{BASE}/listings/{APPID}/" + urllib.parse.quote(hashname)
    if start:
        url += f"?start={start}&count=100"
    for attempt in range(3):
        data = find(queries(get(url)), "market_item_search")
        pages = (data or {}).get("pages") or []
        if pages and pages[0].get("listings"):
            return pages[0]
        if pages and pages[0].get("total_count", 1) == 0:
            return pages[0]
        time.sleep(DELAY * 3)
    raise RuntimeError(f"nessun dato a start={start} (Steam non ha restituito le inserzioni)")

def listings_for(hashname, expected):
    out, start = [], 0
    while True:
        p = listings_page(hashname, start)
        ls = p.get("listings", [])
        out += [parse_listing(l, hashname) for l in ls]
        if not p.get("more") or not ls or len(out) >= 500:
            return out, p.get("total_count", len(out))
        start += len(ls)
        time.sleep(DELAY)

def grade_kind(g):
    if not g: return None
    if re.fullmatch(r"Grade 10 Enhanced", g, re.I): return "Grade 10 Enhanced"
    m = re.fullmatch(r"Grade\s+(\d+(?:\.\d+)?)(.*)", g, re.I)
    if m and float(m.group(1)) == 1.0: return g
    return None

# Steam (senza login) restituisce solo prezzi convertiti in USD e non la valuta
# originale del venditore: le inserzioni in EUR/GBP/... oscillano di qualche
# decimo di % a ogni giro solo per il cambio. Segnaliamo quindi un cambio prezzo
# solo se supera la soglia (i movimenti di cambio orari restano sotto l'1%).
MIN_CHANGE = 0.03

def real_change(old, new, same_listing):
    return abs(new - old) / max(old, 1) >= MIN_CHANGE

def tracked_reasons(x):
    r = []
    gk = grade_kind(x["grade"])
    if gk: r.append(gk)
    if "obliterate" in (x["name"] or "").lower(): r.append("Obliterate")
    return r

WEBHOOK_FILE = os.path.join(HERE, "discord_webhook.txt")

def fmt_event(e):
    why = ", ".join(e.get("reasons", []))
    name = (e["name"] or "").replace("Unique ", "")
    if e["type"] == "new":
        head = f"🆕 **Nuova inserzione** ({why})"
        price = e["price"]
    elif e["type"] == "price_change":
        head = f"💲 **Cambio prezzo** ({why})"
        price = f"{e['old_price']} → {e['price']}"
    else:
        head = f"❌ Venduta/ritirata ({why})"
        price = e["price"]
    return f"{head}\n{name} — {e['grade']} — **{price}**\n<{e['url']}>"

def discord(text):
    url = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not url and os.path.exists(WEBHOOK_FILE):
        url = open(WEBHOOK_FILE).read().strip()
    if not url:
        return "nessun webhook"
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) + 2 > 1900:
            chunks.append(cur); cur = ""
        cur += block + "\n\n"
    if cur.strip(): chunks.append(cur)
    for c in chunks:
        req = urllib.request.Request(url, data=json.dumps({"content": c, "username": "Origins TCG Monitor"}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": UA})
        urllib.request.urlopen(req, timeout=30).read()
        time.sleep(1)
    return "ok"

def notify(events):
    order = {"new": 0, "price_change": 1, "gone": 2}
    evs = sorted(events, key=lambda e: order[e["type"]])
    return discord("**Steam Market — Origins TCG**\n\n" + "\n\n".join(fmt_event(e) for e in evs))

def main():
    if "--test-discord" in sys.argv:
        print(discord("✅ Test: il monitor Steam Origins TCG è collegato a questo canale.")); return
    prev = json.load(open(STATE)) if os.path.exists(STATE) else None
    total, types = card_types()
    warnings = []
    if total > len(types):
        warnings.append(f"Ci sono {total} tipi di carta ma ne ho letti {len(types)}")
    current, errors = {}, []
    log(f"{len(types)} tipi di carta da controllare")
    for idx, (h, n) in enumerate(types, 1):
        if time.time() - START > BUDGET:
            errors.append(f"{h}: saltata per limite di tempo")
            continue
        time.sleep(DELAY)
        log(f"{idx}/{len(types)} {h} ({n} inserzioni)")
        try:
            ls, total_n = listings_for(h, n)
            if len(ls) < total_n:
                warnings.append(f"{h}: lette {len(ls)} inserzioni su {total_n}")
            for x in ls:
                current[x["listingid"]] = x
        except Exception as e:
            errors.append(f"{h}: {e}")
    tracked = {k: v | {"reasons": tracked_reasons(v)} for k, v in current.items() if tracked_reasons(v)}
    failed = {e.split(": ")[0] for e in errors}
    if prev is not None:  # carte non lette per errore: mantieni lo stato precedente
        for k, v in prev.get("tracked", {}).items():
            if v["hash"] in failed and k not in tracked:
                tracked[k] = v
    events = []
    if prev is not None:
        pt = prev.get("tracked", {})
        prev_by_card = {v["card_id"]: v for v in pt.values() if v.get("card_id")}
        cur_cards = {v["card_id"] for v in tracked.values() if v.get("card_id")}
        for k, v in tracked.items():
            if v["hash"] in failed:
                continue
            if k in pt:
                if real_change(pt[k]["price_cents"], v["price_cents"], True):
                    events.append({"type": "price_change", "old_price": pt[k]["price"], **v})
            elif v.get("card_id") in prev_by_card:
                o = prev_by_card[v["card_id"]]
                if real_change(o["price_cents"], v["price_cents"], False):
                    events.append({"type": "price_change", "old_price": o["price"], **v})
            else:
                events.append({"type": "new", **v})
        for k, v in pt.items():
            if k not in tracked and v.get("card_id") not in cur_cards and v["hash"] not in failed:
                events.append({"type": "gone", **v})
    discord_status = None
    if events:
        try:
            discord_status = notify(events)
        except Exception as ex:
            discord_status = f"errore: {ex}"
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    json.dump({"updated": now, "tracked": tracked, "listing_count": len(current)},
              open(STATE, "w"), indent=1)
    print(json.dumps({"time": now, "baseline": prev is None, "card_types": len(types),
                      "listings_seen": len(current), "tracked_now": list(tracked.values()),
                      "events": events, "discord": discord_status, "errors": errors, "warnings": warnings},
                     indent=1, ensure_ascii=False))

if __name__ == "__main__":
    main()
