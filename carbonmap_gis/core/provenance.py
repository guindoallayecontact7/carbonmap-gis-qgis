# -*- coding: utf-8 -*-
"""Traceability of processing runs (inputs, parameters, outputs).

Each run appends one JSON line to ``carbonmap_tracabilite.jsonl`` next to
its outputs: date, plugin version, algorithm, parameters, input files
(size, modification date and SHA-256 when under the size limit) and
output files. The file is append-only evidence for MRV audits.
"""

import datetime
import hashlib
import json
import os
import platform

LOG_NAME = "carbonmap_tracabilite.jsonl"
HASH_LIMIT_BYTES = 300 * 1024 * 1024


def plugin_version():
    meta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "metadata.txt")
    try:
        with open(meta, encoding="utf-8") as f:
            for line in f:
                if line.startswith("version="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return "inconnue"


def file_fingerprint(path):
    p = path.split("|")[0]
    if not os.path.isfile(p):
        return {"path": path, "exists": False}
    st = os.stat(p)
    info = {
        "path": path,
        "exists": True,
        "size": st.st_size,
        "modified": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }
    if st.st_size <= HASH_LIMIT_BYTES:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        info["sha256"] = h.hexdigest()
    return info


def record(algorithm, parameters, inputs, outputs, notes=None):
    def clean(v):
        if isinstance(v, (str, int, float, bool)) or v is None:
            return v
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        if isinstance(v, dict):
            return {str(k): clean(x) for k, x in v.items()}
        return str(v)

    return {
        "date": datetime.datetime.now().isoformat(timespec="seconds"),
        "plugin": "CARBONMAP GIS",
        "version": plugin_version(),
        "python": platform.python_version(),
        "algorithm": algorithm,
        "parameters": clean(parameters),
        "inputs": [file_fingerprint(p) for p in inputs if p],
        "outputs": [p for p in outputs if p],
        "notes": notes or [],
    }


def append(rec, folder):
    if not folder:
        return None
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, LOG_NAME)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def read_log(folder_or_path):
    path = folder_or_path
    if os.path.isdir(path):
        path = os.path.join(path, LOG_NAME)
    if not os.path.isfile(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    return out
