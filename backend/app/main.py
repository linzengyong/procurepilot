from __future__ import annotations

from backend.app.factory import create_app

# Importing this module fails closed when APPROVAL_SIGNING_SECRET is missing.
app = create_app()
