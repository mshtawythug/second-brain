"""The `brain demo` sandbox's identity — its database name and default port — as a light leaf.

`brain.demo` (the sandbox itself) imports the ingest and search stacks, so a
module that only needs to RECOGNISE the sandbox — `brain.ui.demo_marker`, which
`brain ui` imports at startup, and `brain.db_identity`, which `brain.demo`
itself imports — reads these constants from here instead. `brain.demo`
re-exports them, so there is one definition. This module imports nothing, so
any module can import it without a cycle.
"""

DEMO_DB_NAME = "second_brain_demo"
DEFAULT_DEMO_PORT = 55433
