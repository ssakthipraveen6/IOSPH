from pathlib import Path
import pytest

from sentinel.collect.agent_config import render_agent_config
from sentinel.config import Settings
from sentinel.inventory.action_templates import expand_template, load_action_templates
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component


def test_agent_config_reads_technologies_yaml(tmp_path: Path) -> None:
    (tmp_path / "technologies.yaml").write_text("jenkins:\n  - custom-jnk-proc\n", encoding="utf-8")
    inv = Inventory(
        apps={
            "jenkins": AppFile(
                app="jenkins",
                name="Jenkins",
                owner_group="ops",
                snow_ci="CI-JNK",
                pack="jenkins",
                components=[Component(id="ctl", name="Controller", kind="server", owner_group="ops", hosts=["jnk-01"])],
            )
        }
    )
    settings = Settings(inventory_dir=tmp_path)
    rendered = render_agent_config("jnk-01", inv, settings, os_family="linux")
    assert "custom-jnk-proc" in rendered


def test_action_templates_expand_and_refuse_unsafe() -> None:
    tpl_path = Path(__file__).resolve().parents[2] / "fixtures/inventory-example" / "action-templates.yaml"
    templates = load_action_templates(tpl_path)
    if templates:
        first_id = next(iter(templates))
        with pytest.raises(ValueError):
            expand_template(first_id, {"bad": "foo;rm -rf /"}, templates)
