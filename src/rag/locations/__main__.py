"""Ponto de entrada CLI: `python -m rag.locations [CEP]`."""

from __future__ import annotations

from rag.locations.cep_resolver import main

if __name__ == "__main__":
    raise SystemExit(main())
