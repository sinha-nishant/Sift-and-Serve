import json, ssl, sys, time, urllib.request, urllib.error
CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
env = dict(l.split("=", 1) for l in open("/Users/nishantsinha/Projects/Recipes/.env").read().splitlines() if "=" in l and not l.startswith("#"))
KEY = env["AI_GATEWAY_API_KEY"].strip().strip('"').strip("'")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["grams_per_cup", "source_url", "basis"],
          "properties": {"grams_per_cup": {"type": "number"}, "source_url": {"type": "string"}, "basis": {"type": "string"}}}
def ask(item, with_format=True):
    body = {"model": "anthropic/claude-haiku-5.5", "max_tokens": 2000,
            "messages": [{"role": "system", "content": "You find how many grams one US cup (236.6 ml) of a baking liquid weighs. Search the web, prefer baking sources (King Arthur, manufacturer pages, USDA). Return grams_per_cup, the source URL you relied on, and a one-line basis. If you find only a density in g/ml, multiply by 236.6."},
                         {"role": "user", "content": item}],
            "tools": [{"type": "vercel:parallel_search", "config": {"mode": "fast"}}], "tool_choice": "required"}
    if with_format: body["response_format"] = {"type": "json_schema", "json_schema": {"name": "lookup", "strict": True, "schema": SCHEMA}}
    req = urllib.request.Request("https://ai-gateway.vercel.sh/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "authorization": "Bearer " + KEY})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=120, context=CTX) as r: resp = json.load(r)
    except urllib.error.HTTPError as e:
        return {"http": e.code, "body": e.read().decode()[:800]}
    m = resp["choices"][0]["message"]
    return {"s": round(time.time() - t, 1), "content": m.get("content"), "usage": resp.get("usage"),
            "gw": (resp.get("provider_metadata") or {}).get("gateway", {}).get("gatewayToolCalls") if isinstance(resp.get("provider_metadata"), dict) else None,
            "keys": list(resp.keys())}
for item in sys.argv[1:]:
    print(item, json.dumps(ask(item), indent=1)[:1500])
