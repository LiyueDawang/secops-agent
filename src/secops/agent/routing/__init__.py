"""意图路由包。"""

from .router import (
    DEFAULT_RULES,
    ROUTES,
    IntentRule,
    RoutingDecision,
    route_alert,
    routing_enabled,
)

__all__ = [
    "DEFAULT_RULES",
    "ROUTES",
    "IntentRule",
    "RoutingDecision",
    "route_alert",
    "routing_enabled",
]
