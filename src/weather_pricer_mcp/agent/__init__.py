"""The spec 004 agent: a plan step, the tool loop and a deterministic argument guard.

`plan` and `guard` need nothing beyond pydantic; only `graph` imports langgraph (the ``[agent]``
extra), so importing this package never needs it.
"""
