#!/usr/bin/env python3
"""校验 book.yaml、glossary.yaml、checklists 与 redirects.yaml 的结构一致性。

与 validate_content.py 分工：
- validate_content.py：指南、来源、断言；
- validate_structure.py：书目、词条、清单、跳转表。

用法：python scripts/validate_structure.py
"""

from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"

issues = []
warnings = []


def error(message):
    issues.append(message)


def warn(message):
    warnings.append(message)


def load_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not match:
        raise ValueError(f"{path.name}: 缺少 YAML Frontmatter")
    return yaml.safe_load(match.group(1)), match.group(2)


stages = load_yaml(CONTENT / "stages.yaml")
stage_ids = [item["id"] for item in stages]
scenes = load_yaml(CONTENT / "scenes.yaml")
scene_ids = {item["id"] for item in scenes}
sources = load_yaml(CONTENT / "sources.yaml")
source_ids = {item["id"] for item in sources}
guides = []
for path in (CONTENT / "guides").rglob("*.md"):
    data, _ = load_frontmatter(path)
    guides.append((path, data))
guide_ids = {data["id"] for _, data in guides}
guide_slugs = {data["slug"] for _, data in guides}

# 1. book.yaml
book_path = CONTENT / "book.yaml"
if not book_path.exists():
    error("content/book.yaml: 文件不存在")
else:
    book = load_yaml(book_path)
    for field in ("title", "subtitle", "edition", "volumes", "volume_structure", "back_matter", "exclude"):
        if field not in book:
            error(f"content/book.yaml: 缺少字段 {field}")
    volumes = book.get("volumes") or []
    if len(volumes) != 5:
        error(f"content/book.yaml: 应为 5 卷，实际 {len(volumes)}")
    volume_ids = [item.get("id") for item in volumes]
    if len(set(volume_ids)) != len(volume_ids):
        error("content/book.yaml: 卷 id 重复")
    covered = []
    for item in volumes:
        unknown = [stage for stage in item.get("stages", []) if stage not in stage_ids]
        if unknown:
            error(f"content/book.yaml: 卷 {item.get('id')} 含未知阶段 {unknown}")
        covered.extend(item.get("stages", []))
    if len(set(covered)) != len(covered):
        error("content/book.yaml: 同一个阶段被分到多个卷")
    missing = [stage for stage in stage_ids if stage not in covered]
    if missing:
        error(f"content/book.yaml: 未分配阶段 {missing}")

# 2. glossary.yaml
glossary_path = CONTENT / "glossary.yaml"
terms = []
if not glossary_path.exists():
    error("content/glossary.yaml: 文件不存在")
else:
    terms = load_yaml(glossary_path) or []
    if not isinstance(terms, list):
        error("content/glossary.yaml: 顶层应为列表")
        terms = []
    term_ids = set()
    aliases = {}
    for item in terms:
        term_id = item.get("id")
        if not term_id:
            error("content/glossary.yaml: 存在无 id 的词条")
            continue
        if term_id in term_ids:
            error(f"content/glossary.yaml: id 重复 {term_id}")
        term_ids.add(term_id)
        for field in ("title", "summary", "definition", "not_what", "why_it_matters", "sources", "status"):
            if not item.get(field):
                error(f"content/glossary.yaml: {term_id} 缺少 {field}")
        for alias in item.get("aliases", []):
            key = str(alias)
            if key in aliases and aliases[key] != term_id:
                error(f"content/glossary.yaml: 别名 {key} 同时指向 {aliases[key]} 与 {term_id}")
            aliases[key] = term_id
        for guide_id in item.get("related_guides", []):
            if guide_id not in guide_ids and guide_id not in guide_slugs:
                error(f"content/glossary.yaml: {term_id} 引用未知指南 {guide_id}")
        for source_id in item.get("sources", []):
            if source_id not in source_ids:
                error(f"content/glossary.yaml: {term_id} 引用未知来源 {source_id}")
        if item.get("status") not in {"draft", "published", "deprecated"}:
            error(f"content/glossary.yaml: {term_id} 状态非法 {item.get('status')}")
        high_risk = set(item.get("risk_domains", [])) & {"legal", "medical", "financial", "privacy", "security", "safeguarding", "developmental"}
        if high_risk and len(item.get("sources", [])) < 2:
            error(f"content/glossary.yaml: {term_id} 高风险词条少于 2 个来源")
        summary_cn = len(re.findall(r"[\u4e00-\u9fff]", item.get("summary", "")))
        definition_cn = len(re.findall(r"[\u4e00-\u9fff]", item.get("definition", "")))
        if summary_cn < 20 or summary_cn > 100:
            warn(f"content/glossary.yaml: {term_id} summary 汉字数 {summary_cn}，建议 40–80")
        if definition_cn < 60 or definition_cn > 300:
            warn(f"content/glossary.yaml: {term_id} definition 汉字数 {definition_cn}，建议 80–200")

