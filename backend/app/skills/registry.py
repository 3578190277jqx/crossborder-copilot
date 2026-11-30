"""Pluggable Skills Registry: auto-discovers skills/*/manifest.json + SKILL.md and syncs with DB."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.skill import SkillRegistryRecord


@dataclass
class LoadedSkill:
    skill_id: str
    directory: Path
    manifest: dict[str, Any]
    skill_md: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    references_text: str
    test_cases: list[dict[str, Any]]
    is_enabled: bool = True


class SkillsRegistry:
    def __init__(self) -> None:
        self._cache: dict[str, LoadedSkill] = {}

    def discover_from_disk(self, skills_dir: Path | None = None) -> dict[str, LoadedSkill]:
        base = skills_dir or get_settings().resolved_skills_dir
        loaded: dict[str, LoadedSkill] = {}
        if not base.exists():
            self._cache = loaded
            return loaded

        for item in sorted(base.iterdir()):
            if not item.is_dir():
                continue
            manifest_path = item / "manifest.json"
            skill_md_path = item / "SKILL.md"
            if not manifest_path.exists() or not skill_md_path.exists():
                continue

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            skill_id = manifest["id"]
            skill_md = skill_md_path.read_text(encoding="utf-8")

            in_schema_path = item / manifest.get("input_schema", "schemas/input.schema.json")
            out_schema_path = item / manifest.get("output_schema", "schemas/output.schema.json")
            input_schema = json.loads(in_schema_path.read_text(encoding="utf-8")) if in_schema_path.exists() else {"type": "object"}
            output_schema = json.loads(out_schema_path.read_text(encoding="utf-8")) if out_schema_path.exists() else {"type": "object"}

            refs_parts: list[str] = []
            refs_dir = item / "references"
            if refs_dir.exists():
                for ref_file in sorted(refs_dir.iterdir()):
                    if ref_file.is_file() and ref_file.suffix.lower() in {".md", ".txt", ".json"}:
                        refs_parts.append(f"### Reference: {ref_file.name}\n{ref_file.read_text(encoding='utf-8')}")

            tests_file = item / "tests" / "cases.json"
            test_cases = json.loads(tests_file.read_text(encoding="utf-8")) if tests_file.exists() else []

            loaded[skill_id] = LoadedSkill(
                skill_id=skill_id,
                directory=item,
                manifest=manifest,
                skill_md=skill_md,
                input_schema=input_schema,
                output_schema=output_schema,
                references_text="\n\n".join(refs_parts),
                test_cases=test_cases,
            )

        self._cache = loaded
        return loaded

    def sync_to_db(self, db: Session, skills_dir: Path | None = None) -> list[LoadedSkill]:
        loaded = self.discover_from_disk(skills_dir)
        existing_map = {
            rec.skill_id: rec
            for rec in db.scalars(select(SkillRegistryRecord)).all()
        }

        for skill_id, skill in loaded.items():
            m = skill.manifest
            rec = existing_map.get(skill_id)
            if rec is None:
                rec = SkillRegistryRecord(
                    skill_id=skill_id,
                    name=m["name"],
                    version=m["version"],
                    category=m["category"],
                    description=m["description"],
                    execution_mode=m["execution_mode"],
                    permission_level=m["permission_level"],
                    risk_level=m["risk_level"],
                    requires_human_approval=bool(m.get("requires_human_approval", False)),
                    is_enabled=True,
                    manifest_json=m,
                )
                db.add(rec)
                skill.is_enabled = True
            else:
                rec.name = m["name"]
                rec.version = m["version"]
                rec.category = m["category"]
                rec.description = m["description"]
                rec.execution_mode = m["execution_mode"]
                rec.permission_level = m["permission_level"]
                rec.risk_level = m["risk_level"]
                rec.requires_human_approval = bool(m.get("requires_human_approval", False))
                rec.manifest_json = m
                skill.is_enabled = rec.is_enabled

        db.commit()
        return list(loaded.values())

    def get_skill(self, db: Session | None, skill_id: str) -> LoadedSkill | None:
        if not self._cache:
            self.discover_from_disk()
        skill = self._cache.get(skill_id)
        if skill is None:
            return None
        if db is not None:
            rec = db.get(SkillRegistryRecord, skill_id)
            if rec is not None:
                skill.is_enabled = rec.is_enabled
        return skill

    def list_skills(self, db: Session, category: str | None = None, enabled_only: bool = False) -> list[LoadedSkill]:
        if not self._cache:
            self.sync_to_db(db)
        records = {r.skill_id: r for r in db.scalars(select(SkillRegistryRecord)).all()}
        out: list[LoadedSkill] = []
        for sid, skill in self._cache.items():
            if sid in records:
                skill.is_enabled = records[sid].is_enabled
            if category and skill.manifest.get("category") != category:
                continue
            if enabled_only and not skill.is_enabled:
                continue
            out.append(skill)
        return out

    def set_enabled(self, db: Session, skill_id: str, enabled: bool) -> SkillRegistryRecord:
        rec = db.get(SkillRegistryRecord, skill_id)
        if rec is None:
            raise ValueError(f"Unknown skill '{skill_id}'")
        rec.is_enabled = enabled
        db.commit()
        db.refresh(rec)
        if skill_id in self._cache:
            self._cache[skill_id].is_enabled = enabled
        return rec


skills_registry = SkillsRegistry()
