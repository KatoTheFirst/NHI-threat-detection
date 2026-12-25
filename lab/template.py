"""Đổi template.yaml thành JSON để gửi cho CloudFormation.

CloudFormation không nhận YAML alias, nên alias và thẻ rút gọn (!Ref, !Sub...) được mở rộng ở đây.
Chạy trực tiếp để in bản JSON: python template.py
"""

import json
from pathlib import Path
from typing import Any

import yaml

SOURCE = Path(__file__).with_name("template.yaml")
MAX_BYTES = 51_200  # giới hạn của TemplateBody


class _Loader(yaml.SafeLoader):
    pass


def _short_tag(loader: _Loader, name: str, node: yaml.Node) -> dict[str, Any]:
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if name == "Ref":
        return {"Ref": value}
    if name == "GetAtt":
        return {"Fn::GetAtt": value.split(".", 1)}
    return {f"Fn::{name}": value}


_Loader.add_multi_constructor("!", _short_tag)


def load() -> dict[str, Any]:
    return yaml.load(SOURCE.read_text(encoding="utf-8"), Loader=_Loader)  # noqa: S506


def body() -> str:
    text = json.dumps(load(), ensure_ascii=False, separators=(",", ":"))
    if len(text.encode()) > MAX_BYTES:
        raise ValueError("template is too large")
    return text


if __name__ == "__main__":
    print(json.dumps(load(), ensure_ascii=False, indent=2))
