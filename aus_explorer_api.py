#!/usr/bin/env python3
"""Read-only JSON-RPC proxy for the AusCash explorer (stdlib only).
Listens on 127.0.0.1:8081; put nginx (HTTPS) in front of it.
Env: AUS_RPC_URL, AUS_RPC_USER, AUS_RPC_PASS, ALLOW_ORIGIN, POOL_URL"""
import base64, json, os, time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

RPC = os.environ.get("AUS_RPC_URL", "http://127.0.0.1:8332")
AUTH = "Basic " + base64.b64encode(f'{os.environ.get("AUS_RPC_USER","")}:{os.environ.get("AUS_RPC_PASS","")}'.encode()).decode()
ORIGIN = os.environ.get("ALLOW_ORIGIN", "https://YOURUSER.github.io")
POOL = os.environ.get("POOL_URL", "http://139.84.198.41:2016")
POOL_OK = {"global_stats", "local_stats", "recent_blocks", "current_payouts", "version_signaling"}
# method -> cache seconds. No wallet, no peer IPs, nothing that changes state.
ALLOW = {"getblockchaininfo": 10, "getnetworkinfo": 30, "getmempoolinfo": 10, "getmininginfo": 15,
         "getrawmempool": 10, "getblockhash": 30, "getblock": 300, "getrawtransaction": 60,
         "getblockcount": 5, "getdifficulty": 15}
cache = {}

def call(m, p):
    if m not in ALLOW or not isinstance(p, list):
        return {"error": {"message": "method not allowed"}}
    k = m + json.dumps(p)
    hit = cache.get(k)
    if hit and hit[0] > time.time():
        return hit[1]
    req = urllib.request.Request(RPC, json.dumps({"jsonrpc": "1.0", "id": 1, "method": m, "params": p}).encode(),
                                 {"Content-Type": "application/json", "Authorization": AUTH})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=20))
    except urllib.error.HTTPError as e:  # node returns RPC errors with HTTP 500
        try: r = json.loads(e.read())
        except Exception: return {"error": {"message": "node rejected the request"}}
    except Exception:
        return {"error": {"message": "node unreachable"}}
    out = {"result": r.get("result"), "error": r.get("error")}
    if not out["error"]:
        if len(cache) > 5000: cache.clear()
        cache[k] = (time.time() + ALLOW[m], out)
    return out

class H(BaseHTTPRequestHandler):
    def send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        for k, v in {"Content-Type": "application/json", "Access-Control-Allow-Origin": ORIGIN,
                     "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
                     "Vary": "Origin", "Content-Length": str(len(b))}.items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def do_OPTIONS(self): self.send({})

    def do_POST(self):
        if self.path != "/rpc": return self.send({"error": {"message": "not found"}}, 404)
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
        except Exception:
            return self.send({"error": {"message": "bad request"}}, 400)
        one = lambda q: call(q.get("method"), q.get("params", [])) if isinstance(q, dict) else {"error": {"message": "bad request"}}
        self.send([one(q) for q in body[:60]] if isinstance(body, list) else one(body))

    def do_GET(self):
        e = self.path.strip("/").split("/")
        if len(e) != 2 or e[0] != "p2pool" or e[1] not in POOL_OK: return self.send({"error": {"message": "not found"}}, 404)
        k = "pool" + e[1]; hit = cache.get(k)
        if not hit or hit[0] < time.time():
            try: hit = (time.time() + 10, json.load(urllib.request.urlopen(f"{POOL}/{e[1]}", timeout=10))); cache[k] = hit
            except Exception: return self.send({"error": {"message": "pool unreachable"}}, 502)
        self.send(hit[1])

    def log_message(self, *a): pass

ThreadingHTTPServer(("127.0.0.1", 8081), H).serve_forever()
