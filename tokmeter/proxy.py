"""tokmeter — proxy compatible OpenAI qui mesure la conso de tokens, avec dashboard live.

Pointe le base_url de ton client sur http://<host>:<port>/<provider>/v1
(ex. http://localhost:8000/ovh/v1 ou /scw/v1) et envoie une clé bidon : le proxy
relaie vers le vrai fournisseur (clé injectée côté serveur), lit l'`usage` de chaque
réponse, calcule le coût et pousse l'événement vers le dashboard comparatif.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from .config import load_providers
from .pricing import Pricing
from .store import Store, start_of_today

load_dotenv()

DASHBOARD = Path(__file__).parent / "dashboard" / "index.html"
# endpoints qui produisent une conso mesurable (les autres, ex. /models, sont juste relayés)
METERED = ("completions", "embeddings")

app = FastAPI(title="tokmeter")

PROVIDERS = load_providers()
pricing = Pricing(PROVIDERS)
store = Store(os.environ.get("TOKMETER_DB", "tokmeter.db"))
client: httpx.AsyncClient | None = None


# ------------------------------------------------------------------ hub SSE
class Hub:
    """Diffuse chaque nouvel appel enregistré aux dashboards connectés (SSE)."""

    def __init__(self):
        self.subscribers: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    async def publish(self, event: dict) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


hub = Hub()


@app.on_event("startup")
async def _startup():
    global client
    client = httpx.AsyncClient(timeout=None)
    await pricing.refresh()


@app.on_event("shutdown")
async def _shutdown():
    if client:
        await client.aclose()


# ------------------------------------------------------------------ helpers
def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _estimate_tokens(text: str) -> int:
    return max(1, round(len(text) / 4)) if text else 0


def _estimate_prompt_tokens(payload: dict) -> int:
    total = 0
    for m in payload.get("messages", []) or []:
        content = m.get("content")
        if isinstance(content, str):
            total += _estimate_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    total += _estimate_tokens(part.get("text", ""))
    return total


async def _record(prefix, model, endpoint, usage, latency_ms, status,
                  stream, payload=None, content_acc=None) -> dict:
    estimated = 0
    if usage:
        tok_in = int(usage.get("prompt_tokens") or 0)
        tok_out = int(usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (tok_in + tok_out))
    else:
        # fallback (rare : OVH/vLLM renvoient l'usage via stream_options.include_usage)
        estimated = 1
        tok_in = _estimate_prompt_tokens(payload) if payload else 0
        tok_out = _estimate_tokens("".join(content_acc)) if content_acc else 0
        total = tok_in + tok_out
    cost, currency = pricing.cost(prefix, model, tok_in, tok_out)
    row = {
        "ts": time.time(), "provider": prefix, "model": model, "endpoint": endpoint,
        "prompt_tokens": tok_in, "completion_tokens": tok_out, "total_tokens": total,
        "cost": cost, "currency": currency, "latency_ms": round(latency_ms, 1),
        "status": status, "stream": int(stream), "estimated": estimated,
    }
    saved = store.insert(row)
    await hub.publish(saved)
    return saved


def _snapshot() -> dict:
    today = start_of_today()
    return {
        "generated_at": time.time(),
        "providers": [
            {"prefix": p.prefix, "label": p.label, "currency": p.currency,
             "configured": bool(p.api_key), "budget": p.budget,
             "spent": store.spent(p.prefix)}
            for p in PROVIDERS.values()
        ],
        "totals": store.by_currency(),
        "today": store.by_currency(since=today),
        "by_model": store.by_model(),
        "by_provider": store.by_provider(),
        "by_provider_today": store.by_provider(since=today),
        "recent": store.recent(25),
        "series": store.series(120),
    }


# ------------------------------------------------------------------ dashboard + API
@app.get("/")
async def index():
    return FileResponse(DASHBOARD)


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "providers": list(PROVIDERS.keys())}


@app.get("/stats")
async def stats():
    return JSONResponse(_snapshot())


@app.get("/events")
async def events(request: Request):
    q = hub.subscribe()

    async def gen():
        try:
            yield _sse("snapshot", _snapshot())
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield _sse("call", ev)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            hub.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


# ------------------------------------------------------------------ le proxy
@app.api_route("/{prefix}/v1/{path:path}",
               methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
async def proxy(prefix: str, path: str, request: Request):
    prov = PROVIDERS.get(prefix)
    if not prov:
        return JSONResponse(
            {"error": f"préfixe fournisseur inconnu : '{prefix}' "
                      f"(dispo : {', '.join(PROVIDERS)})"},
            status_code=404,
        )
    if not prov.api_key:
        return JSONResponse(
            {"error": f"aucune clé configurée pour '{prefix}' "
                      f"(renseigne {prefix.upper()}_SECRET_KEY dans .env)"},
            status_code=500,
        )

    body = await request.body()
    payload = None
    model = None
    want_stream = False
    if body:
        try:
            payload = json.loads(body)
            model = payload.get("model")
            want_stream = bool(payload.get("stream"))
            if want_stream:
                opts = payload.get("stream_options") or {}
                opts["include_usage"] = True
                payload["stream_options"] = opts
                body = json.dumps(payload).encode()
        except Exception:
            payload = None

    url = f"{prov.upstream}/{path}"
    headers = {
        "authorization": f"Bearer {prov.api_key}",
        "accept": request.headers.get("accept", "*/*"),
        "accept-encoding": "identity",  # évite gzip → passthrough SSE fiable
    }
    ct = request.headers.get("content-type")
    if ct:
        headers["content-type"] = ct

    metered = any(seg in path for seg in METERED)

    # garde-fou budget : on refuse un appel facturable si le plafond est atteint
    if metered and prov.budget is not None:
        already = store.spent(prefix)
        if already >= prov.budget:
            return JSONResponse(
                {"error": f"budget dépassé pour '{prefix}' : "
                          f"{already:.4f} ≥ {prov.budget:.2f} {prov.currency}. "
                          f"Relève {prefix.upper()}_BUDGET dans .env pour continuer.",
                 "code": "budget_exceeded",
                 "spent": round(already, 6), "budget": prov.budget,
                 "currency": prov.currency},
                status_code=402,
            )

    start = time.monotonic()
    try:
        upstream_req = client.build_request(
            request.method, url, headers=headers, content=body or None
        )
        resp = await client.send(upstream_req, stream=True)
    except Exception as e:
        latency = (time.monotonic() - start) * 1000
        if metered:
            await _record(prefix, model, path, None, latency, 502, want_stream, payload)
        return JSONResponse({"error": f"amont injoignable : {e}"}, status_code=502)

    ctype = resp.headers.get("content-type", "")
    status = resp.status_code
    is_sse = "text/event-stream" in ctype

    # --- non-streamé (ou endpoint non mesuré) : lire tout, mesurer si besoin, renvoyer
    if not is_sse:
        raw = await resp.aread()
        await resp.aclose()
        latency = (time.monotonic() - start) * 1000
        if metered:
            usage = None
            resolved = model
            try:
                j = json.loads(raw)
                usage = j.get("usage")
                resolved = j.get("model") or model
            except Exception:
                pass
            await _record(prefix, resolved, path, usage, latency, status, False, payload)
        return Response(content=raw, status_code=status,
                        media_type=ctype or "application/json")

    # --- streamé (SSE) : relais verbatim + capture de l'usage final
    async def gen():
        buffer = ""
        usage = None
        resolved = model
        content_acc: list[str] = []
        try:
            async for chunk in resp.aiter_bytes():
                yield chunk  # relais tel quel vers le client
                buffer += chunk.decode("utf-8", errors="ignore")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    if obj.get("usage"):
                        usage = obj["usage"]
                    if obj.get("model"):
                        resolved = obj["model"]
                    for ch in obj.get("choices", []) or []:
                        delta = ch.get("delta") or {}
                        if delta.get("content"):
                            content_acc.append(delta["content"])
        finally:
            await resp.aclose()
            latency = (time.monotonic() - start) * 1000
            if metered:
                await _record(prefix, resolved, path, usage, latency, status,
                              True, payload, content_acc)

    return StreamingResponse(gen(), status_code=status, media_type="text/event-stream")
