"""Pytest bootstrap for the backend test suite.

The environment the backend insists on must be present BEFORE any backend
module is imported: each router module instantiates its handler at import
time (``_handler = GameRouter()``), and those constructors build
AuthService/JWTConfig/EmailService, which read the environment and raise
loudly when it is misconfigured.  conftest.py is imported by pytest before
any test module, so setting the variables here guarantees the order.

None of these values are ever used against the outside world: the suite
never opens a database connection (the fake DatabaseService replaces every
DB call) and never sends email (the recording stand-in replaces
EmailService).

Policy note (owner rule 2026-12-07): no unbound (module-level) functions —
this conftest deliberately defines none.  Shared machinery lives in
harness.py, where every named function is a method on a class.
"""

import os
import uuid

# Real-but-throwaway JWT secret: tokens are minted and verified in-process.
os.environ.setdefault("JWT_PRIVATE_KEY", str(uuid.uuid4()))

# EmailService() is constructed at router-import time and refuses to start
# without SMTP credentials; the suite replaces the instance with a recording
# stand-in, so these values are never used to connect anywhere.
os.environ.setdefault("FORWARD_EMAIL_USER", "noreply@gamegroup.example")
os.environ.setdefault("FORWARD_EMAIL_PASSWORD", "test-only-smtp-password")
os.environ.setdefault("FROM_EMAIL", "noreply@gamegroup.example")

os.environ.setdefault("BASE_URL", "http://testserver")
os.environ.setdefault("ALLOWED_ORIGINS", "http://testserver")
