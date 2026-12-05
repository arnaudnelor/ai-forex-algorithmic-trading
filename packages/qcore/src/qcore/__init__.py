"""QuantForge shared core.

Every platform imports its domain objects from here so the six platforms share one
vocabulary (Signal, OrderIntent, RiskDecision, Fill, Position ...), one instrument
registry, one cost model and one database schema.
"""

__version__ = "0.1.0"
