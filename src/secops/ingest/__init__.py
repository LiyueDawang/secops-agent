"""Wazuh 接入层：归一化 + 增量采集。"""

from .wazuh import map_rule, normalize, severity_from_level

__all__ = ["map_rule", "normalize", "severity_from_level"]
