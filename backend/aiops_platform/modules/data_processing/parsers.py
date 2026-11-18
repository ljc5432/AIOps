"""多格式文件解析：CSV / JSON / JSONL / Parquet → 统一 list[dict]。"""
import csv
import json
from pathlib import Path


def parse_csv(path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_json(path) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        obj = json.load(f)
    if isinstance(obj, list):
        return [r for r in obj if isinstance(r, dict)]
    if isinstance(obj, dict):
        if isinstance(obj.get("records"), list):
            return [r for r in obj["records"] if isinstance(r, dict)]
        # orient='split' 风格：{"columns":[...], "data":[[...]]}
        if isinstance(obj.get("columns"), list) and isinstance(obj.get("data"), list):
            cols = obj["columns"]
            return [dict(zip(cols, row)) for row in obj["data"]]
    raise ValueError(f"unsupported JSON structure in {path}")


def parse_jsonl(path) -> list[dict]:
    records = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    return records


def parse_parquet(path) -> list[dict]:
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    return table.to_pylist()


_FORMAT_PARSERS = {
    "csv": parse_csv,
    "json": parse_json,
    "jsonl": parse_jsonl,
    "parquet": parse_parquet,
}


def detect_format(path) -> str | None:
    ext = Path(path).suffix.lower().lstrip(".")
    if ext in _FORMAT_PARSERS:
        return ext
    return None


def parse_file(path, fmt: str | None = None) -> list[dict]:
    fmt = (fmt or detect_format(path) or "").lower()
    parser = _FORMAT_PARSERS.get(fmt)
    if parser is None:
        raise ValueError(f"unsupported format: {fmt!r} for {path}")
    return parser(path)
