"""Reading YAML files, with repeated keys treated as mistakes."""

from pathlib import Path
from typing import Any, Dict, Union

import yaml


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML silently keeps the last of two equal keys; raise instead."""

    def compose_mapping_node(self, anchor):
        node = super().compose_mapping_node(anchor)  # before merge keys (<<) are expanded
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        if repeated:
            raise ValueError(f"Line {node.start_mark.line + 1}: repeated keys {repeated}.")
        return node


def load_yaml(path: Union[str, Path]) -> Dict[str, Any]:
    with open(Path(path), "r") as f:
        return yaml.load(f, Loader=_UniqueKeyLoader) or {}
