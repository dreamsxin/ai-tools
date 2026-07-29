from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


def stable_id(source_type: str, source_path: str, source_ref: str) -> str:
    raw = f"{source_type}\0{source_path}\0{source_ref}".encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()[:24]


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


@dataclass(slots=True)
class ProjectIdentity:
    key: str
    name: str
    root: str = ""
    remote: str = ""
    aliases: set[str] = field(default_factory=set)


@dataclass(slots=True)
class ContextItem:
    id: str
    source_type: str
    source_ref: str
    source_path: str
    project_key: str
    project_name: str
    project_root: str
    title: str
    body: str
    updated_at: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return len(self.body)

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.body)

    @property
    def content_hash(self) -> str:
        payload = {
            "source_type": self.source_type,
            "source_ref": self.source_ref,
            "source_path": self.source_path,
            "project_key": self.project_key,
            "project_name": self.project_name,
            "project_root": self.project_root,
            "title": self.title,
            "body": self.body,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def to_dict(self, include_body: bool = False) -> dict[str, Any]:
        result = {
            "id": self.id,
            "source_type": self.source_type,
            "source_ref": self.source_ref,
            "source_path": self.source_path,
            "project_key": self.project_key,
            "project_name": self.project_name,
            "project_root": self.project_root,
            "title": self.title,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
            "char_count": self.char_count,
            "token_estimate": self.token_estimate,
        }
        if include_body:
            result["body"] = self.body
        return result
