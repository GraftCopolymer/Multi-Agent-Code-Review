"""从模型输出文本中提取 JSON 对象。"""

import json
from collections.abc import Iterator
from typing import Any

_DECODER = json.JSONDecoder()


def extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        first_newline = cleaned.find("\n")
        if first_newline != -1:
            cleaned = cleaned[first_newline + 1 :]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]

    def candidates() -> Iterator[dict[str, Any]]:
        for index, char in enumerate(cleaned):
            if char != "{":
                continue
            try:
                payload, _ = _DECODER.raw_decode(cleaned[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                yield payload

    for payload in candidates():
        return payload
    raise ValueError("未找到 JSON 对象")
