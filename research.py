"""Optional model review with pool-scoped evidence references."""

import json
import re

ENDPOINT = "https://api.openai.com/v1/responses"
DEEPSEEK_ENDPOINT = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODELS = {"deepseek-flash", "deepseek-v4-pro"}
FIELDS = ("liquidity","volume_24h","price","mint_status","mint_authority","freeze_authority")
SCHEMA = {
    "type": "object",
    "properties": {
        "recommendation": {"type":"string","enum":["watch","neutral","insufficient_evidence"]},
        "summary": {"type":"string"},
        "evidence": {"type":"array", "items":{"type":"string", "enum":FIELDS}},
    },
    "required": ["recommendation","summary","evidence"],
    "additionalProperties": False,
}
INSTRUCTIONS = (
    "Review a single Solana pool for research. Use only supplied observations. "
    "Return JSON keys recommendation, summary and evidence. Recommendation is watch (research follow-up only), neutral, or insufficient_evidence. Summary is at most 500 characters. "
    "Evidence is a nonempty list of field names used in the summary. "
    "Explain material data gaps. Do not predict returns, suggest trades, or state that a token is safe."
)


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate model response field")
    return obj


def review(snapshot, key, model, request, *, provider="openai"):
    if provider not in ("openai", "deepseek"):
        raise ValueError("Invalid research provider")
    if provider == "deepseek" and model not in DEEPSEEK_MODELS:
        raise ValueError("Unsupported DeepSeek research model")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",model):
        raise ValueError("Invalid model configuration")
    verified = [row for row in snapshot["pools"] if row["evidence"]["status"]=="verified"]
    pool = verified[(snapshot["observed_at"] // 300) % len(verified)] if verified else None
    if pool is None:
        return {"status":"insufficient_mint_evidence"}
    mint = pool["evidence"]
    evidence = dict(zip(FIELDS,(pool["liquidity"],pool["volume_24h"],pool["price"],mint["status"],
                               bool(mint["mintAuthority"]),bool(mint["freezeAuthority"]))))
    headers = {"Authorization":"Bearer "+key,"Content-Type":"application/json"}
    if provider == "deepseek":
        example = ' Example JSON: {"recommendation":"neutral","summary":"Liquidity was observed.","evidence":["liquidity"]}.'
        response = request(DEEPSEEK_ENDPOINT, headers, {
            "model":model,"messages":[{"role":"system","content":INSTRUCTIONS+example},
                                    {"role":"user","content":json.dumps(evidence)}],
            "response_format":{"type":"json_object"},"max_tokens":500,
            "thinking":{"type":"disabled"},"stream":False,
        })
        choices = response.get("choices")
        if (not isinstance(choices,list) or len(choices)!=1
                or choices[0].get("finish_reason")!="stop"
                or not isinstance(choices[0].get("message"),dict)
                or choices[0]["message"].get("role")!="assistant"
                or choices[0]["message"].get("tool_calls")):
            raise ValueError("DeepSeek response incomplete")
        content = choices[0]["message"].get("content")
    else:
        response = request(ENDPOINT,headers,
                           {"model":model,"instructions":INSTRUCTIONS,"input":json.dumps(evidence),
                            "max_output_tokens":500,"store":False,
                            "text":{"format":{"type":"json_schema","name":"fomo_review","strict":True,"schema":SCHEMA}}})
        parts = [part["text"] for item in response["output"] if item.get("type")=="message"
                 for part in item["content"] if part.get("type")=="output_text"]
        if response.get("status")!="completed" or len(parts)!=1:
            raise ValueError("Model response incomplete")
        content = parts[0]
    if not isinstance(content,str) or not content.strip() or len(content)>4096:
        raise ValueError("Invalid model response size")
    try:
        result = json.loads(content,object_pairs_hook=unique_object)
    except RecursionError as exc:
        raise ValueError("Model response too deeply nested") from exc
    if not isinstance(result,dict) or set(result) not in ({"summary","evidence"},{"recommendation","summary","evidence"}):
        raise ValueError("Invalid model response")
    summary, refs = result["summary"], result["evidence"]
    if (not isinstance(summary,str) or not summary.strip() or len(summary)>500 or not isinstance(refs,list)
            or not 1<=len(refs)<=len(FIELDS)
            or any(not isinstance(ref,str) or ref not in FIELDS for ref in refs)
            or len(set(refs)) != len(refs)
            or not any(evidence[ref] is not None for ref in refs)):
        raise ValueError("Invalid model evidence references")
    recommendation = result.get("recommendation")
    if "recommendation" in result and recommendation not in ("watch","neutral","insufficient_evidence"):
        raise ValueError("Invalid research recommendation")
    return {"status":"available","recommendation":recommendation,"model":model,"pool":pool["pool"],"mint":pool["mint"],
            **({"token":pool["token"]} if pool.get("token") else {}),
            "observed_at":snapshot["observed_at"],
            "summary":summary.strip(),"evidence":{ref:evidence[ref] for ref in refs}}
