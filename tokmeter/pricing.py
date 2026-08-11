"""Résolution des prix et calcul du coût par appel.

Priorité des prix :
  1. fichier d'overrides (config.Provider.price_overrides) — fait foi si présent ;
  2. endpoint /v1/models du fournisseur (OVH expose un bloc `pricing` par modèle) ;
  sinon coût inconnu (None).

Les prix sont exprimés PAR TOKEN (comme OVH : 0.00000074 = 0,74 $/M tokens).
"""
from __future__ import annotations

import httpx

from .config import Provider


class Pricing:
    def __init__(self, providers: dict[str, Provider]):
        self.providers = providers
        # (prefix, model) -> {"in": float, "out": float, "currency": str, "source": str}
        self.table: dict[tuple[str, str], dict] = {}

    async def refresh(self) -> None:
        for prefix, prov in self.providers.items():
            await self.refresh_provider(prefix, prov)

    async def refresh_provider(self, prefix: str, prov: Provider) -> None:
        # 1) overrides (prioritaires)
        for model, v in (prov.price_overrides or {}).items():
            self.table[(prefix, model)] = {
                "in": float(v.get("in", 0) or 0),
                "out": float(v.get("out", 0) or 0),
                "currency": v.get("currency", prov.currency),
                "source": "override",
            }
        if not prov.api_key:
            return
        # 2) endpoint /models du fournisseur
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(
                    f"{prov.upstream}/models",
                    headers={"Authorization": f"Bearer {prov.api_key}"},
                )
                r.raise_for_status()
                for m in r.json().get("data", []):
                    key = (prefix, m.get("id"))
                    if key in self.table:  # un override déjà posé gagne
                        continue
                    pr = m.get("pricing") or {}
                    pin = float(pr.get("prompt", 0) or 0)
                    pout = float(pr.get("completion", 0) or 0)
                    if pin or pout:
                        self.table[key] = {
                            "in": pin,
                            "out": pout,
                            "currency": pr.get("currency_unit", prov.currency),
                            "source": "api",
                        }
        except Exception:
            # pas de prix dispo : coût laissé à None (affiché « — » côté dashboard)
            pass

    def cost(self, prefix: str, model: str | None, tok_in: int, tok_out: int):
        entry = self.table.get((prefix, model))
        if not entry:
            return None, None
        cost = tok_in * entry["in"] + tok_out * entry["out"]
        return round(cost, 8), entry["currency"]
