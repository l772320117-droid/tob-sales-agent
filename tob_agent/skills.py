"""Skill 加载器：从 skills/ 目录读取 Antigravity 风格的 SKILL.md + skill.json。"""
import json
from pathlib import Path

from .config import resolve

VALID_HANDLERS = {"lead", "research", "outreach", "discovery", "proposal", "objection", "closing"}


def parse_skill_md(text):
    """极简 YAML frontmatter 解析器（无需 PyYAML）。"""
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    front = {}
    body = text
    if lines and lines[0].strip() == "---":
        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                end_idx = i
                break
        if end_idx is not None:
            for line in lines[1:end_idx]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    front[k.strip()] = v.strip().strip('"').strip("'")
            body = "\n".join(lines[end_idx + 1:]).strip()
    return front, body


def load_skills(cfg):
    root = Path(resolve(cfg, cfg.get("skills_dir", "skills")))
    if not root.exists():
        return []
    skills = []
    for sub in sorted(root.iterdir()):
        if not sub.is_dir():
            continue
        md_file = sub / "SKILL.md"
        json_file = sub / "skill.json"
        if not md_file.exists() or not json_file.exists():
            continue
        try:
            meta = json.loads(json_file.read_text(encoding="utf-8"))
            front, body = parse_skill_md(md_file.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"⚠ 加载 Skill 失败（{sub.name}）：{e}", flush=True)
            continue
        handler = meta.get("handler") or meta.get("id")
        if handler not in VALID_HANDLERS:
            print(f"⚠ 跳过未知 handler 的 Skill：{sub.name} ({handler})", flush=True)
            continue
        meta["id"] = handler
        meta["handler"] = handler
        meta["folder"] = sub.name
        meta["skill_name"] = front.get("name") or sub.name
        meta["description"] = front.get("description") or meta.get("short", "")
        meta["instructions"] = body
        meta.setdefault("interactive", False)
        skills.append(meta)
    skills.sort(key=lambda s: (int(s.get("order", 99)), s["folder"]))
    return skills
