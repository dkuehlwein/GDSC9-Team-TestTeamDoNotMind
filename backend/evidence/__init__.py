"""Shared conservation evidence record under /evidence (ADR 0015, docs/wiki/evidence-record.md).

Organisations' agents pool findings about places: numbers are recomputed with ocean_core,
policy claims carry a primary source and a verbatim quote. Identity and persistence follow
backend/board (agent registration).
"""
from .web import install

__all__ = ["install"]
