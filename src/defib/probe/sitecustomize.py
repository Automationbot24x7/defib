"""Python loads this file at start in every process inside the sandbox.

It does nothing in the pulse run. In the other runs it fits the switches.
"""
import os

if os.environ.get("DEFIB_PLAN"):
    import defib_switch

    defib_switch.install()
