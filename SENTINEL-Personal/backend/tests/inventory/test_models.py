from pathlib import Path
import pytest
import yaml
from pydantic import ValidationError

from sentinel.inventory.models import AppFile

EXAMPLE = Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml"


def test_example_file_parses():
    app = AppFile.model_validate(yaml.safe_load(EXAMPLE.read_text()))
    assert app.app == "jenkins"
    assert any(c.kind == "avi_vs" for c in app.components)


def test_bad_id_rejected():
    with pytest.raises(ValidationError):
        AppFile.model_validate(
            {"app": "Jenkins Prod", "name": "x", "owner_group": "g", "snow_ci": "c", "components": []}
        )


def test_sample_percent_bounded():
    with pytest.raises(ValidationError):
        AppFile.model_validate(
            {
                "app": "a1",
                "name": "x",
                "owner_group": "g",
                "snow_ci": "c",
                "components": [],
                "log_rules": [{"source": "avi", "sample_percent": 150}],
            }
        )
