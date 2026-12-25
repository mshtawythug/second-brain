"""The `brain demo` sandbox's identity — its database name and default port — as a light leaf.

`brain.demo` (the sandbox itself) imports the ingest and search stacks, so a
module that only needs to RECOGNISE the sandbox — `brain.ui.demo_marker`, which
`brain ui` imports at startup — reads these two constants from here instead.
`brain.demo` re-exports them, so there is one definition.
"""

DEMO_DB_NAME = "second_brain_demo"
DEFAULT_DEMO_PORT = 55433
