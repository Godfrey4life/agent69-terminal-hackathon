"""Loopback-only Solana pool discovery using Python's standard library."""

import json
import os
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from math import isfinite
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from journal import record
from paper import evaluate
from research import DEEPSEEK_MODELS, review


PREVIEW_STATE = "/var/lib/agent69-hackathon"
PREVIEW_INTEREST_SECONDS = 900
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
POOLS = "https://pro-api.coingecko.com/api/v3/onchain/networks/solana/new_pools"
PUBLIC_POOLS = "https://api.coingecko.com/api/v3/onchain/networks/solana/new_pools"
PUBLIC_CHARTS = "https://api.geckoterminal.com/api/v2"
CHART_FRAMES = {"5m":("minute",5,300), "15m":("minute",15,900),
                "1h":("hour",1,3600), "4h":("hour",4,14400), "1d":("day",1,86400)}
CHART_PAGE = 120
CHART_HISTORY_SECONDS = 180 * 86400
CHART_CACHE_LIMIT = 96
MAINNET = "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
PROGRAMS = {
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_json(url, headers=None, body=None, *, timeout=8):
    data = None if body is None else json.dumps(body).encode()
    request = Request(url, data, headers or {})
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Oversized upstream response")
    return json.loads(raw)


def address(value):
    if not isinstance(value, str) or not 32 <= len(value) <= 44:
        raise ValueError("Invalid Solana address")
    number = 0
    for char in value:
        number = number * 58 + ALPHABET.index(char)
    if len(value)-len(value.lstrip("1")) + (number.bit_length()+7)//8 != 32:
        raise ValueError("Invalid Solana address")
    return value


def usd(value, *, signed=False):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and (signed or amount >= 0) and abs(amount) <= Decimal("1e18"):
            return str(amount)
    except InvalidOperation:
        pass
    return None


LOGO_HOSTS = frozenset({"coin-images.coingecko.com", "assets.coingecko.com", "assets.geckoterminal.com", "cdn.dexscreener.com"})


def safe_logo(logo):
    if not isinstance(logo,str) or len(logo)>700 or any(c.isspace() for c in logo):
        return None
    try:
        parsed = urlsplit(logo)
        if (parsed.scheme == "https" and parsed.netloc in LOGO_HOSTS
                and parsed.path.startswith("/") and not parsed.fragment
                and not any(t in parsed.path.lower() for t in ("missing","placeholder"))):
            return logo
    except ValueError:
        pass
    return None


def dex_logos(entries, requested):
    by_mint, conflicts = {}, set()
    for entry in (entries[:240] if isinstance(entries,list) else []):
        try:
            mint = entry["baseToken"]["address"]
            if entry.get("chainId") != "solana" or mint not in requested:
                continue
            logo = safe_logo((entry.get("info") or {}).get("imageUrl"))
            if logo is not None:
                if mint in by_mint and by_mint[mint] != logo:
                    conflicts.add(mint)
                by_mint[mint] = logo
        except (KeyError, TypeError, AttributeError):
            continue
    return {mint:logo for mint,logo in by_mint.items() if mint not in conflicts}


def token_identities(entries):
    """Only accept provider identities explicitly keyed by the same Solana mint."""
    result, conflicts = {}, set()
    for entry in (entries[:80] if isinstance(entries,list) else []):
        try:
            info = entry["attributes"]
            mint = address(info["address"])
            if entry["type"] != "token" or entry["id"] != "solana_"+mint:
                continue
            raw = info.get("symbol")
            ticker = " ".join(raw.split())[:32] if isinstance(raw,str) else ""
            if not ticker or not all(c.isprintable() for c in ticker):
                continue
            logo = safe_logo(info.get("image_url"))
            entry = {"ticker":ticker,"logo_url":logo}
            if mint in result and result[mint] != entry:
                conflicts.add(mint)
            result[mint] = entry
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return {mint:item for mint,item in result.items() if mint not in conflicts}


class TokenIdentities:
    def __init__(self, key, demo_key, request, clock=time.monotonic):
        self.key,self.demo_key,self.request,self.clock=key,demo_key,request,clock
        self.cached=OrderedDict()
        self.next_lookup=0
        self.next_logo_lookup=0

    def add(self, snapshot):
        now = self.clock()
        rows = snapshot["pools"]
        journal = snapshot.get("journal") or {}
        decisions = journal.get("decisions",[])[:10]
        views = [x for x in [snapshot.get("research"), *decisions]
                 if isinstance(x,dict) and x.get("status") == "available"]
        current = {row["mint"]:row["token"] for row in rows if row.get("token")}
        for mint,token in current.items():
            prior = self.cached.get(mint) or {}
            if not token.get("logo_url") and prior.get("logo_url"):
                token = {**token,"logo_url":prior["logo_url"]}
            self.cached[mint]=token
            self.cached.move_to_end(mint)
        missing = []
        pending = []
        for row in [*views,*rows]:
            mint = row.get("mint")
            try:
                address(mint)
            except (ValueError,TypeError):
                continue
            if mint not in self.cached and not row.get("token") and mint not in missing:
                missing.append(mint)
            pending.append((mint,row))
        if missing and now >= self.next_lookup:
            self.next_lookup = now + 900
            try:
                base, headers, _ = coingecko_route(self.key,self.demo_key)
                joined = ",".join(missing[:30])
                payload = self.request(base.rsplit("/",1)[0]+"/tokens/multi/"+joined,headers)
                found = token_identities(payload["data"])
                for mint in missing[:30]:
                    if mint in found:
                        self.cached[mint] = found[mint]
                        self.cached.move_to_end(mint)
            except (URLError,OSError,ValueError,KeyError,TypeError,AttributeError):
                pass
        if now >= self.next_logo_lookup:
            without_logo = list(dict.fromkeys(mint for mint,row in pending if
                             (row.get("token") or self.cached.get(mint)) and
                             not (self.cached.get(mint) or row.get("token")).get("logo_url")))[:30]
            if without_logo:
                self.next_logo_lookup=now+900
                try:
                    data=self.request("https://api.dexscreener.com/tokens/v1/solana/"+",".join(without_logo),{})
                    for mint,logo in dex_logos(data,set(without_logo)).items():
                        token=self.cached.get(mint) or next((row["token"] for m,row in pending
                                                             if m==mint and row.get("token")),None)
                        if token:
                            self.cached[mint]={**token,"logo_url":logo}
                except (URLError,OSError,ValueError,KeyError,TypeError,AttributeError):
                    pass
        for mint,row in pending:
            if mint in self.cached and (not row.get("token") or not row["token"].get("logo_url")):
                row["token"]=self.cached[mint]
        while len(self.cached)>256:
            self.cached.popitem(last=False)


def pools(payload):
    rows = {}
    tokens = token_identities(payload.get("included"))
    for row in payload["data"][:20]:
        try:
            pool = address(row["attributes"]["address"])
            mint = row["relationships"]["base_token"]["data"]["id"]
            if row["type"] != "pool" or row["id"] != "solana_"+pool or not mint.startswith("solana_"):
                continue
            token = address(mint.removeprefix("solana_"))
            attrs = row["attributes"]
            volume = attrs.get("volume_usd") or {}
            transactions = attrs.get("transactions") or {}
            daily = transactions.get("h24") or {}
            if not isinstance(daily,dict):
                daily = {}
            changes = attrs.get("price_change_percentage") or {}
            rows[pool] = {"pool":pool,"mint":token,"name":str(attrs.get("name","Pool"))[:100],
                          "liquidity":usd(attrs.get("reserve_in_usd")),"volume_24h":usd(volume.get("h24")),
                          "price":usd(attrs.get("base_token_price_usd")),
                          "market_cap":usd(attrs.get("market_cap_usd")),"fdv":usd(attrs.get("fdv_usd")),
                          "created_at":attrs.get("pool_created_at") if isinstance(attrs.get("pool_created_at"),str) else None,
                          "change_24h":usd(changes.get("h24"), signed=True),
                          "buys":daily.get("buys") if type(daily.get("buys")) is int and daily["buys"]>=0 else None,
                          "sells":daily.get("sells") if type(daily.get("sells")) is int and daily["sells"]>=0 else None}
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    for row in rows.values():
        if row["mint"] in tokens:
            row["token"] = tokens[row["mint"]]
    return list(rows.values())


def supply_estimate(value, price):
    """Value on-chain total supply at the selected pool price, not circulating cap."""
    try:
        info=value["data"]["parsed"]["info"]
        supply, dec=info["supply"],info["decimals"]
        if (not isinstance(supply,str) or not 1<=len(supply)<=20 or
                not supply.isascii() or not supply.isdecimal() or int(supply)>2**64-1 or
                type(dec) is not int or not 0<=dec<=18 or price is None):
            return None
        price=Decimal(price)
        if not price.is_finite() or price<=0:
            return None
        cap=(Decimal(supply).scaleb(-dec))*price
        return usd(cap) if cap>0 else None
    except (KeyError,TypeError,ValueError,InvalidOperation):
        return None


def mint_evidence(value, slot):
    try:
        parsed = value["data"]["parsed"]
        info = parsed["info"]
        if value["owner"] in PROGRAMS and parsed["type"] == "mint" and info["isInitialized"] is True:
            return {"status":"verified","slot":slot,
                    **{field:address(info[field]) if info[field] is not None else None
                       for field in ("mintAuthority","freezeAuthority")}}
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return {"status":"unverified"}


class MintAges:
    """One bounded RPC lookup per snapshot, never treating pool age as mint age."""
    def __init__(self, rpc_url, request):
        self.url,self.request=rpc_url,request
        self.cache=OrderedDict()

    def lookup(self, mint, now):
        def rpc(method, params):
            return self.request(self.url,{"Content-Type":"application/json"},
                                {"jsonrpc":"2.0","id":1,"method":method,"params":params})["result"]
        # Follow at most two pages. If the archive still has more history,
        # absence of the creation transaction is not proof of its age.
        limit=50
        options={"limit":limit,"commitment":"finalized"}
        oldest=None
        for _ in range(2):
            history=rpc("getSignaturesForAddress",[mint,options])
            if not isinstance(history,list) or len(history)>limit:
                return None
            if not history:
                break
            oldest=history[-1]
            cursor=oldest.get("signature")
            if not isinstance(cursor,str) or not 64<=len(cursor)<=96 or any(c not in ALPHABET for c in cursor):
                return None
            if len(history)<limit:
                break
            if options.get("before")==cursor:
                return None
            options={**options,"before":cursor}
        else:
            # The oldest received can still be a valid initialization; test
            # its instructions explicitly but do not infer from timestamp alone.
            pass
        if not oldest:
            return None
        signature=oldest.get("signature")
        if not isinstance(signature,str) or not 64<=len(signature)<=96 or any(c not in ALPHABET for c in signature):
            return None
        if oldest.get("err") is not None:
            return None
        tx=rpc("getTransaction",[signature,{"encoding":"jsonParsed","commitment":"finalized",
                                          "maxSupportedTransactionVersion":0}])
        stamp=tx["blockTime"]
        if type(stamp) is not int or not 0 < stamp <= now or tx["meta"]["err"] is not None:
            return None
        groups=tx["meta"].get("innerInstructions") or []
        instructions=[*tx["transaction"]["message"]["instructions"],
                      *(step for group in groups for step in group["instructions"])]
        for ix in instructions:
            parsed=ix.get("parsed") or {}
            if (ix.get("programId") in PROGRAMS and parsed.get("type") in ("initializeMint","initializeMint2")
                    and (parsed.get("info") or {}).get("mint")==mint):
                return stamp
        return None

    def apply(self,snapshot):
        now=snapshot["observed_at"]
        rows=snapshot["pools"]
        mints=list(dict.fromkeys(r["mint"] for r in rows if r.get("evidence",{}).get("status")=="verified"))
        todo=next((m for m in mints if m not in self.cache or self.cache[m][0] <= now),None)
        if todo:
            try:
                created=self.lookup(todo,now)
            except (URLError,OSError,KeyError,TypeError,ValueError,AttributeError):
                created=None
            self.cache[todo]=(now+(86400 if created is not None else 1800),created)
            self.cache.move_to_end(todo)
            while len(self.cache)>512:
                self.cache.popitem(last=False)
        for row in rows:
            cached=self.cache.get(row["mint"])
            if cached and cached[1] is not None and row.get("evidence",{}).get("status")=="verified":
                row.update(token_created_at=cached[1],token_creation_source="Solana mint initialization")


def coingecko_route(pro_key, demo_key):
    if pro_key and demo_key:
        raise ValueError("Choose one CoinGecko credential, not both")
    if pro_key:
        return POOLS, {"x-cg-pro-api-key": pro_key}, "pro"
    if demo_key:
        return PUBLIC_POOLS, {"x-cg-demo-api-key": demo_key}, "demo"
    return PUBLIC_POOLS, {}, "public"


def chart_params(query, now):
    if not query or len(query) > 200:
        raise ValueError("Invalid chart query")
    values = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    if set(values) not in ({"pool","timeframe"},{"pool","timeframe","before"}) or any(len(v) != 1 for v in values.values()):
        raise ValueError("Invalid chart query")
    pool = address(values["pool"][0])
    frame = values["timeframe"][0]
    if frame not in CHART_FRAMES:
        raise ValueError("Unsupported chart timeframe")
    before = None
    if "before" in values:
        value = values["before"][0]
        if not 1 <= len(value) <= 11 or not value.isascii() or not value.isdecimal():
            raise ValueError("Invalid chart cursor")
        before = int(value)
        if not now - CHART_HISTORY_SECONDS <= before < now:
            raise ValueError("Chart cursor is outside preview history")
    return pool, frame, before


def fetch_chart(pool, mint, frame, before, now, key, demo_key, request=read_json):
    period, aggregate, interval = CHART_FRAMES[frame]
    base, headers, access = coingecko_route(key,demo_key)
    if access == "public":
        # Unkeyed charts use the documented public GeckoTerminal endpoint, without forwarding any credential.
        base, headers = PUBLIC_CHARTS, {"Accept":"application/json;version=20230203"}
        source = "GeckoTerminal"
    else:
        base = base.split("/networks/",1)[0]
        source = "CoinGecko"
    query = {"aggregate":aggregate,"limit":CHART_PAGE,"currency":"usd",
             "token":mint,"include_empty_intervals":"false"}
    if before is not None:
        query["before_timestamp"] = before
    payload = request(f"{base}/networks/solana/pools/{pool}/ohlcv/{period}?{urlencode(query)}",headers)
    if payload["meta"]["base"]["address"] != mint or payload["data"]["type"] != "ohlcv_request_response":
        raise ValueError("Chart provider identity mismatch")
    raw = payload["data"]["attributes"]["ohlcv_list"]
    if not isinstance(raw,list) or len(raw) > CHART_PAGE:
        raise ValueError("Invalid chart response")
    candles = {}
    conflicts = set()
    for item in raw:
        if not isinstance(item,list) or len(item) != 6:
            continue
        stamp, opening, high, low, close, volume = item
        if type(stamp) is not int or stamp % interval or not now-CHART_HISTORY_SECONDS <= stamp <= now or (before is not None and stamp > before):
            continue
        figures = item[1:]
        if any(type(n) not in (int,float) or abs(n) > 1e18 or not isfinite(n) for n in figures):
            continue
        if low <= 0 or low > min(opening,close) or high < max(opening,close) or volume < 0:
            continue
        if stamp in candles and candles[stamp] != item:
            conflicts.add(stamp)
        candles[stamp] = item
    valid = candles.keys()-conflicts
    if raw and not valid:
        raise ValueError("No valid candles in chart response")
    result = [candles[stamp] for stamp in sorted(valid) if stamp <= now-interval]
    cursor = result[0][0]-1 if len(raw) == CHART_PAGE and result else None
    if cursor is not None and cursor < now-CHART_HISTORY_SECONDS:
        cursor = None
    output = {"pool":pool,"timeframe":frame,"candles":result,"source":source,"next_before":cursor}
    current = max(valid,default=0)
    if before is None and current > now-interval:
        output["forming_candle"] = candles[current]
    return output


class ChartHistory:
    def __init__(self, key, demo_key, request=read_json, *, clock=time.monotonic):
        self.key, self.demo_key, self.request, self.clock = key, demo_key, request, clock
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.inflight = set()
        self.sent = deque()
        self.provider_backoff = 0

    def get(self, pool, mint, frame, before, wall_time):
        cache_key = pool,mint,frame,before
        message = {"error":"Chart source is temporarily unavailable. Try again shortly."}
        with self.lock:
            now = self.clock()
            cached = self.cache.get(cache_key)
            if cached and cached[0] > now:
                self.cache.move_to_end(cache_key)
                return cached[1],cached[2]
            while self.sent and self.sent[0] <= now-60:
                self.sent.popleft()
            if now < self.provider_backoff or len(self.sent) >= 8 or len(self.inflight) >= 2 or cache_key in self.inflight:
                return (200,{**cached[2],"stale":True}) if cached and cached[3] > now and cached[1] == 200 else (503,message)
            self.inflight.add(cache_key)
            self.sent.append(now)
        try:
            data = fetch_chart(pool,mint,frame,before,wall_time,self.key,self.demo_key,self.request)
            status, ttl = 200, (900 if before is not None else 60) if data["candles"] or data.get("forming_candle") else 45
        except (URLError,OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            status, data, ttl = 503,message,30
            code = exc.code if isinstance(exc,HTTPError) else None
            if code == 404:
                status, data, ttl = 404,{"error":"No chart feed is available for this pool."},120
            if code == 429:
                retry = (exc.headers or {}).get("Retry-After","")
                delay = max(60,min(3600,int(retry))) if isinstance(retry,str) and retry.isascii() and retry.isdigit() and len(retry) <= 6 else 60
                with self.lock:
                    self.provider_backoff = max(self.provider_backoff,self.clock()+delay)
        except Exception:
            with self.lock:
                self.inflight.discard(cache_key)
            raise
        with self.lock:
            self.inflight.discard(cache_key)
            now = self.clock()
            if status >= 500 and cached and cached[3] > now and cached[1] == 200:
                status,data = 200,{**cached[2],"stale":True}
                expires = cached[3]
            else:
                expires = now + ttl + 600 if status == 200 else now
            self.cache[cache_key] = (now+ttl,status,data,expires)
            self.cache.move_to_end(cache_key)
            while len(self.cache)>CHART_CACHE_LIMIT:
                self.cache.popitem(last=False)
        return status,data

def current_view(last_good, failure, now):
    if not failure:
        return last_good or {"error": "Waiting for first market sample"}
    if last_good and 0 <= now - last_good["observed_at"] <= 900:
        return {**last_good, "stale": True, "status": failure}
    return {"error": failure}


def discover(key, rpc_url, request=read_json, *, demo_key=None, model_provider="openai"):
    url, headers, mode = coingecko_route(key, demo_key)
    rows = pools(request(url+"?include=base_token", headers))
    mints = list(dict.fromkeys(row["mint"] for row in rows))
    verified = {}
    mint_accounts = {}

    def rpc(method, params):
        return request(rpc_url, {"Content-Type":"application/json"},
                       {"jsonrpc":"2.0","id":1,"method":method,"params":params})["result"]

    try:
        if mints and rpc("getGenesisHash", []) == MAINNET:
            accounts = rpc("getMultipleAccounts", [mints,{"encoding":"jsonParsed","commitment":"confirmed"}])
            slot, values = accounts["context"]["slot"], accounts["value"]
            if type(slot) is int and slot > 0 and len(values) == len(mints):
                mint_accounts = dict(zip(mints,values))
                verified = {mint:mint_evidence(value,slot) for mint,value in mint_accounts.items()}
    except (URLError, OSError, KeyError, TypeError, ValueError):
        pass
    for row in rows:
        row["evidence"] = verified.get(row["mint"], {"status":"unavailable"})
        if row["market_cap"] in (None,"0") and row["evidence"]["status"]=="verified":
            estimate = supply_estimate(mint_accounts[row["mint"]],row["price"])
            if estimate is not None:
                row["estimated_market_cap"]=estimate
                row["estimated_market_cap_basis"]="Solana total mint supply x selected-pool price"
    return {"observed_at":int(time.time()),"source":"CoinGecko Onchain API","access":mode,"pools":rows}


def review_tick(state, now, budget, last_interest, request_review):
    if budget is not None and state["attempts"] >= budget:
        status = "preview_budget_exhausted"
    elif budget is not None and (last_interest is None or now-last_interest >= PREVIEW_INTEREST_SECONDS):
        status = "waiting_for_preview_viewer"
    elif now >= state["until"]:
        state["until"] = now+300
        state["attempts"] += 1
        try:
            state["result"] = request_review()
        except (URLError,OSError,ValueError,KeyError,TypeError,AttributeError):
            state["result"] = {"status":"unavailable"}
        if state["result"].get("status") == "available":
            state["last_success"] = state["result"]
        status = None
    else:
        status = None
    if budget is not None:
        if state["attempts"] >= budget:
            status = "preview_budget_exhausted"
        if state["last_success"] and (status or state["result"].get("status") != "available"):
            return {**state["last_success"],"refresh_status":status or "refresh_unavailable"}
        if status and not state["last_success"]:
            return {"status":status}
    return state["result"]


from contextlib import closing


def reserve_public_call(path, now=None):
    """Count attempts before sending, including failed attempts; persist across restarts."""
    day = int(time.time() if now is None else now) // 86400
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS public_analysis_quota (day INTEGER PRIMARY KEY, attempts INTEGER NOT NULL)")
        db.execute("DELETE FROM public_analysis_quota WHERE day < ?", (day - 7,))
        row = db.execute("SELECT attempts FROM public_analysis_quota WHERE day = ?", (day,)).fetchone()
        if row and row[0] >= 16:
            return False
        db.execute(
            "INSERT INTO public_analysis_quota VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET attempts=attempts+1",
            (day,))
        return True


def serve(key, rpc_url, port=8765, paper_db=None, model_key=None, model=None, journal_db=None, *, demo_key=None, model_provider="openai", model_budget=None, public_quota=None):
    if model_budget is not None and (type(model_budget) is not int or not 1 <= model_budget <= 24):
        raise ValueError("Invalid preview model budget")
    if urlsplit(rpc_url).scheme != "https" or not urlsplit(rpc_url).hostname:
        raise ValueError("SOLANA_RPC_URL must be an HTTPS URL")
    coingecko_route(key, demo_key)  # Fail early on ambiguous credentials.
    lock = threading.Lock()
    store = {"last_good":None,"failure":None,"last_interest":None}
    reviews = {"result":None,"until":0,"attempts":0,"last_success":None}
    root = Path(__file__).resolve().parent
    chart_history = ChartHistory(key,demo_key,request=read_json)
    token_id = TokenIdentities(key,demo_key,read_json)
    mint_ages = MintAges(rpc_url,lambda url,headers,body:read_json(url,headers,body,timeout=2))
    analysis_lock = threading.Lock()
    manual = {"attempts":0,"until":0,"cache":OrderedDict()}
    models = ([model]+sorted(DEEPSEEK_MODELS-{model}) if model_provider=="deepseek" else [model]) if model_key and model else []
    if public_quota is not None:
        models = [model] if model_provider == "deepseek" and model == "deepseek-flash" and model_key else []
    # Keep a portion of the same capped model budget available for deliberate clicks.
    auto_budget = max(1,model_budget-4) if model_budget is not None else None

    def manual_review(pool, choice):
        if choice not in models:
            return 400, {"error":"Select a configured preview model."}
        if not analysis_lock.acquire(blocking=False):
            return 429, {"error":"An analysis is already running. Try again shortly."}
        try:
            with lock:
                snap = store["last_good"]
                row = next((r for r in snap["pools"] if r["pool"]==pool),None) if snap else None
            if row is None:
                return 404, {"error":"Select a currently discovered Solana pool."}
            if snap["observed_at"] < time.time()-180:
                return 503, {"error":"Waiting for a fresh market snapshot."}
            if row.get("evidence",{}).get("status")!="verified":
                return 422, {"error":"Verified mint evidence is not yet available for this pool."}
            now = time.monotonic()
            cache_key = pool,row["mint"],choice
            cached = manual["cache"].get(cache_key)
            if cached and cached[0]>now:
                return 200, {**cached[1],"cached":True}
            if public_quota is None and model_budget is not None and reviews["attempts"]+manual["attempts"] >= model_budget:
                return 429, {"error":"The preview's analysis budget is used up."}
            if now < manual["until"]:
                return 429, {"error":"Please wait a moment before running another analysis."}
            if public_quota is not None:
                try:
                    allowed = reserve_public_call(public_quota)
                except (OSError, sqlite3.Error):
                    return 503, {"error":"Public AI quota is temporarily unavailable."}
                if not allowed:
                    return 429, {"error":"Daily public AI limit reached. It resets at midnight UTC."}
            manual["attempts"] += 1
            manual["until"] = now+20
            try:
                result = review({"observed_at":snap["observed_at"],"pools":[row]},model_key,choice,read_json,provider=model_provider)
            except (URLError,OSError,ValueError,KeyError,TypeError,AttributeError):
                return 502, {"error":"This model did not return a usable analysis. Try again shortly."}
            if result.get("status")!="available" or result.get("pool")!=pool or result.get("model")!=choice:
                return 502, {"error":"The model did not return verified evidence for this pool."}
            manual["cache"][cache_key] = (now+(600 if public_quota is not None else 180),result)
            manual["cache"].move_to_end(cache_key)
            while len(manual["cache"])>24: manual["cache"].popitem(last=False)
            return 200, result
        finally:
            analysis_lock.release()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            port = self.server.server_port
            def send(status, result):
                data=json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Content-Length",str(len(data)))
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.end_headers()
                self.wfile.write(data)
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=1024:
                    raise ValueError
                self.connection.settimeout(4)
                raw=self.rfile.read(size)
            except (ValueError,OSError):
                return send(400,{"error":"Choose a valid pool and model."})
            if self.path!="/api/analyze":
                return send(404,{"error":"Unknown preview route."})
            if self.headers.get("Host") not in {f"127.0.0.1:{port}",f"localhost:{port}"}:
                return send(400,{"error":"Invalid preview host."})
            allowed={"https://agent69markets.com","https://www.agent69markets.com",f"http://127.0.0.1:{port}",f"http://localhost:{port}"}
            if self.headers.get("Origin") not in allowed or self.headers.get_content_type()!="application/json":
                return send(403,{"error":"Open the preview and use its Analyze button."})
            try:
                data=json.loads(raw)
                if size>512 or not isinstance(data,dict) or set(data)!={"pool","model"} or not address(data["pool"]) or not isinstance(data["model"],str) or len(data["model"])>80:
                    raise ValueError
            except (ValueError,TypeError,UnicodeError,RecursionError):
                return send(400,{"error":"Choose a valid pool and model."})
            if not models:
                return send(503,{"error":"No analysis model is configured for this preview."})
            status, result = manual_review(data["pool"],data["model"])
            return send(status,result)

        def do_GET(self):
            bound_port = self.server.server_port
            if self.headers.get("Host") not in {f"127.0.0.1:{bound_port}",f"localhost:{bound_port}"}:
                self.send_error(400)
                return
            route = self.path
            if route == "/api/pools":
                with lock:
                    store["last_interest"] = time.monotonic()
                    result = current_view(store["last_good"],store["failure"],int(time.time()))
                content = json.dumps({**result,"analysis_models":models}).encode()
                kind = "application/json"
                status = 503 if "error" in result else 200
            elif route.startswith("/api/chart?") or route == "/api/chart":
                now = int(time.time())
                try:
                    pool, frame, before = chart_params(urlsplit(route).query,now)
                except ValueError:
                    status, result = 400,{"error":"Invalid chart pool, timeframe, or history cursor."}
                else:
                    with lock:
                        sample = store["last_good"]
                        mint = next((row["mint"] for row in sample["pools"] if row["pool"] == pool),None) if sample else None
                    if mint is None:
                        status, result = 404,{"error":"Select a currently discovered Solana pool."}
                    else:
                        status, result = chart_history.get(pool,mint,frame,before,now)
                content, kind = json.dumps(result).encode(), "application/json"
            elif route in {"/","/app.js","/styles.css","/chart-workspace.js",
                           "/agent69-chart.js","/lightweight-charts-5.2.0.js"}:
                name = "index.html" if route == "/" else route[1:]
                content = (root/name).read_bytes()
                kind = {"/":"text/html","/app.js":"text/javascript","/styles.css":"text/css",
                        "/chart-workspace.js":"text/javascript","/agent69-chart.js":"text/javascript",
                        "/lightweight-charts-5.2.0.js":"text/javascript"}[route]
                status = 200
            else:
                self.send_error(404)
                return
            self.send_response(status)
            self.send_header("Content-Type",kind+"; charset=utf-8")
            images = " ".join("https://"+host for host in sorted(LOGO_HOSTS))
            self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' "+images+"; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(content)

    stop = threading.Event()

    def sample():
        history = {}
        while not stop.is_set():
            try:
                snapshot = discover(key,rpc_url,demo_key=demo_key)
                cutoff = snapshot["observed_at"]-3600
                history = {identity:[point for point in series if point[0]>=cutoff]
                           for identity,series in history.items() if series[-1][0]>=cutoff}
                for pool in snapshot["pools"]:
                    if pool["price"] is None:
                        continue
                    series = history.setdefault((pool["pool"],pool["mint"]),[])
                    if not series or series[-1][0]<snapshot["observed_at"]:
                        series.append([snapshot["observed_at"],pool["price"]])
                    pool["history"] = series.copy()
                if paper_db:
                    snapshot["paper"] = evaluate(paper_db,snapshot)
                if model_key and model and public_quota is None:
                    with lock:
                        last_interest=store["last_interest"]
                    with analysis_lock:
                        available_budget=(min(auto_budget, max(0,model_budget-manual["attempts"]))
                                          if model_budget is not None else None)
                        snapshot["research"] = review_tick(
                            reviews,time.monotonic(),available_budget,last_interest,
                            lambda:review(snapshot,model_key,model,read_json,provider=model_provider),
                        )
                if journal_db:
                    snapshot["journal"] = record(journal_db,snapshot)
                token_id.add(snapshot)
                mint_ages.apply(snapshot)
            except (URLError,OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
                code = exc.code if isinstance(exc, HTTPError) else None
                if code in {401,403}:
                    failure, delay = "CoinGecko access unavailable. Configure an authorized Demo or Pro key.", 300
                elif code == 429:
                    failure, delay = "CoinGecko rate limit reached. Waiting to retry.", 120
                    retry_after = (exc.headers or {}).get("Retry-After", "")
                    if isinstance(retry_after, str) and retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 6:
                        delay = max(delay, min(3600, int(retry_after)))
                else:
                    failure, delay = "Market or local storage unavailable.", 60
                with lock:
                    store["failure"] = failure
            else:
                with lock:
                    store.update(last_good=snapshot,failure=None)
                delay = 60
            stop.wait(delay)

    with ThreadingHTTPServer(("127.0.0.1",port), Handler) as server:
        worker = threading.Thread(target=sample,daemon=True)
        worker.start()
        print(f"Listening on http://127.0.0.1:{server.server_port}")
        try:
            server.serve_forever()
        finally:
            stop.set()


def hosted_preview_settings(env):
    enabled = env.get("FOMO_HOSTED_PREVIEW", "")
    if enabled not in {"", "0", "1"}:
        raise ValueError("FOMO_HOSTED_PREVIEW must be unset, 0 or 1")
    if enabled != "1":
        return {}
    if env.get("SOLANA_RPC_URL", DEFAULT_RPC) != DEFAULT_RPC:
        raise ValueError("Hosted preview requires the fixed public Solana mainnet RPC")
    if env.get("FOMO_PAPER_DB") or env.get("FOMO_JOURNAL_DB"):
        raise ValueError("Hosted preview does not accept database path overrides")
    budget = env.get("FOMO_PREVIEW_MODEL_BUDGET", "") or "12"
    if not 1 <= len(budget) <= 2 or not budget.isascii() or not budget.isdecimal() or not 1 <= int(budget) <= 24:
        raise ValueError("Hosted preview model budget must be 1 to 24 attempts per process")
    port = env.get("FOMO_PREVIEW_PORT", "") or "8765"
    if len(port)!=4 or not port.isascii() or not port.isdecimal() or not 8765 <= int(port) <= 8799:
        raise ValueError("Hosted preview port must be 8765 to 8799")
    state = env.get("STATE_DIRECTORY")
    settings = {"model_budget":int(budget),"port":int(port)}
    if state:
        if state != PREVIEW_STATE:
            raise ValueError("Hosted preview requires its designated systemd state directory")
        root = Path(state)
        if not root.is_dir() or root.resolve() != root:
            raise ValueError("Hosted preview state directory must exist and not be symlinked")
        paths = [root/"paper.sqlite3",root/"journal.sqlite3"]
        if any(path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1)
               for base in paths for path in (base,Path(str(base)+"-wal"),Path(str(base)+"-shm"),Path(str(base)+"-journal"))):
            raise ValueError("Hosted preview database files must be regular dedicated files")
        settings.update(paper_db=str(paths[0]),journal_db=str(paths[1]))
    if env.get("FOMO_PUBLIC_ANALYSIS") == "1":
        if not state or state != PREVIEW_STATE:
            raise ValueError("Public analysis requires its dedicated state directory")
        settings["public_quota"] = str(root/"analysis-quota.sqlite3")
    key = env.get("FOMO_RESEARCH_API_KEY")
    credential_dir = env.get("CREDENTIALS_DIRECTORY")
    if credential_dir:
        credential = Path(credential_dir)/"deepseek.key"
        if not credential.is_absolute():
            raise ValueError("Hosted preview credential directory must be absolute")
        if credential.exists():
            if key or env.get("FOMO_RESEARCH_PROVIDER") != "deepseek":
                raise ValueError("Use only the DeepSeek service credential with the DeepSeek provider")
            try:
                if not credential.is_file() or credential.is_symlink():
                    raise ValueError
                with credential.open("rb") as handle:
                    key = handle.read(1025).decode("ascii").strip()
                if not 1 <= len(key) <= 1024 or any(not 33 <= ord(char) <= 126 for char in key):
                    raise ValueError
            except (OSError,ValueError,UnicodeError):
                raise ValueError("Hosted preview credential is unreadable or invalid") from None
    if credential_dir:
        coingecko_credential = Path(credential_dir)/"coingecko.key"
        if coingecko_credential.exists():
            if env.get("COINGECKO_API_KEY") or env.get("COINGECKO_DEMO_API_KEY"):
                raise ValueError("Use only the hosted CoinGecko service credential")
            try:
                if not coingecko_credential.is_file() or coingecko_credential.is_symlink():
                    raise ValueError
                with coingecko_credential.open("rb") as handle:
                    cg_key = handle.read(1025).decode("ascii").strip()
                if not 1 <= len(cg_key) <= 1024 or any(not 33 <= ord(char) <= 126 for char in cg_key):
                    raise ValueError
            except (OSError,ValueError,UnicodeError):
                raise ValueError("Hosted CoinGecko credential is unreadable or invalid") from None
            settings["coingecko_key"] = cg_key
    if bool(key) != bool(env.get("FOMO_RESEARCH_MODEL")):
        raise ValueError("Set both hosted preview model settings or leave both unset")
    if key:
        settings["model_key"] = key
    return settings


if __name__ == "__main__":
    api_key = os.getenv("COINGECKO_API_KEY")
    demo_key = os.getenv("COINGECKO_DEMO_API_KEY")
    if api_key and demo_key:
        raise SystemExit("Set only one CoinGecko key: COINGECKO_API_KEY or COINGECKO_DEMO_API_KEY")
    try:
        preview = hosted_preview_settings(os.environ)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    settings = {
        "paper_db":os.getenv("FOMO_PAPER_DB"),"journal_db":os.getenv("FOMO_JOURNAL_DB"),
        "model_key":os.getenv("FOMO_RESEARCH_API_KEY"),"model":os.getenv("FOMO_RESEARCH_MODEL"),
        "demo_key":demo_key,"model_provider":os.getenv("FOMO_RESEARCH_PROVIDER") or "openai",
    }
    api_key = preview.pop("coingecko_key",api_key)
    settings.update(preview)
    serve(api_key,os.getenv("SOLANA_RPC_URL",DEFAULT_RPC),**settings)
