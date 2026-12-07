import unittest
from urllib.error import URLError

from terminal import MAINNET, POOLS, PROGRAMS, PUBLIC_POOLS, address, current_view, discover, pools


MINT = "So11111111111111111111111111111111111111112"
POOL = "11111111111111111111111111111111"
RPC = "https://rpc.example"


def provider_payload():
    return {
        "data":[{
            "type":"pool","id":"solana_"+POOL,
            "attributes":{"address":POOL,"name":"Native SOL","reserve_in_usd":"1250.60","volume_usd":{"h24":"42"}},
            "relationships":{"base_token":{"data":{"id":"solana_"+MINT}}},
        }],
    }


class ChartHistoryTest(unittest.TestCase):
    NOW = 1796600000

    def series(self, rows):
        return {"meta":{"base":{"address":MINT}},
                "data":{"type":"ohlcv_request_response","attributes":{"ohlcv_list":rows}}}

    def test_exact_pool_url_and_single_closed_candle(self):
        from terminal import fetch_chart
        from urllib.parse import parse_qs,urlsplit
        anchor = self.NOW//900*900
        row = [anchor-900,1.,3.,.5,2.,10.]
        incomplete = [anchor,1.,3.,.5,2.,10.]
        calls = []
        def request(url, headers):
            calls.append((url,headers))
            return self.series([incomplete,row,row])
        result = fetch_chart(POOL,MINT,"15m",None,self.NOW,None,None,request)
        self.assertEqual(result,{"pool":POOL,"timeframe":"15m","candles":[row],
                                 "source":"GeckoTerminal","next_before":None,"forming_candle":incomplete})
        url, headers = calls[0]
        self.assertEqual(urlsplit(url).netloc,"api.geckoterminal.com")
        self.assertEqual(urlsplit(url).path,f"/api/v2/networks/solana/pools/{POOL}/ohlcv/minute")
        self.assertEqual(parse_qs(urlsplit(url).query),
                         {"aggregate":["15"],"limit":["120"],"currency":["usd"],"token":[MINT],
                          "include_empty_intervals":["false"]})
        self.assertEqual(headers,{"Accept":"application/json;version=20230203"})

    def test_pro_paging_uses_oldest_minus_one(self):
        from terminal import CHART_PAGE,fetch_chart
        from urllib.parse import parse_qs,urlsplit
        anchor = self.NOW//300*300
        raw = [[anchor-(i+2)*300,1.,3.,.5,2.,10.] for i in range(CHART_PAGE)]
        def request(url, headers):
            parts=urlsplit(url)
            self.assertEqual(parts.netloc,"pro-api.coingecko.com")
            self.assertTrue(parts.path.endswith("/ohlcv/minute"))
            self.assertEqual(parse_qs(parts.query)["before_timestamp"],[str(anchor-301)])
            self.assertEqual(headers,{"x-cg-pro-api-key":"non-production-test-value"})
            return self.series(raw)
        result = fetch_chart(POOL,MINT,"5m",anchor-301,self.NOW,"non-production-test-value",None,request)
        self.assertEqual(result["candles"],raw[::-1])
        self.assertEqual(result["next_before"],raw[-1][0]-1)
        self.assertNotIn("non-production-test-value",str(result))

    def test_invalid_query_and_unverified_provider_identity_fail_closed(self):
        from terminal import chart_params,fetch_chart
        for query in (f"pool={POOL}&timeframe=2m", f"pool={POOL}&pool={POOL}&timeframe=1h",
                      f"pool={POOL}&timeframe=1h&before=100", f"pool={POOL}&timeframe=1h&unused=1",
                      f"pool={POOL}&timeframe=1h&before={self.NOW}", "pool=%2Fmalicious&timeframe=1h"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                chart_params(query,self.NOW)
        self.assertEqual(chart_params(f"pool={POOL}&timeframe=1d",self.NOW),(POOL,"1d",None))
        invalid=self.series([])
        invalid["meta"]["base"]["address"]=POOL
        with self.assertRaises(ValueError):
            fetch_chart(POOL,MINT,"4h",None,self.NOW,None,None,lambda *_: invalid)

    def test_cache_and_rate_limit_retry_after(self):
        from terminal import ChartHistory
        from urllib.error import HTTPError
        anchor = self.NOW//3600*3600
        elapsed = [1]
        calls = []
        def request(url,headers):
            calls.append(url)
            if len(calls) > 1:
                raise HTTPError(url,429,"fixture",{"Retry-After":"180"},None)
            return self.series([[anchor-3600,1.,3.,.5,2.,10.]])
        chart = ChartHistory(None,None,request,clock=lambda:elapsed[0])
        first = chart.get(POOL,MINT,"1h",None,self.NOW)
        self.assertEqual(first[0],200)
        self.assertEqual(chart.get(POOL,MINT,"1h",None,self.NOW),first)
        self.assertEqual(len(calls),1)
        elapsed[0] += 61
        stale = chart.get(POOL,MINT,"1h",None,self.NOW)
        self.assertTrue(stale[1]["stale"])
        self.assertEqual(stale[1]["candles"],first[1]["candles"])
        elapsed[0] += 119
        self.assertEqual(chart.get(POOL,MINT,"5m",None,self.NOW)[0],503)
        self.assertEqual(len(calls),2)

    def test_live_http_route_validates_pool_and_serves_pinned_assets(self):
        import json
        import queue
        import threading
        import time
        from http.server import ThreadingHTTPServer
        from urllib.error import HTTPError
        from urllib.request import urlopen
        from unittest.mock import patch

        from terminal import serve
        servers = queue.Queue()
        def server_at(addr, handler):
            server = ThreadingHTTPServer(addr, handler)
            servers.put(server)
            return server
        now = int(time.time())
        candle = [now//3600*3600-3600,1.,3.,.5,2.,10.]
        snapshot = {"observed_at":now,"pools":[{"pool":POOL,"mint":MINT,"price":"1","token":{"ticker":"TEST","logo_url":"https://coin-images.coingecko.com/coins/test.png"}}]}
        with (patch("terminal.ThreadingHTTPServer",side_effect=server_at),
              patch("terminal.discover",return_value=snapshot),
              patch("terminal.read_json",return_value=self.series([candle])) as source):
            thread = threading.Thread(target=serve,args=(None,RPC),kwargs={"port":0},daemon=True)
            thread.start()
            server = servers.get(timeout=3)
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                for _ in range(40):
                    try:
                        with urlopen(base+"/api/pools",timeout=1) as result:
                            self.assertEqual(json.load(result)["pools"][0]["pool"],POOL)
                        break
                    except HTTPError as exc:
                        self.assertEqual(exc.code,503)
                        time.sleep(.025)
                else:
                    self.fail("Server worker did not publish a sample")
                for query,code in ((f"pool={MINT}&timeframe=1h",404),(f"pool={POOL}&timeframe=2m",400)):
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(base+"/api/chart?"+query,timeout=1)
                    self.assertEqual(denied.exception.code,code)
                source.assert_not_called()
                for _ in range(2):
                    with urlopen(base+f"/api/chart?pool={POOL}&timeframe=1h",timeout=1) as response:
                        self.assertEqual(response.headers["Cache-Control"],"no-store")
                        self.assertEqual(json.load(response)["candles"],[candle])
                source.assert_called_once()
                for name in ("agent69-chart.js","chart-workspace.js","lightweight-charts-5.2.0.js"):
                    with urlopen(base+"/"+name,timeout=1) as response:
                        self.assertEqual(response.headers.get_content_type(),"text/javascript")
                        self.assertIn("default-src 'self'",response.headers["Content-Security-Policy"])
            finally:
                server.shutdown()
                thread.join(timeout=3)


class ManualAnalysisTest(unittest.TestCase):
    def test_exact_pool_selected_model_cache_and_request_guards(self):
        import json,queue,threading,time
        from http.server import ThreadingHTTPServer
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        from unittest.mock import patch
        from terminal import serve
        servers=queue.Queue()
        def server_at(addr,handler):
            server=ThreadingHTTPServer(addr,handler)
            servers.put(server)
            return server
        now=int(time.time())
        snap={"observed_at":now,"pools":[{"pool":POOL,"mint":MINT,"price":"1","evidence":{"status":"verified"}}]}
        def review_mock(given,key,model,request,provider):
            self.assertEqual([row["pool"] for row in given["pools"]],[POOL])
            self.assertEqual(provider,"deepseek")
            return {"pool":POOL,"model":model,"status":"available","summary":"Evidence-backed.","evidence":{"price":"1"}}
        with (patch("terminal.ThreadingHTTPServer",side_effect=server_at),
              patch("terminal.discover",return_value=snap),
              patch("terminal.review",side_effect=review_mock) as review):
            t=threading.Thread(target=serve,args=(None,RPC),kwargs={"port":0,"model_key":"dummy","model":"deepseek-flash","model_provider":"deepseek","model_budget":12},daemon=True)
            t.start()
            server=servers.get(timeout=3)
            base=f"http://127.0.0.1:{server.server_port}"
            def post(data,origin=base,path="/api/analyze"):
                q=Request(base+path,data=json.dumps(data).encode(),headers={"Origin":origin,"Content-Type":"application/json"})
                with urlopen(q,timeout=2) as resp: return json.load(resp)
            try:
                for _ in range(40):
                    try:
                        with urlopen(base+"/api/pools",timeout=2) as resp: view=json.load(resp)
                        break
                    except HTTPError as exc:
                        self.assertEqual(exc.code,503)
                        time.sleep(.02)
                else: self.fail("Preview did not start")
                self.assertEqual(view["analysis_models"],["deepseek-flash","deepseek-v4-pro"])
                target={"pool":POOL,"model":"deepseek-v4-pro"}
                for payload,origin,expected in ((target,"https://foreign.example",403),(target,"null",403),({"pool":MINT,"model":"deepseek-v4-pro"},base,404),({"pool":POOL,"model":"not-allowed"},base,400),({"pool":"nope","model":"deepseek-flash"},base,400)):
                    with self.assertRaises(HTTPError) as rejected: post(payload,origin)
                    self.assertEqual(rejected.exception.code,expected)
                with self.assertRaises(HTTPError) as rejected: post(target,path="/api/trade")
                self.assertEqual(rejected.exception.code,404)
                self.assertEqual(review.call_count,0)
                self.assertEqual(post(target)["model"],"deepseek-v4-pro")
                self.assertTrue(post(target)["cached"])
                self.assertEqual(review.call_count,1)
                with self.assertRaises(HTTPError) as limited: post({"pool":POOL,"model":"deepseek-flash"})
                self.assertEqual(limited.exception.code,429)
            finally:
                server.shutdown()
                t.join(timeout=3)


class DiscoveryTest(unittest.TestCase):
    def test_fetch_and_verify_evidence(self):
        calls = []

        def request(url, headers=None, body=None):
            calls.append((url, headers, body))
            if url == POOLS+"?include=base_token":
                return provider_payload()
            if body["method"] == "getGenesisHash":
                return {"result":MAINNET}
            self.assertEqual(body["params"][0],[MINT])
            return {"result":{"context":{"slot":42},"value":[{
                "owner":next(iter(PROGRAMS)),
                "data":{"parsed":{"type":"mint","info":{
                    "isInitialized":True,"mintAuthority":None,"freezeAuthority":MINT,
                }}},
            }]}}

        result = discover("mock-credential", RPC, request)
        self.assertEqual(calls[0][1],{"x-cg-pro-api-key":"mock-credential"})
        self.assertTrue(all("x-cg-pro-api-key" not in arguments[1] for arguments in calls[1:]))
        pool = result["pools"][0]
        self.assertEqual(pool["liquidity"],"1250.60")
        self.assertEqual(pool["evidence"],{"status":"verified","slot":42,"mintAuthority":None,"freezeAuthority":MINT})
        self.assertNotIn("mock-credential",str(result))

    def test_rpc_failure_preserves_market_evidence(self):
        def request(url, headers=None, body=None):
            if url==POOLS+"?include=base_token":
                return provider_payload()
            raise URLError("offline")

        self.assertEqual(discover("mock-credential",RPC,request)["pools"][0]["evidence"]["status"],"unavailable")

    def test_screener_distinguishes_market_cap_fdv_and_transaction_counts(self):
        payload = provider_payload()
        payload["data"][0]["attributes"].update(
            pool_created_at="2026-12-04T10:00:00Z",
            fdv_usd="1000",
            price_change_percentage={"h24":"-8"},
            transactions={"h24":{"buys":6,"sells":0}},
        )
        pool = pools(payload)[0]
        self.assertEqual(pool["change_24h"], "-8")
        self.assertEqual(pool["created_at"], "2026-12-04T10:00:00Z")
        self.assertEqual(pool["fdv"], "1000")
        self.assertIsNone(pool["market_cap"])
        self.assertEqual((pool["buys"],pool["sells"]), (6,0))

    def test_public_and_demo_never_forward_credentials_to_rpc(self):
        for key, mode, expected in [(None,"public",{}),("test-demo","demo",{"x-cg-demo-api-key":"test-demo"})]:
            with self.subTest(mode=mode):
                calls=[]
                def request(url, headers=None, body=None):
                    calls.append((url,headers))
                    if url == PUBLIC_POOLS+"?include=base_token":
                        return provider_payload()
                    return {"result":"wrong chain"}
                result = discover(None,RPC,request,demo_key=key)
                self.assertEqual(result["access"],mode)
                self.assertEqual(calls,[(PUBLIC_POOLS+"?include=base_token",expected),(RPC,{"Content-Type":"application/json"})])
                self.assertNotIn("test-demo",str(result))
        with self.assertRaises(ValueError):
            discover("pro",RPC,demo_key="demo")

    def test_last_good_view_expires_and_never_mutates_the_original(self):
        cached = {"observed_at":100, "pools":[]}
        self.assertEqual(current_view(cached,None,120),cached)
        self.assertEqual(current_view(cached,"cooldown",140),{**cached,"stale":True,"status":"cooldown"})
        self.assertNotIn("stale",cached)
        self.assertEqual(current_view(cached,"cooldown",1001),{"error":"cooldown"})
        self.assertEqual(current_view(None,"offline",140),{"error":"offline"})

    def test_address_length_checks_decoded_value(self):
        self.assertEqual(address(MINT),MINT)
        with self.assertRaises(ValueError):
            address("2"*32)




class PublicAnalysisBudgetTests(unittest.TestCase):
    def test_concurrent_reservations_and_next_day(self):
        from concurrent.futures import ThreadPoolExecutor
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from terminal import reserve_public_call
        with TemporaryDirectory() as directory:
            db = Path(directory) / "quota.sqlite3"
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(lambda _: reserve_public_call(db, 86400), range(32)))
            self.assertEqual(sum(results), 16)
            self.assertFalse(reserve_public_call(db, 86400))
            self.assertTrue(reserve_public_call(db, 172800))


if __name__ == "__main__":
    unittest.main()


class ResearchRouteTest(unittest.TestCase):
    def test_server_worker_discovers_and_serves_review(self):
        import json
        import queue
        import threading
        import time
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen
        from unittest.mock import patch

        from terminal import serve

        servers = queue.Queue()
        def server_at(addr, handler):
            server = ThreadingHTTPServer(addr, handler)
            servers.put(server)
            return server

        snapshot = {"observed_at":int(time.time()),"pools":[{"pool":POOL,"mint":MINT,
                    "liquidity":"100","volume_24h":"20","price":"1","token":{"ticker":"TEST","logo_url":"https://coin-images.coingecko.com/coins/test.png"},
                    "evidence":{"status":"verified","mintAuthority":None,"freezeAuthority":None}}]}
        def discover_only(key, rpc_url, *, demo_key=None):
            return snapshot

        for fixture, status in (({"choices":[{"finish_reason":"stop","message":{"role":"assistant",
                                "content":'{"summary":"Observed.","evidence":["price"]}'}}]}, "available"),
                                ({"choices":[{"finish_reason":"stop","message":{"role":"assistant",
                                "content":" "}}]}, "unavailable")):
            with (patch("terminal.ThreadingHTTPServer",side_effect=server_at),
                  patch("terminal.discover",side_effect=discover_only) as discovery,
                  patch("terminal.MintAges.lookup",return_value=None),
                  patch("terminal.read_json",return_value=fixture) as model):
                thread = threading.Thread(target=serve,args=(None,RPC),kwargs={
                    "port":0,"model_key":"fake","model":"deepseek-flash","model_provider":"deepseek"},
                    daemon=True)
                thread.start()
                server = servers.get(timeout=3)
                try:
                    from urllib.error import HTTPError
                    for _ in range(40):
                        try:
                            with urlopen(f"http://127.0.0.1:{server.server_port}/api/pools", timeout=1) as response:
                                self.assertEqual(json.load(response)["research"]["status"],status)
                                break
                        except HTTPError as exc:
                            self.assertEqual(exc.code, 503)
                            time.sleep(.025)
                    else:
                        self.fail("Server worker did not publish a sample")
                    discovery.assert_called_once_with(None,RPC,demo_key=None)
                    self.assertEqual(model.call_args.args[0],"https://api.deepseek.com/chat/completions")
                finally:
                    server.shutdown()
                    thread.join(timeout=3)


class HostedPreviewTest(unittest.TestCase):
    def test_prefix_relative_paths_at_root_and_under_hackathon(self):
        from pathlib import Path
        from urllib.parse import urljoin
        from html.parser import HTMLParser
        import re
        class Assets(HTMLParser):
            targets=[]
            def handle_starttag(self, tag, attributes):
                attrs=dict(attributes)
                if tag=="link" and attrs.get("rel")=="stylesheet": self.targets.append(attrs["href"])
                if tag=="script" and "src" in attrs: self.targets.append(attrs["src"])
                if tag=="a" and attrs.get("class")=="brand": self.targets.append(attrs["href"])
        parser=Assets()
        root=Path(__file__).parent
        parser.feed((root/"index.html").read_text(encoding="utf-8"))
        fetches=re.findall(r'fetch\("([^"]+)"\)',(root/"app.js").read_text(encoding="utf-8"))
        self.assertEqual(fetches,["./api/pools"])
        for prefix in ("","hackathon/"):
            base="https://preview.invalid/"+prefix
            self.assertEqual([urljoin(base,target) for target in parser.targets+fetches],
                             [base+path for path in ("styles.css","lightweight-charts-5.2.0.js",
                                                     "agent69-chart.js","chart-workspace.js","app.js","","api/pools")])

    def test_hosted_coingecko_credential_cannot_be_mixed_with_environment_key(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from terminal import hosted_preview_settings
        with TemporaryDirectory() as directory:
            (Path(directory)/"coingecko.key").write_text("test-key",encoding="ascii")
            config={"FOMO_HOSTED_PREVIEW":"1","CREDENTIALS_DIRECTORY":directory}
            self.assertEqual(hosted_preview_settings(config)["coingecko_key"],"test-key")
            with self.assertRaises(ValueError):
                hosted_preview_settings({**config,"COINGECKO_DEMO_API_KEY":"not-combined"})

    def test_hosted_config_rejects_external_rpc_state_and_bad_budget(self):
        from terminal import hosted_preview_settings
        config={"FOMO_HOSTED_PREVIEW":"1"}
        self.assertEqual(hosted_preview_settings({}),{})
        self.assertEqual(hosted_preview_settings(config),{"model_budget":12,"port":8765})
        self.assertEqual(hosted_preview_settings({**config,"FOMO_PREVIEW_MODEL_BUDGET":"24"}),{"model_budget":24,"port":8765})
        for changes in ({"SOLANA_RPC_URL":"https://example.invalid"},{"FOMO_JOURNAL_DB":"path"},
                        {"FOMO_PAPER_DB":"path"},{"FOMO_PREVIEW_MODEL_BUDGET":"00"},
                        {"FOMO_PREVIEW_MODEL_BUDGET":"25"},{"FOMO_RESEARCH_MODEL":"deepseek-flash"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                hosted_preview_settings({**config,**changes})


    def test_preview_dedicated_state_credential_and_port(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from terminal import hosted_preview_settings
        config={"FOMO_HOSTED_PREVIEW":"1","FOMO_PREVIEW_PORT":"8795"}
        self.assertEqual(hosted_preview_settings(config)["port"],8795)
        for port in ("80","8800","08795","abcd"):
            with self.assertRaises(ValueError):
                hosted_preview_settings({**config,"FOMO_PREVIEW_PORT":port})
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            creds=root/"credentials"
            creds.mkdir()
            (creds/"deepseek.key").write_text("synthetic-test-only\n",encoding="ascii")
            with patch("terminal.PREVIEW_STATE",str(root)):
                config.update(STATE_DIRECTORY=str(root),CREDENTIALS_DIRECTORY=str(creds),
                              FOMO_RESEARCH_PROVIDER="deepseek",FOMO_RESEARCH_MODEL="deepseek-flash")
                result=hosted_preview_settings(config)
                self.assertEqual(result["model_key"],"synthetic-test-only")
                self.assertEqual(result["paper_db"],str(root/"paper.sqlite3"))
                self.assertEqual(result["journal_db"],str(root/"journal.sqlite3"))
                with self.assertRaises(ValueError):
                    hosted_preview_settings({**config,"STATE_DIRECTORY":str(creds)})
                with self.assertRaises(ValueError):
                    hosted_preview_settings({**config,"FOMO_RESEARCH_API_KEY":"other-synthetic-test"})
                self.assertEqual(hosted_preview_settings({**config,"FOMO_HOSTED_PREVIEW":"0"}),{})

    def test_preview_attempts_are_interest_gated_and_keep_timestamp_after_budget(self):
        from terminal import review_tick
        calls=[]
        state={"attempts":0,"until":0,"last_success":None,"result":None}
        def request():
            calls.append(True)
            if len(calls)>1:
                raise ValueError("synthetic unsuccessful attempt")
            return {"status":"available","observed_at":123,"summary":"fixture"}
        self.assertEqual(review_tick(state,0,2,None,request)["status"],"waiting_for_preview_viewer")
        self.assertEqual(calls,[])
        self.assertEqual(review_tick(state,1,2,0,request)["observed_at"],123)
        self.assertEqual(review_tick(state,200,2,0,request)["observed_at"],123)
        self.assertEqual(len(calls),1)
        self.assertEqual(review_tick(state,901,2,0,request)["refresh_status"],"waiting_for_preview_viewer")
        last=review_tick(state,902,2,901,request)
        self.assertEqual(last["observed_at"],123)
        self.assertEqual(last["refresh_status"],"preview_budget_exhausted")
        self.assertEqual(review_tick(state,1900,2,1899,request),last)
        self.assertEqual(len(calls),2)

class TokenIdentityTest(unittest.TestCase):
    LOGO="https://coin-images.coingecko.com/coins/images/1/thumb/asset.png"

    @staticmethod
    def identity(mint,ticker,logo):
        return {"id":"solana_"+mint,"type":"token","attributes":{
            "address":mint,"symbol":ticker,"image_url":logo}}

    def test_discovery_joins_only_exact_base_mint_and_rejects_bad_logo_hosts(self):
        data=provider_payload()
        data["included"]=[self.identity(POOL,"WRONG",self.LOGO),
                          self.identity(MINT,"RIGHT","https://coin-images.coingecko.com@other.example/asset.png")]
        self.assertEqual(pools(data)[0]["token"],{"ticker":"RIGHT","logo_url":None})
        data["included"][1]=self.identity(MINT,"RIGHT",self.LOGO)
        self.assertEqual(pools(data)[0]["token"]["logo_url"],self.LOGO)
        data["included"].append(self.identity(MINT,"DUPLICATE",self.LOGO))
        self.assertNotIn("token",pools(data)[0])

    def test_historical_mint_uses_cached_batch_without_ticker_match(self):
        from terminal import TokenIdentities
        calls=[]
        def get(url,headers):
            calls.append((url,headers))
            return {"data":[self.identity(MINT,"OLD",self.LOGO),self.identity(POOL,"WRONG",self.LOGO)]}
        cache=TokenIdentities("test-key",None,get,clock=lambda:100)
        for _ in range(2):
            old={"pool":POOL,"mint":MINT,"status":"available"}
            snap={"pools":[],"journal":{"decisions":[old]}}
            cache.add(snap)
            self.assertEqual(old["token"],{"ticker":"OLD","logo_url":self.LOGO})
        self.assertEqual(len(calls),1)
        self.assertTrue(calls[0][0].endswith("/tokens/multi/"+MINT))

    def test_missing_metadata_is_safe_and_rate_limited(self):
        from terminal import TokenIdentities
        calls=[]
        def get(url,headers):
            calls.append(url)
            raise URLError("offline")
        cache=TokenIdentities(None,None,get,clock=lambda:100)
        row={"pool":POOL,"mint":MINT,"name":"SAMPLE / SOL"}
        snap={"pools":[row]}
        cache.add(snap)
        cache.add(snap)
        self.assertNotIn("token",row)
        self.assertEqual(len(calls),1)

    def test_dex_logo_requires_exact_solana_base_and_sends_no_key(self):
        from terminal import TokenIdentities
        logo="https://cdn.dexscreener.com/cms/images/exact.png"
        calls=[]
        def get(url,headers):
            calls.append((url,headers))
            return [{"chainId":"base","baseToken":{"address":MINT},"info":{"imageUrl":self.LOGO}},
                    {"chainId":"solana","baseToken":{"address":POOL},"quoteToken":{"address":MINT},
                     "info":{"imageUrl":self.LOGO}},
                    {"chainId":"solana","baseToken":{"address":MINT},"info":{"imageUrl":logo}}]
        row={"pool":POOL,"mint":MINT,"token":{"ticker":"RIGHT","logo_url":None}}
        cache=TokenIdentities("do-not-forward",None,get,clock=lambda:100)
        cache.add({"pools":[row]})
        self.assertEqual(row["token"],{"ticker":"RIGHT","logo_url":logo})
        self.assertEqual(calls,[("https://api.dexscreener.com/tokens/v1/solana/"+MINT,{})])

class MintAgeTest(unittest.TestCase):
    def test_verified_mint_initialization_with_bounded_cache(self):
        from terminal import MintAges
        calls=[]
        now=1700000000
        def get(url,headers,body):
            method=body["method"];calls.append(method)
            if method=="getSignaturesForAddress":
                self.assertEqual(body["params"][0],MINT)
                return {"result":[{"signature":"A"*88,"err":None}]}
            step={"programId":next(iter(PROGRAMS)),"parsed":{"type":"initializeMint2","info":{"mint":MINT}}}
            return {"result":{"blockTime":now-90,"meta":{"err":None,"innerInstructions":[{"instructions":[step]}]},
                              "transaction":{"message":{"instructions":[]}}}}
        proof=MintAges(RPC,get)
        for _ in range(2):
            row={"mint":MINT,"pool":POOL,"created_at":"not token age","evidence":{"status":"verified"}}
            proof.apply({"observed_at":now,"pools":[row]})
            self.assertEqual(row["token_created_at"],now-90)
        self.assertEqual(calls,["getSignaturesForAddress","getTransaction"])

    def test_pool_timestamp_and_repeated_archive_cursor_never_become_mint_age(self):
        from terminal import MintAges
        calls=[]
        def get(url,headers,body):
            calls.append(body["method"])
            return {"result":[{"signature":"A"*88,"err":None}]*50}
        row={"mint":MINT,"pool":POOL,"created_at":"2026-12-01T01:00:00Z","evidence":{"status":"verified"}}
        MintAges(RPC,get).apply({"observed_at":1700000000,"pools":[row]})
        self.assertNotIn("token_created_at",row)
        self.assertEqual(calls,["getSignaturesForAddress","getSignaturesForAddress"])

    def test_mint_age_pages_and_validates_the_creation_instruction(self):
        from terminal import MintAges
        seen=[]
        def get(url,headers,body):
            method=body["method"]
            args=body["params"]
            seen.append(method)
            if method=="getSignaturesForAddress":
                if args[1].get("before") is None:
                    return {"result":[{"signature":"A"*88,"err":None}]*50}
                self.assertEqual(args[1]["before"],"A"*88)
                return {"result":[{"signature":"B"*88,"err":None}]}
            self.assertEqual(args[0],"B"*88)
            return {"result":{"blockTime":100,"meta":{"err":None},"transaction":{"message":{"instructions":[
                {"programId":next(iter(PROGRAMS)),"parsed":{"type":"initializeMint2","info":{"mint":MINT}}}
            ]}}}}
        self.assertEqual(MintAges(RPC,get).lookup(MINT,200),100)
        self.assertEqual(seen,["getSignaturesForAddress","getSignaturesForAddress","getTransaction"])

class SupplyEstimateTest(unittest.TestCase):
    def test_total_supply_estimate_is_scaled_with_exact_decimal_precision(self):
        from terminal import supply_estimate
        value={"data":{"parsed":{"info":{"supply":"1234567890","decimals":6}}}}
        self.assertEqual(supply_estimate(value,"0.01"),"12.34567890")
        self.assertIsNone(supply_estimate(value,None))
        self.assertIsNone(supply_estimate(value,"NaN"))
        value["data"]["parsed"]["info"]["supply"]="18446744073709551616"
        self.assertIsNone(supply_estimate(value,"0.01"))
