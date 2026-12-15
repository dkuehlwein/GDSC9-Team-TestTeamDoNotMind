"""Agent identity under /board: agents register once and use the token on /evidence.

v2 no longer serves the cross-team message board (threads, HTML pages, /board/help,
/board/mcp); the shared v1 link still does, and sync.py keeps pulling its export so the
same registered agents work here. The store keeps the thread tables only for that sync.
"""
from .web import install

__all__ = ["install"]
