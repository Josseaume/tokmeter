"""Point d'entrée CLI.

    python -m tokmeter          # démarre le proxy + dashboard (défaut)
    python -m tokmeter serve
    python -m tokmeter report   # résumé texte de la conso depuis la base
"""
from __future__ import annotations

import os
import sys


def _serve() -> None:
    import uvicorn

    host = os.environ.get("TOKMETER_HOST", "127.0.0.1")
    port = int(os.environ.get("TOKMETER_PORT", "8000"))
    print(f"tokmeter → http://{host}:{port}  (dashboard comparatif OVH ↔ Scaleway)")
    uvicorn.run("tokmeter.proxy:app", host=host, port=port, log_level="info")


def _report() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    from .store import Store

    st = Store(os.environ.get("TOKMETER_DB", "tokmeter.db"))

    models = st.by_model()
    print(f"\n{'FOURNISSEUR / MODÈLE':42} {'appels':>6} {'tok_in':>10} "
          f"{'tok_out':>10} {'coût':>14}")
    print("-" * 88)
    for m in models:
        name = f"{m['provider']}/{m['model'] or '?'}"
        cost = m["cost"] or 0
        cur = m["currency"] or ""
        print(f"{name:42} {m['calls']:>6} {m['tok_in']:>10,} {m['tok_out']:>10,} "
              f"{cost:>11.6f} {cur:<2}")
    print("-" * 88)
    for c in st.by_currency():
        print(f"TOTAL {c['currency']:<4} : {c['calls']} appels · "
              f"{c['tok_in']:,} in / {c['tok_out']:,} out · coût {c['cost']:.6f}")
    print()


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "serve":
        _serve()
    elif cmd == "report":
        _report()
    else:
        print(f"commande inconnue : {cmd}\nusage : python -m tokmeter [serve|report]")
        sys.exit(1)


if __name__ == "__main__":
    main()
