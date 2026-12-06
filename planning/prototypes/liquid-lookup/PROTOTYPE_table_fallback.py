import json, ssl, sys, urllib.request
CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
env = dict(l.split("=", 1) for l in open("/Users/nishantsinha/Projects/Recipes/.env").read().splitlines() if "=" in l and not l.startswith("#"))
KEY = env["AI_GATEWAY_API_KEY"].strip().strip('"').strip("'")
names = [e["item"] for e in json.load(open("/Users/nishantsinha/Projects/Recipes/.scratch/recipes-v1/research/king-arthur-weight-chart.json"))]
schema = {"type": "object", "additionalProperties": False, "required": ["match", "why"], "properties": {"match": {"type": "string", "enum": names}, "why": {"type": "string"}}}
for item in sys.argv[1:]:
    body = {"model": "anthropic/claude-haiku-5.5", "max_tokens": 1500,
            "messages": [{"role": "system", "content": "Pick the chart ingredient whose weight per cup is most similar to the given baking ingredient. If the chart lists the same ingredient (any wording), pick that. Otherwise pick by similar texture and density, not similar name."},
                         {"role": "user", "content": item}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "m", "strict": True, "schema": schema}}}
    req = urllib.request.Request("https://ai-gateway.vercel.sh/v1/chat/completions", data=json.dumps(body).encode(), headers={"content-type": "application/json", "authorization": "Bearer " + KEY})
    with urllib.request.urlopen(req, timeout=120, context=CTX) as r: resp = json.load(r)
    m = json.loads(resp["choices"][0]["message"]["content"]); e = next(x for x in json.load(open("/Users/nishantsinha/Projects/Recipes/.scratch/recipes-v1/research/king-arthur-weight-chart.json")) if x["item"] == m["match"])
    print(item, "→", e, "|", m["why"], "| $", resp["usage"].get("cost"))
