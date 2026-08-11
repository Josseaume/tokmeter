# tokmeter — conso de tokens, OVH ↔ Scaleway

Proxy local **compatible OpenAI** qui mesure ta consommation de tokens et l'affiche
dans un **dashboard comparatif temps réel**. Tu changes juste le `base_url` de tes
scripts : le proxy relaie vers le vrai fournisseur, lit l'`usage` de chaque réponse,
calcule le coût, et pousse tout ça au dashboard.

```
test_chat.py ──▶ localhost:8000/ovh/v1 ──▶ OVHcloud     ┐
             ──▶ localhost:8000/scw/v1 ──▶ Scaleway     ┘ relaie + mesure
                          │
                          ▼
              dashboard live  http://localhost:8000   (OVH | Scaleway côte à côte)
```

## Points clés
- **Multi-fournisseur** : un préfixe d'URL par fournisseur (`/ovh/v1`, `/scw/v1`), comparés côte à côte.
- **Clés côté proxy** : les vraies clés vivent dans `.env` (proxy). Tes scripts envoient une clé bidon.
- **Garde-fou budget** : plafond par fournisseur (`OVH_BUDGET`, `SCW_BUDGET`, défaut 10). Au-delà, le proxy **refuse** les appels facturables (HTTP 402). Jauge vert → orange → rouge sur le dashboard.
- **Coût réel en EUR** : grilles officielles des deux fournisseurs (`prices.ovh.json`, `prices.scw.json`), relevées sur leurs sites — même devise, comparaison directe. Les modèles OVH hors grille retombent sur les prix USD de `/v1/models`.
- **Persistant** : SQLite (`tokmeter.db`), la conso cumulée survit aux redémarrages.

## Mise en route
```bash
cd tokmeter
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# renseigne tes clés dans .env (OVH_SECRET_KEY, SCW_SECRET_KEY)
python -m tokmeter          # → http://localhost:8000
```

## Brancher tes clients
Il suffit de changer `base_url` (et d'envoyer une clé bidon) :
```python
client = OpenAI(base_url="http://localhost:8000/ovh/v1", api_key="local")  # ou /scw/v1
```
Si ton projet lit son endpoint depuis un `.env`, il suffit d'y pointer le proxy
(`SCW_BASE_URL=http://localhost:8000/scw/v1`, idem pour OVH) et d'y mettre une clé
bidon — aucun code à toucher.

## Voir la conso
- Dashboard : <http://localhost:8000>
- Résumé texte : `python -m tokmeter report`
- JSON brut : `GET http://localhost:8000/stats`

## Démo sans clé
Pour visualiser le dashboard **sans appeler aucune API** :
```bash
TOKMETER_DB=demo.db python demo_seed.py     # insère des appels synthétiques
TOKMETER_DB=demo.db python -m tokmeter       # dashboard sur les données démo
rm demo.db                                    # nettoyage
```

## Prix
Les deux grilles (prix **par token** en EUR, ex. `0.0000009` = 0,90 €/M) viennent des
sites officiels (relevé 2026-07-02) :
- `prices.ovh.json` — grille EUR du catalogue OVH AI Endpoints. Prioritaire sur les
  prix USD que l'API OVH renvoie via `/v1/models`, pour comparer à devise égale.
- `prices.scw.json` — grille Scaleway Generative APIs (qui n'expose rien via l'API).
  Free tier : le premier million de tokens est offert (non modélisé ici).

Un modèle absent des grilles affiche un coût « — » (tokens et latence restent comparés).

## Sécurité
- `.env` et `*.db` sont **git-ignorés**. Ne committe jamais tes clés.
- Le dashboard n'écoute que sur `127.0.0.1` (pas d'auth, local uniquement).

## Tests
```bash
pip install pytest && pytest -q      # unitaires, sans réseau
```
