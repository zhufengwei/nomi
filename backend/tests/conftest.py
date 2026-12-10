import asyncio
import sys

# psycopg's async connections cannot run on Windows' default ProactorEventLoop.
# TestClient drives the app through anyio, so select the selector loop before any
# test module creates a portal. This is a no-op on Linux and macOS.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
