"""Insère des appels SYNTHÉTIQUES dans la base — AUCUN appel API réel.

Sert uniquement à visualiser le dashboard sans toucher à tes clés.
Supprime ensuite le fichier de base pour repartir sur des données réelles.

    TOKMETER_DB=demo.db python demo_seed.py
"""
import os
import random
import time

from tokmeter.store import Store

DB = os.environ.get("TOKMETER_DB", "demo.db")

# (fournisseur, modèle, prix_in/token, prix_out/token, devise)
# OVH : prix réels observés via /v1/models. Scaleway : tarif DÉMO (à remplacer).
CATALOG = [
    ("ovh", "Mistral-Small-3.2-24B-Instruct-2506", 1e-7, 3.1e-7, "USD"),
    ("ovh", "Qwen3.6-27B", 4.7e-7, 3.19e-6, "USD"),
    ("scw", "qwen3.6-35b-a3b", 9e-7, 9e-7, "EUR"),
]


def main() -> None:
    st = Store(DB)
    now = time.time()
    for i in range(18):
        prov, model, pin, pout, cur = random.choice(CATALOG)
        tin = random.randint(40, 600)
        tout = random.randint(20, 900)
        cost = round(tin * pin + tout * pout, 8)
        lat = random.uniform(300, 4200) if prov == "ovh" else random.uniform(500, 5200)
        if "wen" in model:  # les modèles à raisonnement sont plus lents
            lat *= 1.6
        st.insert({
            "ts": now - (18 - i) * 200 - random.random() * 60,
            "provider": prov, "model": model, "endpoint": "chat/completions",
            "prompt_tokens": tin, "completion_tokens": tout,
            "total_tokens": tin + tout, "cost": cost, "currency": cur,
            "latency_ms": round(lat, 1), "status": 200,
            "stream": random.choice([0, 1]), "estimated": 0,
        })
    print(f"18 appels synthétiques insérés dans {DB} "
          f"(DÉMO — supprime ce fichier avant le vrai usage).")


if __name__ == "__main__":
    main()
