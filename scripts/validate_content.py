from datetime import date
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"


def load_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def load_registry(name):
    data = load_yaml(CONTENT / name)
    return {item["id"]: item for item in data}


domains = load_registry("domains.yaml")
stages = load_registry("stages.yaml")
roles = load_registry("roles.yaml")
scenes = load_registry("scenes.yaml")
source_items = load_yaml(CONTENT / "sources.yaml")
sources = {item["id"]: item for item in source_items}

required = [
    "id", "title", "slug", "summary", "depth", "domains", "stages",
    "age_min_months", "age_max_months", "roles", "audience", "sex_relevance",
    "scenes", "urgency", "risk_domains", "sensitivity", "review_required",
    "jurisdiction", "reading_time", "last_verified", "review_due", "version",
    "status", "authors", "reviewers", "sources", "source_policy",
    "copyright_check", "disclaimer",
]
enums = {
    "depth": {"core", "brief"},
    "audience": {"general", "parent-facing", "teen-facing", "adult-only"},
    "sex_relevance": {"all", "female", "male", "sex-specific"},
    "urgency": {"critical", "caution", "info"},
    "sensitivity": {"normal", "sensitive", "restricted"},
    "status": {"draft", "review", "published", "deprecated"},
}
risk_allowed = {
    "legal", "medical", "financial", "privacy", "security", "safeguarding",
    "developmental", "general",
}
high_risk_domains = {"legal", "medical", "financial", "privacy", "security", "safeguarding", "developmental"}
review_allowed = {
    "medical", "pediatrics", "obstetrics", "geriatrics", "psychology", "legal",
    "financial", "education", "ethics",
}
disclaimer_allowed = {"legal", "medical", "financial", "general"}

guides = []
for path in sorted((CONTENT / "guides").rglob("*.md")):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        guides.append((path, {}, text))
        continue
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        data = {}
    guides.append((path, data, text))

issues = []
warnings = []
notes = []


def error(path, message):
    issues.append(f"{path.relative_to(ROOT)}: {message}")


def warn(path, message):
    warnings.append(f"{path.relative_to(ROOT)}: {message}")


def note(path, message):
    notes.append(f"{path.relative_to(ROOT)}: {message}")


source_path = CONTENT / "sources.yaml"
source_ids = set()
for item in source_items:
    source_id = item.get("id")
    if source_id in source_ids:
        error(source_path, f"duplicate source id {source_id}")
    source_ids.add(source_id)
    if item.get("tier") not in {"A", "B", "C", "T", "W"}:
        error(source_path, f"{source_id}: bad tier {item.get('tier')}")
    if item.get("tier") == "A" and item.get("type") not in {"law", "regulation", "standard"}:
        error(source_path, f"{source_id}: tier A requires law/regulation/standard type")
    if item.get("tier") == "D":
        error(source_path, f"{source_id}: tier D cannot be a registered fact source")
    if item.get("tier") == "W" and item.get("usage") != "link-only":
        error(source_path, f"{source_id}: tier W must use link-only usage")
    if item.get("usage") not in {"paraphrase", "link-only"}:
        error(source_path, f"{source_id}: bad usage {item.get('usage')}")
    for key in ("title", "issuer", "url", "accessed_at", "next_review"):
        if not item.get(key):
            error(source_path, f"{source_id}: missing {key}")


