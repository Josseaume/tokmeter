"""Tests unitaires — aucun appel réseau (prix, stockage, agrégats)."""
import asyncio
import os
import tempfile

from tokmeter.config import Provider
from tokmeter.pricing import Pricing
from tokmeter.store import Store


def test_cost_from_override():
    prov = Provider("ovh", "http://x", api_key=None, currency="USD",
                    price_overrides={"m": {"in": 1e-6, "out": 2e-6}})
    p = Pricing({"ovh": prov})
    asyncio.run(p.refresh_provider("ovh", prov))  # api_key=None → pas de réseau
    cost, cur = p.cost("ovh", "m", 1000, 500)
    assert cur == "USD"
    assert abs(cost - (1000 * 1e-6 + 500 * 2e-6)) < 1e-12


def test_cost_unknown_model_is_none():
    p = Pricing({})
    assert p.cost("ovh", "inconnu", 10, 10) == (None, None)


def _row(provider, model, tin, tout, cost, cur):
    return {"ts": 1.0, "provider": provider, "model": model,
            "endpoint": "chat/completions", "prompt_tokens": tin,
            "completion_tokens": tout, "total_tokens": tin + tout, "cost": cost,
            "currency": cur, "latency_ms": 12.0, "status": 200,
            "stream": 0, "estimated": 0}


def test_store_roundtrip_and_aggregates():
    with tempfile.TemporaryDirectory() as d:
        st = Store(os.path.join(d, "t.db"))
        st.insert(_row("ovh", "m1", 100, 50, 0.001, "USD"))
        st.insert(_row("ovh", "m1", 200, 60, 0.002, "USD"))
        st.insert(_row("scw", "q", 300, 90, 0.004, "EUR"))

        cur = {c["currency"]: c for c in st.by_currency()}
        assert cur["USD"]["calls"] == 2
        assert cur["USD"]["tok_in"] == 300
        assert abs(cur["USD"]["cost"] - 0.003) < 1e-9
        assert cur["EUR"]["calls"] == 1

        prov = {p["provider"]: p for p in st.by_provider()}
        assert prov["ovh"]["calls"] == 2
        assert prov["scw"]["tok_out"] == 90

        assert abs(st.spent("ovh") - 0.003) < 1e-9
        assert abs(st.spent("scw") - 0.004) < 1e-9
        assert st.spent("inconnu") == 0.0

        assert len(st.recent()) == 3
        series = st.series()
        assert len(series) == 3
        assert {s["provider"] for s in series} == {"ovh", "scw"}


def test_price_overrides_ignore_non_dict_entries(tmp_path):
    from tokmeter.config import _load_price_overrides
    f = tmp_path / "prices.json"
    f.write_text('{"_comment": "doc", "m": {"in": 1e-6, "out": 2e-6}}')
    os.environ["T_PRICES"] = str(f)
    try:
        assert _load_price_overrides("T_PRICES") == {"m": {"in": 1e-6, "out": 2e-6}}
    finally:
        del os.environ["T_PRICES"]


def test_budget_parsing():
    from tokmeter.config import _budget
    assert _budget("MISSING_ENV_X", default=10.0) == 10.0
    os.environ["T_BUDGET"] = "5.5"
    assert _budget("T_BUDGET") == 5.5
    os.environ["T_BUDGET"] = "off"
    assert _budget("T_BUDGET") is None
    del os.environ["T_BUDGET"]