# 2.1 每篇指南至少要有 1 个词条入口，否则读者从关键词走不进去
covered_guides = set()
for item in terms:
    covered_guides.update(item.get("related_guides", []))
for _, data in guides:
    guide_id = data.get("id")
    if guide_id and guide_id not in covered_guides:
        warn(f"content/glossary.yaml: 指南 {guide_id} 没有任何词条入口")

# 3. checklists
checklist_dir = CONTENT / "checklists"
checklists = []
if not checklist_dir.exists():
    error("content/checklists/: 目录不存在")
else:
    checklist_ids = set()
    checklist_slugs = set()
    for path in sorted(checklist_dir.glob("*.md")):
        try:
            data, _ = load_frontmatter(path)
        except ValueError as exc:
            error(str(exc))
            continue
        checklists.append(data)
        check_id = data.get("id")
        slug = data.get("slug")
        if not check_id or not slug:
            error(f"{path.name}: 缺少 id 或 slug")
            continue
        if check_id in checklist_ids:
            error(f"{path.name}: id 重复 {check_id}")
        if slug in checklist_slugs:
            error(f"{path.name}: slug 重复 {slug}")
        checklist_ids.add(check_id)
        checklist_slugs.add(slug)
        if not data.get("items"):
            error(f"{path.name}: items 为空")
        for stage in data.get("stages", []):
            if stage not in stage_ids:
                error(f"{path.name}: 未知阶段 {stage}")
        for scene in data.get("scenes", []):
            if scene not in scene_ids:
                error(f"{path.name}: 未知场景 {scene}")
        for item in data.get("items", []):
            if not item.get("text"):
                error(f"{path.name}: 存在无 text 的条目")
            guide_id = item.get("guide")
            if guide_id not in guide_ids and guide_id not in guide_slugs:
                error(f"{path.name}: 条目引用未知指南 {guide_id}")

# 4. redirects.yaml
redirects_path = CONTENT / "redirects.yaml"
if not redirects_path.exists():
    error("content/redirects.yaml: 文件不存在")
else:
    redirects = load_yaml(redirects_path) or []
    if not isinstance(redirects, list):
        error("content/redirects.yaml: 顶层应为列表")
    seen = set()
    for item in redirects if isinstance(redirects, list) else []:
        if not isinstance(item, dict) or not item.get("from") or not item.get("to"):
            error("content/redirects.yaml: 条目必须包含 from 与 to")
            continue
        if item["from"] in seen:
            error(f"content/redirects.yaml: from 重复 {item['from']}")
        seen.add(item["from"])

print(f"book volumes {len(book.get('volumes', [])) if book_path.exists() else 0}")
print(f"glossary terms {len(terms)}")
print(f"checklists {len(checklists)}")
print(f"guides {len(guides)}")
print(f"issues {len(issues)}")
for issue in issues:
    print(f"ERROR {issue}")
print(f"warnings {len(warnings)}")
for warning in warnings:
    print(f"WARN {warning}")
sys.exit(1 if issues else 0)