ids = {}
slugs = {}
for path, data, text in guides:
    if not data:
        error(path, "missing or invalid YAML frontmatter")
        continue
    for key in required:
        if key not in data:
            error(path, f"missing {key}")
    for key in ("id", "slug"):
        if key in data and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(data[key])):
            error(path, f"{key} not kebab-case: {data[key]}")
    if data.get("id") in ids:
        error(path, f"duplicate id {data.get('id')} with {ids[data['id']].relative_to(ROOT)}")
    else:
        ids[data.get("id")] = path
    if data.get("slug") in slugs:
        error(path, f"duplicate slug {data.get('slug')} with {slugs[data['slug']].relative_to(ROOT)}")
    else:
        slugs[data.get("slug")] = path

    if data.get("slug") != path.stem:
        error(path, f"slug {data.get('slug')} must equal filename {path.stem}")
    if data.get("id") != data.get("slug"):
        error(path, f"id {data.get('id')} must equal slug {data.get('slug')}")
    title = str(data.get("title", ""))
    summary = str(data.get("summary", ""))
    title_hanzi = len(re.findall(r"[\u4e00-\u9fff]", title))
    if not 10 <= title_hanzi <= 30:
        error(path, f"title Chinese chars {title_hanzi} outside 10-30: {title}")
    summary_length = len(re.sub(r"\s", "", summary))
    if not 50 <= summary_length <= 100:
        error(path, f"summary length {summary_length} outside 50-100")

    body = text.split("---\n", 2)[-1].partition("## 来源与核验\n")[0]
    body_hanzi = len(re.findall(r"[\u4e00-\u9fff]", body))
    band = {"core": (1200, 2800), "brief": (600, 1400)}.get(data.get("depth"))
    if band and not band[0] <= body_hanzi <= band[1]:
        length_note = str(data.get("length_note") or "").strip()
        message = (
            f"正文 {body_hanzi} 汉字超出 {data.get('depth')} 区间 {band[0]}–{band[1]}"
        )
        if len(length_note) >= 10:
            note(path, f"{message}（已声明：{length_note}）")
        elif length_note:
            error(path, f"length_note 过短（{len(length_note)} 字 < 10）：{length_note}")
        else:
            warn(path, message)

    for key, allowed in enums.items():
        if key in data and data[key] not in allowed:
            error(path, f"bad {key}: {data[key]}")
    for key, registry, maximum in (
        ("domains", domains, 3), ("stages", stages, 3),
        ("roles", roles, 2), ("scenes", scenes, 3),
    ):
        values = data.get(key)
        if not isinstance(values, list):
            error(path, f"{key} not list")
            continue
        if not 1 <= len(values) <= maximum:
            error(path, f"{key} length {len(values)} outside 1-{maximum}")
        for value in values:
            if value not in registry:
                error(path, f"unknown {key} {value}")

    age_min = data.get("age_min_months")
    age_max = data.get("age_max_months")
    if not isinstance(age_min, int) or not isinstance(age_max, int) or not 0 <= age_min <= age_max <= 1440:
        error(path, f"bad age range {age_min}-{age_max}")
    if isinstance(age_min, int) and isinstance(age_max, int):
        for stage_id in data.get("stages", []):
            if stage_id in stages:
                stage = stages[stage_id]
                stage_min = stage["age_min"] * 12
                stage_max = stage["age_max"] * 12
                if age_max < stage_min or age_min > stage_max:
                    error(path, f"stage {stage_id} ({stage_min}-{stage_max} months) does not intersect age {age_min}-{age_max}")
        span_terms = ("跨", "不同阶段", "全年龄", "各年龄段", "成年", "退休到高龄", "青年到中年", "第一份工作到中年")
        if age_max - age_min > 240 and not any(word in summary for word in span_terms):
            warn(path, "age span >240 months but summary lacks span rationale")

    for context in data.get("contexts", []):
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(context)):
            error(path, f"bad context {context}")

    risks = data.get("risk_domains", [])
    if not risks:
        error(path, "risk_domains empty")
    for risk in risks:
        if risk not in risk_allowed:
            error(path, f"unknown risk {risk}")
    for review_role in data.get("review_required", []):
        if review_role not in review_allowed:
            error(path, f"unknown review role {review_role}")
    if set(risks) & high_risk_domains and not data.get("review_required"):
        error(path, "high risk without review_required")

    jurisdiction = data.get("jurisdiction", {})
    if jurisdiction.get("level") not in {"national", "local", "mixed"}:
        error(path, "bad jurisdiction.level")
    if jurisdiction.get("level") in {"local", "mixed"} and not jurisdiction.get("regions"):
        error(path, "local/mixed without regions")

    try:
        verified = date.fromisoformat(str(data.get("last_verified")))
        due = date.fromisoformat(str(data.get("review_due")))
        if due <= verified:
            error(path, "review_due not after last_verified")
        if set(risks) & {"legal", "financial"} and (due - verified).days > 184:
            error(path, "legal/financial review_due >6 months")
    except ValueError:
        error(path, "bad date")

    if data.get("version") != 1:
        warn(path, f"version {data.get('version')}")
    if data.get("status") == "draft" and data.get("reviewers") != []:
        error(path, "draft reviewers not empty")
    if data.get("source_policy") not in {"domestic-official-v1", "verified-web-v2"}:
        error(path, "bad source_policy")

    guide_sources = data.get("sources", [])
    if len(guide_sources) < 1:
        error(path, "no sources")
    if data.get("source_policy") == "verified-web-v2":
        selected_tiers = [sources[s].get("tier") for s in guide_sources if s in sources]
        if "W" in selected_tiers:
            error(path, "tier W cannot support facts in guide sources")
        if "T" in selected_tiers and not (set(selected_tiers) & {"A", "B"}):
            error(path, "tier T needs an A/B anchor")
    if set(risks) & high_risk_domains and len(guide_sources) < 2:
        error(path, "high risk fewer than 2 sources")
    if data.get("audience") == "adult-only" and isinstance(age_min, int) and age_min < 216:
        error(path, "adult-only guide includes readers under 18")
    if set(risks) & high_risk_domains:
        selected_sources = [sources[source_id] for source_id in guide_sources if source_id in sources]
        issuers = {item.get("issuer") for item in selected_sources}
        tiers = {item.get("tier") for item in selected_sources}
        if len(issuers) < 2:
            error(path, "high risk sources lack two distinct issuing bodies")
        eligible_count = sum(item.get("tier") in {"A", "B"} for item in selected_sources)
        if not ("A" in tiers and "B" in tiers) and eligible_count < 2:
            error(path, "high risk sources need A+B or two independent A/B sources")
    for source_id in guide_sources:
        if source_id not in sources:
            error(path, f"unknown source {source_id}")
        elif sources[source_id].get("url_status") != "verified":
            error(path, f"source not verified {source_id}")

    inline_sources = set(re.findall(r"\[\[src:([^\]]+)\]\]", text))
    for source_id in inline_sources:
        if source_id not in sources:
            error(path, f"inline unknown source {source_id}")
        elif source_id not in guide_sources:
            error(path, f"inline source not in frontmatter: {source_id}")
    for source_id in guide_sources:
        if source_id not in inline_sources:
            warn(path, f"source not cited inline: {source_id}")

    related = data.get("related", [])
    if not 2 <= len(related) <= 4:
        error(path, f"related length {len(related)} outside 2-4")
    for related_id in related:
        if related_id in (data.get("id"), data.get("slug")):
            error(path, "related self")

    copyright_check = data.get("copyright_check", {})
    if not copyright_check.get("checked_at") or not copyright_check.get("checker") or not isinstance(copyright_check.get("third_party_assets"), list):
        error(path, "bad copyright_check")
    for disclaimer in data.get("disclaimer", []):
        if disclaimer not in disclaimer_allowed:
            error(path, f"bad disclaimer {disclaimer}")

    headings = re.findall(r"^##\s+(.+)$", text, re.M)
    for heading in ("先做这一步", "你会遇到什么", "适用边界", "具体怎么做", "去哪里求助", "常见错版与谣言", "来源与核验"):
        if heading not in headings:
            error(path, f"missing section {heading}")
    if set(risks) & {"legal", "financial"} and "证据与记录" not in headings:
        error(path, "missing 证据与记录")

    # 2.10 第 10 条：点名错版，例子必须真
    misconceptions = data.get("misconceptions")
    if not isinstance(misconceptions, list) or not misconceptions:
        error(path, "missing misconceptions（至少点名一条读者带着来的错话）")
    else:
        section = re.search(r"^## 常见错版与谣言\s*$([\s\S]*?)(?=^## |\Z)", text, re.M)
        section_body = section.group(1) if section else ""
        bullets = len(re.findall(r"^-\s+", section_body, re.M))
        if bullets < len(misconceptions):
            error(
                path,
                f"常见错版与谣言 列表项 {bullets} 少于 frontmatter 条数 {len(misconceptions)}",
            )
        for index, item in enumerate(misconceptions, 1):
            if not isinstance(item, dict):
                error(path, f"misconceptions[{index}] not a mapping")
                continue
            for key in ("wrong", "fact", "sources"):
                if not item.get(key):
                    error(path, f"misconceptions[{index}]: missing {key}")
            wrong = str(item.get("wrong", ""))
            if len(re.findall(r"[\u4e00-\u9fff]", wrong)) < 6:
                error(path, f"misconceptions[{index}]: wrong 太短，须原样引述读者那句错话")
            source_ids = item.get("sources") or []
            if not isinstance(source_ids, list) or not source_ids:
                error(path, f"misconceptions[{index}]: sources must be a non-empty list")
                source_ids = []
            for source_id in source_ids:
                if source_id not in sources:
                    error(path, f"misconceptions[{index}]: unknown source {source_id}")
                elif sources[source_id].get("tier") not in {"A", "B"}:
                    error(path, f"misconceptions[{index}]: source {source_id} not A/B")
                elif source_id not in guide_sources:
                    error(path, f"misconceptions[{index}]: source {source_id} not in frontmatter sources")
            example = item.get("example")
            if example is not None:
                if not isinstance(example, dict):
                    error(path, f"misconceptions[{index}]: example not a mapping")
                else:
                    report_source = example.get("report_source")
                    note_text = example.get("note")
                    if not report_source or not note_text:
                        error(path, f"misconceptions[{index}]: example needs report_source and note")
                    elif report_source not in sources:
                        error(path, f"misconceptions[{index}]: unknown report_source {report_source}")
                    elif sources[report_source].get("url_status") != "verified":
                        error(path, f"misconceptions[{index}]: report_source not verified")
                    elif report_source not in guide_sources:
                        error(path, f"misconceptions[{index}]: report_source not in frontmatter sources")

    if data.get("sex_relevance") not in {"all", "sex-specific"} and not any(word in text for word in ("生理", "怀孕", "孕产", "男性", "女性", "性别")):
        warn(path, "sex-specific marker without explicit boundary text")

