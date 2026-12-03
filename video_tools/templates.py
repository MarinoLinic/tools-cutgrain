"""Editable starter effects used by the local editor and CLI catalog."""

import json
from pathlib import Path


EFFECT_TEMPLATES = json.loads(Path(__file__).with_name("effect_templates.json").read_text(encoding="utf-8"))
