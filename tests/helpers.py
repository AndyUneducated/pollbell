import json
from pathlib import Path
from unittest import mock

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parents[1]


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def patch_get_json(module, payload):
    return mock.patch.object(module, "get_json", return_value=payload)
