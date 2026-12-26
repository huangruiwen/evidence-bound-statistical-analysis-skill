#!/usr/bin/env python3
"""Input discovery, encoding-safe tabular loading, read-only SQLite and contract helpers."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
from pathlib import Path

POLICY = {"missing_tokens": {"", "NA", "N/A", "NAN", "NULL", "NONE", "MISSING", "#N/A", "-"},
          "alpha": 0.05, "confidence_level": 0.95, "multiple_comparison": "holm",
          "outlier_iqr_multiplier": 1.5, "outlier_modified_z_threshold": 3.5,
          "large_sample_min_n": 30, "balanced_group_ratio_threshold": 1.5,
          "bootstrap": {"enabled": True, "n_resamples": 999, "seed": 20261219},
          "mc_normality": {"n_resamples": 2000, "seed": 20261219},
          "duplicate_policy": "flag", "practical_threshold": None}

TABLE_EXTS = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".db", ".sqlite", ".sqlite3"}
META_EXTS = {".md", ".txt", ".yaml", ".yml", ".json"}
SCHEMA_META = {"title", "description", "type", "version", "$schema", "additionalProperties",
               "required", "required_fields", "items", "default", "examples"}


def load_policy(path=None):
    if path and Path(path).is_file():
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            p = dict(POLICY)
            p.update({k: v for k, v in data.items() if k in POLICY})
            return p
        except Exception:
            pass
    return dict(POLICY)


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def read_text_safe(path):
    raw = Path(path).read_bytes()
    return decode_bytes(raw)


def decode_bytes(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return raw.decode("utf-32", errors="replace"), "utf-32"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


def sniff_delimiter(sample):
    candidates = [",", "\t", ";", "|"]
    counts = {}
    for d in candidates:
        try:
            rows = list(csv.reader(io.StringIO(sample), delimiter=d))
            widths = [len(r) for r in rows[:10] if r]
            if widths and max(widths) >= 2:
                counts[d] = (sum(widths) / len(widths), max(widths) - min(widths))
        except Exception:
            continue
    if not counts:
        return ","
    return max(counts, key=lambda d: (counts[d][0], -counts[d][1]))


def parse_delimited(text, delimiter=None):
    sample = "\n".join(text.splitlines()[:20])
    if delimiter is None:
        delimiter = sniff_delimiter(sample)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    if not rows:
        return [], [], delimiter
    headers = [h.strip() for h in rows[0]]
    records = []
    for r in rows[1:]:
        if len(r) < len(headers):
            r = r + [""] * (len(headers) - len(r))
        records.append({headers[i]: r[i].strip() for i in range(len(headers))})
    return headers, records, delimiter


def inventory(input_dir):
    root = Path(input_dir)
    out = []
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            try:
                raw = p.read_bytes()
                enc = None
                if p.suffix.lower() in {".csv", ".tsv", ".txt", ".md", ".json", ".yaml", ".yml"}:
                    _, enc = decode_bytes(raw[:65536])
                out.append({"path": str(p), "relative_path": p.relative_to(root).as_posix(),
                            "bytes": len(raw), "sha256": sha256_bytes(raw),
                            "encoding": enc, "ext": p.suffix.lower()})
            except OSError:
                continue
    return out


def load_case(input_dir):
    p = Path(input_dir) / "case.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(read_text_safe(p)[0])
    except Exception:
        return {}


def contract_fields(contract):
    if contract is None:
        return []
    if isinstance(contract, (list, tuple)):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and (item.get("name") or item.get("field")):
                out.append(str(item.get("name") or item.get("field")))
        return out
    if isinstance(contract, dict):
        for key in ("fields", "properties", "outputs", "required", "required_fields"):
            if key in contract and isinstance(contract[key], (list, tuple, dict)):
                return contract_fields(contract[key])
        return [k for k in contract if k not in SCHEMA_META]
    return []


def find_case_contract(case):
    for obj in (case, case.get("case_metadata"), case.get("contract"), case.get("requirements")):
        if isinstance(obj, dict) and obj.get("output_contract"):
            return obj["output_contract"]
    return case.get("output_contract")


def case_id_of(case):
    for key in ("case_id", "id", "caseId", "challenge_id"):
        if case.get(key):
            return str(case[key])
    return ""


def sqlite_inspect(path):
    """Read-only schema/storage-class audit."""
    p = Path(path)
    uri = "file:%s?mode=ro" % p.resolve().as_uri().replace("file:///", "/")
    con = sqlite3.connect(uri, uri=True)
    con.execute("PRAGMA query_only=ON")
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        info = []
        for t in tables:
            q = '"%s"' % t.replace('"', '""')
            cols = [{"cid": r[0], "name": r[1], "declared_type": r[2], "notnull": bool(r[3])}
                    for r in con.execute("PRAGMA table_info(%s)" % q)]
            n = con.execute("SELECT COUNT(*) FROM %s" % q).fetchone()[0]
            storage = {}
            for c in cols:
                cq = '"%s"' % c["name"].replace('"', '""')
                rows = con.execute("SELECT typeof(%s), COUNT(*) FROM %s GROUP BY typeof(%s)" % (cq, q, cq)).fetchall()
                storage[c["name"]] = {k or "unknown": int(v) for k, v in rows}
            sample = con.execute("SELECT * FROM %s LIMIT 5" % q).fetchall()
            info.append({"table": t, "n_rows": int(n), "columns": cols,
                         "storage_classes": storage, "sample_rows": [list(r) for r in sample]})
        return {"path": str(p), "sha256": sha256_file(p), "tables": info}
    finally:
        con.close()


def load_table(source, input_dir):
    """Load a declared source into (headers, records, meta).

    records: list of dicts of raw string/None values (original values preserved).
    meta: source type, encoding, delimiter, sqlite audit, storage_classes, etc.
    """
    stype = source.get("type") or "file"
    base = Path(input_dir)
    meta = {"type": stype, "source": source}
    if stype == "inline":
        headers = list(source.get("columns") or [])
        records = [dict(zip(headers, r)) for r in (source.get("rows") or [])]
        return headers, records, meta

    if stype == "sqlite":
        path = _resolve(base, source.get("path"))
        if not Path(path).is_file():
            raise FileNotFoundError("SQLite not found: %s" % path)
        uri = "file:%s?mode=ro" % Path(path).resolve().as_uri().replace("file:///", "/")
        con = sqlite3.connect(uri, uri=True)
        con.execute("PRAGMA query_only=ON")
        def _authorizer(action, arg1, arg2, dbname, trigger):
            allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                       sqlite3.SQLITE_PRAGMA if arg1 == "query_only" else -1}
            return sqlite3.SQLITE_OK if action in allowed or action == 33 else sqlite3.SQLITE_DENY
        try:
            sql = source.get("sql")
            table = source.get("table")
            if sql:
                s = sql.strip().rstrip(";")
                if ";" in s or re.match(r"^\s*(WITH|PRAGMA|ATTACH|INSERT|UPDATE|DELETE|DROP|CREATE)\b", s, re.I):
                    raise ValueError("only a single read-only SELECT is allowed")
                query = s
            elif table:
                if not re.match(r"^[A-Za-z0-9_.\"\s]+$", table):
                    raise ValueError("unsafe table name")
                query = "SELECT * FROM %s" % table
            else:
                raise ValueError("sqlite source requires table or sql")
            cur = con.execute(query)
            headers = [d[0] for d in cur.description]
            rows = cur.fetchall()
            records = [{headers[i]: (None if r[i] is None else str(r[i])) for i in range(len(headers))}
                       for r in rows]
            meta.update({"path": str(path), "sha256": sha256_file(path), "sql": query,
                         "storage_classes": {}})
            # storage class audit on the underlying table when available
            if table:
                q = '"%s"' % table.replace('"', '""')
                for c in headers:
                    cq = '"%s"' % c.replace('"', '""')
                    try:
                        dist = con.execute("SELECT typeof(%s), COUNT(*) FROM %s GROUP BY typeof(%s)" % (cq, q, cq)).fetchall()
                        meta["storage_classes"][c] = {k or "unknown": int(v) for k, v in dist}
                    except Exception:
                        pass
            return headers, records, meta
        finally:
            con.close()

    if stype == "json":
        path = _resolve(base, source.get("path", "case.json"))
        data = json.loads(read_text_safe(path)[0])
        ptr = source.get("pointer") or source.get("path_in_json") or ""
        if ptr.startswith("$"):
            ptr = ptr[1:]
        if ptr:
            for token in ptr.strip("/").split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                if isinstance(data, list):
                    data = data[int(token)]
                else:
                    data = data[token]
        if isinstance(data, str):
            headers, records, delim = parse_delimited(data, source.get("delimiter"))
            meta.update({"path": str(path), "encoding": "utf-8", "delimiter": delim,
                         "pointer": ptr, "embedded_text": True})
            return headers, records, meta
        if isinstance(data, list) and data and isinstance(data[0], dict):
            headers = list(dict.fromkeys(k for r in data for k in r.keys()))
            records = [{k: ("" if r.get(k) is None else str(r.get(k))) for k in headers} for r in data]
            meta.update({"path": str(path), "pointer": ptr})
            return headers, records, meta
        if isinstance(data, dict):
            for key in ("records", "rows", "data", "table"):
                if isinstance(data.get(key), list) and data[key] and isinstance(data[key][0], dict):
                    return load_table({"type": "inline", "columns": list(data[key][0].keys()),
                                       "rows": data[key]}, input_dir)
        raise ValueError("cannot locate tabular data in JSON pointer %r" % ptr)

    # file: CSV / TSV / JSON
    path = _resolve(base, source.get("path"))
    if not Path(path).is_file():
        raise FileNotFoundError("data file not found: %s" % path)
    raw = Path(path).read_bytes()
    text, enc = decode_bytes(raw)
    meta.update({"path": str(path), "sha256": sha256_bytes(raw), "encoding": enc})
    if Path(path).suffix.lower() == ".json":
        return load_table({"type": "json", "path": str(path), "pointer": source.get("pointer", "")}, input_dir)
    headers, records, delim = parse_delimited(text, source.get("delimiter"))
    meta["delimiter"] = delim
    meta["raw_text_sha256"] = sha256_bytes(text.encode("utf-8"))
    return headers, records, meta


def _resolve(base, path):
    p = Path(path)
    if p.is_absolute():
        return p
    cand = Path(base) / p
    if cand.is_file():
        return cand
    return p


def is_missing(val, extra_tokens=None):
    if val is None:
        return True
    s = str(val).strip()
    tokens = set(POLICY["missing_tokens"])
    if extra_tokens:
        tokens.update(str(x).strip().upper() for x in extra_tokens)
    return s.upper() in tokens


def parse_numeric(val, extra_missing=None):
    if is_missing(val, extra_missing):
        return None, "missing"
    s = str(val).strip()
    try:
        f = float(s)
    except ValueError:
        return None, "nonnumeric"
    if f != f or f in (math.inf, -math.inf):
        return None, "nonfinite"
    return f, "ok"