for path, data, _ in guides:
    for related_id in data.get("related", []):
        if related_id not in ids and related_id not in slugs:
            error(path, f"unknown related {related_id}")

claim_count = 0
for path, data, text in guides:
    if not data or not set(data.get("risk_domains", [])) & high_risk_domains:
        continue
    claim_path = CONTENT / "review" / "claims" / f"{data.get('id')}.yaml"
    if not claim_path.exists():
        error(path, "missing high-risk claim audit")
        continue
    try:
        claim_data = load_yaml(claim_path)
    except yaml.YAMLError:
        error(claim_path, "invalid YAML")
        continue
    if claim_data.get("guide") != data.get("id"):
        error(claim_path, "guide does not match filename")
    claims = claim_data.get("claims")
    if not isinstance(claims, list) or not claims:
        error(claim_path, "claims must be a non-empty list")
        continue
    claim_ids = set()
    claim_count += len(claims)
    for claim in claims:
        claim_id = claim.get("id")
        if claim_id in claim_ids:
            error(claim_path, f"duplicate claim id {claim_id}")
        claim_ids.add(claim_id)
        if not claim.get("claim") or claim.get("priority") not in {"P0", "P1"}:
            error(claim_path, f"{claim_id}: missing claim or priority")
        if not isinstance(claim.get("sources"), list) or not claim["sources"]:
            error(claim_path, f"{claim_id}: missing sources")
        for source_id in claim.get("sources", []):
            if source_id not in sources:
                error(claim_path, f"{claim_id}: unknown source {source_id}")
            elif source_id not in data.get("sources", []):
                error(claim_path, f"{claim_id}: source not in guide frontmatter {source_id}")
        if not claim.get("checked_by") or not claim.get("checked_at"):
            error(claim_path, f"{claim_id}: missing check record")
        if data.get("source_policy") == "verified-web-v2":
            if not claim.get("locator") or not claim.get("opened_at"):
                error(claim_path, f"{claim_id}: missing locator or opened_at")
            if claim.get("verification") != "verified-external":
                error(claim_path, f"{claim_id}: verification must be verified-external")
        if claim.get("status") not in {"pending-professional-review", "approved", "rejected"}:
            error(claim_path, f"{claim_id}: bad status")
        if data.get("status") == "published" and claim.get("status") != "approved":
            error(claim_path, f"{claim_id}: published guide has unapproved claim")

print(f"guides {len(guides)}")
print(f"sources {len(sources)}")
print(f"claims {claim_count}")
print(f"issues {len(issues)}")
for issue in issues:
    print(f"ERROR {issue}")
print(f"warnings {len(warnings)}")
for warning in warnings:
    print(f"WARN {warning}")
if notes:
    print(f"notes {len(notes)}")
    for item in notes:
        print(f"NOTE {item}")
sys.exit(1 if issues else 0)
