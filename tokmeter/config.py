"""Configuration des fournisseurs proxifiés par tokmeter.

Chaque fournisseur = un préfixe d'URL (ex. /ovh/v1, /scw/v1) mappé vers un
endpoint amont compatible OpenAI + la vraie clé, injectée côté proxy (jamais
côté client). On garde ainsi les secrets à un seul endroit.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Provider:
    prefix: str
    upstream: str
    api_key: str | None
    label: str = ""
    currency: str = "USD"
    # plafond de dépense (garde-fou) exprimé dans `currency` ; None = pas de plafond
    budget: float | None = None
    # overrides prix : {model_id: {"in": prix/token, "out": prix/token, "currency": str}}
    price_overrides: dict = field(default_factory=dict)


def _load_price_overrides(path_env: str) -> dict:
    """Charge un fichier JSON d'overrides de prix si la variable d'env pointe dessus.

    Seules les valeurs dict sont gardées : une clé de commentaire (ex. "_comment")
    ne doit pas être traitée comme un modèle.
    """
    p = os.environ.get(path_env)
    if not p:
        return {}
    fp = Path(p)
    if not fp.exists():
        return {}
    try:
        data = json.loads(fp.read_text())
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        return {}


def _budget(env: str, default: float = 10.0) -> float | None:
    """Lit un plafond depuis l'env. Vide/absent → défaut ; '0' ou 'off' → pas de plafond."""
    v = os.environ.get(env)
    if v is None or v.strip() == "":
        return default
    if v.strip().lower() in ("off", "none", "0"):
        return None
    try:
        return float(v)
    except ValueError:
        return default


def load_providers() -> dict[str, Provider]:
    """Construit la table des fournisseurs à partir des variables d'environnement.

    OVH est toujours présent (endpoint par défaut connu). Scaleway n'apparaît que
    si SCW_BASE_URL est renseigné, pour éviter un panneau vide.
    """
    providers: dict[str, Provider] = {}

    providers["ovh"] = Provider(
        prefix="ovh",
        upstream=os.environ.get(
            "OVH_BASE_URL", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"
        ).rstrip("/"),
        api_key=os.environ.get("OVH_SECRET_KEY"),
        label="OVHcloud",
        currency=os.environ.get("OVH_CURRENCY", "USD"),
        budget=_budget("OVH_BUDGET"),
        price_overrides=_load_price_overrides("OVH_PRICES"),
    )

    scw_base = os.environ.get("SCW_BASE_URL")
    if scw_base:
        providers["scw"] = Provider(
            prefix="scw",
            upstream=scw_base.rstrip("/"),
            api_key=os.environ.get("SCW_SECRET_KEY"),
            label="Scaleway",
            currency=os.environ.get("SCW_CURRENCY", "EUR"),
            budget=_budget("SCW_BUDGET"),
            price_overrides=_load_price_overrides("SCW_PRICES"),
        )

    return providers
