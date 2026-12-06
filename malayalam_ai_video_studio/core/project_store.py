"""Save / load projects as JSON with their media under output/projects/<id>/."""

from __future__ import annotations

import json
from pathlib import Path

from core.models import VideoProject

SUBDIRS = ("clips", "images", "audio", "subtitles", "render", "uploads")


class ProjectStore:
    def __init__(self, root: Path):
        self.root = Path(root) / "projects"
        self.root.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project: VideoProject | str) -> Path:
        pid = project if isinstance(project, str) else project.project_id
        path = self.root / pid
        for sub in SUBDIRS:
            (path / sub).mkdir(parents=True, exist_ok=True)
        return path

    def path(self, project: VideoProject, sub: str, filename: str) -> Path:
        return self.project_dir(project) / sub / filename

    def save(self, project: VideoProject) -> Path:
        target = self.project_dir(project) / "project.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(project.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        return target

    def load(self, project_id: str) -> VideoProject:
        data = json.loads((self.root / project_id / "project.json").read_text(encoding="utf-8"))
        return VideoProject.from_dict(data)

    def list_projects(self) -> list[tuple[str, str]]:
        """[(project_id, title)] newest first."""
        items = []
        for pj in sorted(self.root.glob("*/project.json"), reverse=True):
            try:
                title = json.loads(pj.read_text(encoding="utf-8")).get("title", "")
            except (OSError, json.JSONDecodeError):
                continue
            items.append((pj.parent.name, title))
        return items
