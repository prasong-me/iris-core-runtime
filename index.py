"""Vercel entrypoint.

Vercel's FastAPI preset loads ``app`` from a known entrypoint and routes every
request to it with the original path intact. A catch-all rewrite would instead
hand the function its destination path and 404 every route, so this file relies
on the preset rather than on rewrites.
"""

from iris_core_runtime.api import app

__all__ = ["app"]
