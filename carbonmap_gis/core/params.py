# -*- coding: utf-8 -*-
"""Scientific default parameters (loaded from data/defaults.json).

Users can save an overriding copy (same structure) in their profile; the
override file path is given by ``user_params_path``.
"""

import copy
import json
import os

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULTS_PATH = os.path.join(_HERE, "data", "defaults.json")
_cache = {}


def load_defaults():
    if "defaults" not in _cache:
        with open(DEFAULTS_PATH, "r", encoding="utf-8") as f:
            _cache["defaults"] = json.load(f)
    return copy.deepcopy(_cache["defaults"])


def load_params(user_path=None):
    """Defaults merged with a user override file when it exists."""
    params = load_defaults()
    if user_path and os.path.isfile(user_path):
        with open(user_path, "r", encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            params[k] = v
    return params


def save_user_params(params, user_path):
    folder = os.path.dirname(user_path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    with open(user_path, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False, indent=2)


def carbon_fraction(params=None):
    return float((params or load_defaults())["carbon_fraction"]["value"])


def co2_per_c(params=None):
    return float((params or load_defaults())["co2_per_c"]["value"])


def root_shoot_entries(params=None):
    return (params or load_defaults())["root_shoot"]


def root_shoot_zones(params=None):
    """Zone ids usable for root:shoot (threshold zones grouped)."""
    zones = []
    for e in root_shoot_entries(params):
        zid = e["id"]
        for suffix in ("_low", "_high"):
            if zid.endswith(suffix):
                zid = zid[: -len(suffix)]
        if zid not in zones:
            zones.append(zid)
    return zones


def agb_tier1(params=None):
    return (params or load_defaults())["agb_tier1_africa"]
