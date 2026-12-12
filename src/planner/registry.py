"""Document registry (config/doc_registry.yaml): status, dates and supersession links."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass
class DocInfo:
    file: str
    issuer: str
    kind: str
    date: str
    title: str
    status: str  # in_force | superseded | partial
    binding: bool = True
    supersedes: list[str] = field(default_factory=list)
    superseded_by: list[str] = field(default_factory=list)
    amends: list[str] = field(default_factory=list)
    amended_by: list[str] = field(default_factory=list)
    notes: str = ""


class Registry:
    def __init__(self, docs: dict[str, DocInfo], as_of: str):
        self.docs = docs
        self.as_of = as_of

    @classmethod
    def load(cls, path: Path | None = None) -> "Registry":
        path = path or ROOT / "config" / "doc_registry.yaml"
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        docs = {}
        for d in raw["documents"]:
            docs[d["file"]] = DocInfo(
                file=d["file"], issuer=d["issuer"], kind=d["kind"], date=str(d["date"]),
                title=d["title"], status=d["status"], binding=d.get("binding", True),
                supersedes=d.get("supersedes", []), superseded_by=d.get("superseded_by", []),
                amends=d.get("amends", []), amended_by=d.get("amended_by", []),
                notes=d.get("notes", ""),
            )
        return cls(docs, str(raw.get("as_of", "")))

    def get(self, file: str) -> DocInfo:
        return self.docs[file]
