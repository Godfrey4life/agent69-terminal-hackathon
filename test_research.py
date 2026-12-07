import json
import unittest

from research import ENDPOINT, review


class ResearchTest(unittest.TestCase):
    def test_review_cites_supplied_fields_and_omits_provider_identity_data(self):
        snapshot = {"observed_at":42,"pools":[{"pool":"pool","mint":"mint","name":"untrusted",
                    "liquidity":"100","volume_24h":"20","price":"1","evidence":{
                        "status":"verified","mintAuthority":None,"freezeAuthority":"authority",
                    }}]}

        def request(url, headers, body):
            self.assertEqual(url,ENDPOINT)
            self.assertEqual(headers["Authorization"],"Bearer test")
            self.assertFalse(body["store"])
            self.assertTrue(body["text"]["format"]["strict"])
            self.assertNotIn("untrusted",body["input"])
            return {"status":"completed","output":[{"type":"message","content":[{"type":"output_text",
                    "text":json.dumps({"summary":"An active freeze authority is present.",
                                       "evidence":["freeze_authority"]})}]}]}

        result = review(snapshot,"test","test-model",request)
        self.assertEqual(result["evidence"],{"freeze_authority":True})
        self.assertEqual(result["observed_at"],42)
        self.assertEqual(result["mint"],"mint")

    def test_rejects_duplicate_missing_only_and_invalid_evidence(self):
        observation = {"observed_at":42,"pools":[{"pool":"pool","mint":"mint",
                       "liquidity":None,"volume_24h":"20","price":"1",
                       "evidence":{"status":"verified","mintAuthority":None,"freezeAuthority":None}}]}
        for evidence in [["liquidity"],["price","price"],[{"field":"price"}],["not_supplied"]]:
            with self.subTest(evidence=evidence):
                def request(*args):
                    msg = {"summary":"Review","evidence":evidence}
                    return {"status":"completed","output":[{"type":"message","content":[
                        {"type":"output_text","text":json.dumps(msg)}]}]}
                with self.assertRaises(ValueError):
                    review(observation,"fixture","example-model",request)


DEEPSEEK_SNAPSHOT = {"observed_at":42,"pools":[{"pool":"pool","mint":"mint","name":"ignored",
                    "liquidity":"100","volume_24h":"20","price":"1","evidence":{
                       "status":"verified","mintAuthority":None,"freezeAuthority":"authority"}}]}


class DeepSeekTest(unittest.TestCase):
    def test_fixed_host_json_prompt_and_strict_evidence(self):
        from research import DEEPSEEK_ENDPOINT

        def request(url, headers, body):
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(url, DEEPSEEK_ENDPOINT)
            self.assertEqual(headers["Authorization"], "Bearer fake")
            self.assertEqual(body["response_format"], {"type":"json_object"})
            self.assertIn("Example JSON:", body["messages"][0]["content"])
            self.assertEqual(body["thinking"], {"type":"disabled"})
            self.assertEqual(body["max_tokens"], 500)
            self.assertFalse(body["stream"])
            self.assertNotIn("ignored", body["messages"][1]["content"])
            return {"choices":[{"finish_reason":"stop","message":{"role":"assistant",
                     "content":'{"summary":"Freeze authority present.","evidence":["freeze_authority"]}'}}]}

        result = review(DEEPSEEK_SNAPSHOT,"fake","deepseek-flash",request,provider="deepseek")
        self.assertEqual(result["evidence"], {"freeze_authority":True})
        self.assertEqual(result["observed_at"], 42)

    def test_no_provider_switch_on_invalid_content(self):
        cases = [
            ("length", '{"summary":"Review","evidence":["price"]}'),
            ("stop", "  "),
            ("stop", '{"summary":"First","summary":"Second","evidence":["price"]}'),
            ("stop", '{"summary":"Review","evidence":["unknown"]}'),
            ("stop", '{"summary":"Review","evidence":["price"],"extra":true}'),
            ("stop", "x"*4097),
            ("stop", "["*1500 + "]"*1500),
        ]
        for finish, content in cases:
            with self.subTest(finish=finish, prefix=content[:30]):
                calls = []
                def request(url, *_):
                    calls.append(url)
                    return {"choices":[{"finish_reason":finish,
                                "message":{"role":"assistant","content":content}}]}
                with self.assertRaises(ValueError):
                    review(DEEPSEEK_SNAPSHOT,"fake","deepseek-flash",request,provider="deepseek")
                self.assertEqual(calls, ["https://api.deepseek.com/chat/completions"])

    def test_only_closed_vocabulary_recommendations_are_emitted(self):
        def req_for(value):
            def provider(url,headers,body):
                return {"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps(
                    {"summary":"Sufficient for follow-up only.","evidence":["price"],"recommendation":value}
                )}}]}
            return provider
        for valid in ("watch","neutral","insufficient_evidence"):
            self.assertEqual(review(DEEPSEEK_SNAPSHOT,"fake","deepseek-flash",req_for(valid),provider="deepseek")["recommendation"],valid)
        for invalid in ("buy","sell",True,None,[]):
            with self.assertRaises(ValueError):
                review(DEEPSEEK_SNAPSHOT,"fake","deepseek-flash",req_for(invalid),provider="deepseek")

    def test_invalid_provider_and_model_never_call_network(self):
        def request(*_):
            self.fail("Unexpected provider request")
        for provider, model in (("https://example.invalid","deepseek-flash"),
                                ("deepseek","unsupported")):
            with self.assertRaises(ValueError):
                review(DEEPSEEK_SNAPSHOT,"fake",model,request,provider=provider)
