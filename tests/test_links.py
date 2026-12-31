"""Hand-worked checks of link capacities, the ISL graph and the dust guard."""

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from constellation import load_from_yaml_auto
from monte_carlo import MonteCarloSettings

CONFIG = ROOT / "configurations" / "simple_lunar_config.yaml"


# ---------------------------- Dust guard ----------------------------


def _cfg_with_dust(dust):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["monte_carlo"]["dust"] = dust
    return cfg


@pytest.mark.parametrize("dust", [{"enabled": True}, {"prob_global_storm": 0.3}])
def test_enabled_dust_raises_at_load(dust, tmp_path):
    cfg = _cfg_with_dust(dust)
    with pytest.raises(ValueError, match="dust"):
        MonteCarloSettings.from_yaml_dict(cfg)
    path = tmp_path / "dusty.yaml"
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="dust"):
        load_from_yaml_auto(path)


@pytest.mark.parametrize(
    "dust", [None, {}, {"enabled": False, "storm_multiplier": 2.0}, {"prob_global_storm": 0}]
)
def test_disabled_dust_is_ignored(dust, tmp_path):
    cfg = _cfg_with_dust(dust)
    MonteCarloSettings.from_yaml_dict(cfg)
    path = tmp_path / "clear.yaml"
    path.write_text(yaml.safe_dump(cfg))
    assert len(load_from_yaml_auto(path)) == 15
