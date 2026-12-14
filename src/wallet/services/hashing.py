import hashlib
import json
from typing import Any


def canonical_json(obj: Any) -> str:
    """Key order and whitespace never change the hash."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(endpoint: str, body: Any) -> str:
    return hashlib.sha256(f"{endpoint}\n{canonical_json(body)}".encode()).hexdigest()
