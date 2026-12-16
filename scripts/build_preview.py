from html import escape
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GUIDE = "rent-deposit-and-filing"

def load_taxonomy():
    """分类名称只从 content/*.yaml 读取，避免脚本里再维护一份会漂移的对照表。"""
    def load(name):
        items = yaml.safe_load((ROOT / "content" / f"{name}.yaml").read_text(encoding="utf-8"))
        return items

    stages = load("stages")
    domains = load("domains")
    roles = load("roles")
    stage_names = {item["id"]: item["title"] for item in stages}
    domain_names = {item["id"]: item["title"] for item in domains}
    role_names = {item["id"]: item["title"] for item in roles}
    return stage_names, domain_names, role_names


STAGE_NAMES, DOMAIN_NAMES, ROLE_NAMES = load_taxonomy()


def inline(text, source_numbers):
    rendered = escape(str(text), quote=False)
    rendered = re.sub(
        r"\[\[src:([^\]]+)\]\]",
        lambda match: (
            f'<sup class="citation"><a href="#source-{source_numbers[match.group(1)]}" '
            f'aria-label="查看来源{source_numbers[match.group(1)]}">'
            f'[{source_numbers[match.group(1)]}]</a></sup>'
        ),
        rendered,
    )
    rendered = re.sub(r"`([^`]+)`", r"<code>\1</code>", rendered)
    rendered = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", rendered)

    def markdown_link(match):
        href = match.group(2)
        if not re.match(r"https?://|#", href):
            return match.group(0)
        return f'<a href="{escape(href, quote=True)}" rel="noopener noreferrer">{match.group(1)}</a>'

    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", markdown_link, rendered)


def is_block_start(lines, index):
    line = lines[index].strip()
    return bool(
        not line
        or re.match(r"^#{1,6}\s", line)
        or re.match(r"^[-*+]\s", line)
        or re.match(r"^\d+\.\s", line)
        or line.startswith("|")
    )


def split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def render_markdown(body, source_numbers):
    lines = body.replace("\r\n", "\n").split("\n")
    output = []
    headings = []
    index = 0
    section_number = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2)
            section_number += 1
            anchor = f"section-{section_number}"
            if level == 2:
                headings.append((anchor, title))
                output.append(f'<h2 id="{anchor}">{inline(title, source_numbers)}</h2>')
            elif level == 3:
                output.append(f'<h3 id="{anchor}">{inline(title, source_numbers)}</h3>')
            else:
                output.append(f'<h{level} id="{anchor}">{inline(title, source_numbers)}</h{level}>')
            index += 1
            continue
        if stripped.startswith("|") and index + 1 < len(lines) and re.match(
            r"^\|?[\s:|-]+\|?$", lines[index + 1].strip()
        ):
            headers = split_row(lines[index])
            index += 2
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(split_row(lines[index]))
                index += 1
            output.append('<div class="table-scroll"><table><thead><tr>')
            output.extend(f"<th>{inline(cell, source_numbers)}</th>" for cell in headers)
            output.append("</tr></thead><tbody>")
            for row in rows:
                output.append("<tr>")
                output.extend(f"<td>{inline(cell, source_numbers)}</td>" for cell in row)
                output.append("</tr>")
            output.append("</tbody></table></div>")
            continue
        item = re.match(r"^([-*+]|\d+\.)\s+(.+)$", stripped)
        if item:
            ordered = item.group(1)[0].isdigit()
            tag = "ol" if ordered else "ul"
            output.append(f"<{tag}>")
            while index < len(lines):
                current = re.match(r"^([-*+]|\d+\.)\s+(.+)$", lines[index].strip())
                if not current or current.group(1)[0].isdigit() != ordered:
                    break
                output.append(f"<li>{inline(current.group(2), source_numbers)}</li>")
                index += 1
            output.append(f"</{tag}>")
            continue
        paragraph = [stripped]
        index += 1
        while index < len(lines) and not is_block_start(lines, index):
            paragraph.append(lines[index].strip())
            index += 1
        text = "<br>".join(inline(part, source_numbers) for part in paragraph)
        output.append(f"<p>{text}</p>")
    return "\n".join(output), headings


def list_text(values, names):
    return "、".join(names.get(value, str(value)) for value in values)


AUDIENCE_LABELS = {
    "adult-only": "仅成年读者",
    "general": "成年读者为主，兼供家长与照护者参考",
    "teen-facing": "含青少年读者",
    "parent-facing": "供家长或监护人阅读",
}
SEX_LABELS = {
    "all": "通用内容，不分性别",
    "sex-specific": "与性别相关，正文说明适用范围",
}
RISK_LABELS = {
    "legal": "法律", "financial": "金融", "medical": "医疗", "security": "人身安全",
    "safeguarding": "未成年人保护", "privacy": "个人信息", "general": "一般生活风险",
    "developmental": "发育与成长",
    "education": "教育", "pediatrics": "儿科", "geriatrics": "老年医学",
    "psychology": "心理", "obstetrics": "产科", "ethics": "伦理",
}


def labels(values, mapping, empty="未标注"):
    if not values:
        return empty
    return "、".join(mapping.get(value, str(value)) for value in values)


def normalize_dates(data):
    """YAML 会把未加引号的日期解析成 date，统一转成 ISO 字符串再进模板。"""
    for key in ("last_verified", "review_due"):
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            data[key] = value.isoformat()
    return data


def metadata_rows(data):
    jurisdiction = data["jurisdiction"]
    regions = "、".join(jurisdiction.get("regions", []))
    scope = f"{regions}；{jurisdiction['note']}" if regions else f"全国通用；{jurisdiction['note']}"
    rows = [
        ("内容类型", "核心指南" if data["depth"] == "core" else "简短指南"),
        ("适用年龄", f'{data["age_min_months"] // 12}—{data["age_max_months"] // 12}岁'),
        ("人生阶段", list_text(data["stages"], STAGE_NAMES)),
        ("知识领域", list_text(data["domains"], DOMAIN_NAMES)),
        ("适用角色", list_text(data["roles"], ROLE_NAMES)),
        ("读者范围", AUDIENCE_LABELS.get(data["audience"], str(data["audience"]))),
        ("性别相关性", SEX_LABELS.get(data["sex_relevance"], str(data["sex_relevance"]))),
        ("适用地区", scope),
        ("风险类型", labels(data.get("risk_domains"), RISK_LABELS)),
        ("阅读时长", f'约{data["reading_time"]}分钟'),
        ("作者", "编辑组"),
    ]
    return "\n".join(
        f'<div class="meta-row"><dt>{escape(label)}</dt><dd>{escape(str(value))}</dd></div>'
        for label, value in rows
    )


def claims_markup(claims, source_by_id):
    return "\n".join(
        '<article class="claim-card">'
        f'<div class="claim-top"><span class="claim-id">{escape(claim["id"].upper())}</span>'
        f'<span class="priority">{escape(claim["priority"])}</span>'
        '</div>'
        f'<p>{escape(claim["claim"])}</p>'
        '<div class="claim-sources">依据：'
        + "、".join(
            f'<a href="{escape(source_by_id[source_id]["url"], quote=True)}" '
            f'rel="noopener noreferrer">{escape(source_by_id[source_id]["title"])}</a>'
            for source_id in claim["sources"]
        )
        + '</div></article>'
        for claim in claims
    )


CSS = r"""
:root {
  color-scheme: light;
  --paper: #fffefb;
  --canvas: #f4f5f2;
  --ink: #172b3a;
  --muted: #64737d;
  --line: #dfe4e3;
  --accent: #166b74;
  --accent-soft: #e7f2f1;
  --warm: #9a5b20;
  --warm-soft: #fbf1e4;
  --shadow: 0 18px 55px rgba(23, 43, 58, .12);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-synthesis: none;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; scroll-padding-top: 96px; }
body { margin: 0; background: var(--canvas); color: var(--ink); line-height: 1.8; }
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 3px; }
button { font: inherit; }
button, a { -webkit-tap-highlight-color: transparent; }
button:focus-visible, a:focus-visible { outline: 3px solid #e2a34c; outline-offset: 3px; }
.site-header { position: sticky; top: 0; z-index: 20; height: 68px; border-bottom: 1px solid var(--line); background: rgba(255, 254, 251, .96); backdrop-filter: blur(14px); }
.header-inner { max-width: 1400px; height: 100%; margin: auto; padding: 0 32px; display: flex; align-items: center; gap: 24px; }
.brand { display: flex; align-items: center; gap: 11px; color: var(--ink); text-decoration: none; font-weight: 750; letter-spacing: .04em; white-space: nowrap; }
.brand-mark { display: grid; place-items: center; width: 31px; height: 31px; border-radius: 9px; background: var(--ink); color: white; font-family: Georgia, serif; font-size: 19px; }
.breadcrumb { display: flex; gap: 9px; color: var(--muted); font-size: 13px; min-width: 0; }
.breadcrumb span:last-child { color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.header-actions { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 38px; padding: 7px 13px; border: 1px solid var(--line); border-radius: 9px; background: var(--paper); color: var(--ink); cursor: pointer; font-size: 13px; font-weight: 650; }
.button:hover { border-color: #aebfbe; background: #f7faf8; }
.button.primary { border-color: var(--accent); background: var(--accent); color: #fff; }
.button.primary:hover { background: #115c64; }
.button svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.layout { max-width: 1400px; margin: auto; padding: 34px 32px 80px; display: grid; grid-template-columns: 230px minmax(0, 820px) 190px; justify-content: center; gap: 44px; }
.sidebar { position: sticky; top: 102px; align-self: start; max-height: calc(100vh - 126px); overflow: auto; }
.sidebar-label { margin: 0 0 15px; color: var(--muted); font-size: 11px; font-weight: 750; letter-spacing: .16em; }
.toc { display: grid; gap: 3px; }
.toc a { display: block; padding: 7px 10px; border-left: 2px solid transparent; color: var(--muted); font-size: 13px; line-height: 1.55; text-decoration: none; }
.toc a:hover, .toc a.active { border-left-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.review-mini { margin-top: 28px; padding: 15px; border: 1px solid #eadac4; border-radius: 12px; background: var(--warm-soft); font-size: 12px; color: #73502f; }
.review-mini strong { display: block; margin-bottom: 5px; color: var(--warm); }
main { min-width: 0; }
.hero { padding: 8px 0 30px; border-bottom: 1px solid var(--line); }
.eyebrow { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
.chip { display: inline-flex; align-items: center; min-height: 26px; padding: 3px 9px; border-radius: 6px; background: #e9eeec; color: #4c5d64; font-size: 11px; font-weight: 650; }
.chip.status { background: var(--warm-soft); color: var(--warm); }
h1 { max-width: 760px; margin: 0 0 18px; font-family: Georgia, "Noto Serif SC", "Songti SC", SimSun, serif; font-size: clamp(32px, 4vw, 46px); font-weight: 700; line-height: 1.32; letter-spacing: -.035em; }
.lead { margin: 0; color: #53636d; font-size: 17px; line-height: 1.9; }
.byline { display: flex; flex-wrap: wrap; gap: 8px 18px; margin-top: 21px; color: var(--muted); font-size: 12px; }
.article { padding-top: 12px; font-size: 17px; line-height: 1.95; }
.article > h2 { margin: 52px 0 20px; padding-top: 14px; border-top: 1px solid var(--line); font-family: Georgia, "Noto Serif SC", "Songti SC", SimSun, serif; font-size: 27px; line-height: 1.45; letter-spacing: -.02em; }
.article > h2:first-child { margin-top: 22px; border-top: 0; }
.article h3 { margin: 34px 0 14px; font-size: 19px; line-height: 1.6; }
.article p { margin: 0 0 18px; }
.article ul, .article ol { margin: 0 0 22px; padding-left: 1.45em; }
.article li { margin: 8px 0; padding-left: .25em; }
.article li::marker { color: var(--accent); font-weight: 700; }
.article strong { font-weight: 750; color: #112a38; }
code { padding: 2px 6px; border: 1px solid #dce4e0; border-radius: 5px; background: #f1f5f2; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: .84em; }
.table-scroll { margin: 22px 0 28px; overflow-x: auto; border: 1px solid var(--line); border-radius: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; line-height: 1.75; }
th, td { padding: 13px 16px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
th { background: #edf3f0; color: #344d56; font-weight: 750; }
tr:last-child td { border-bottom: 0; }
tbody tr:nth-child(even) { background: #fafbf8; }
.citation { margin-left: 2px; font-size: .65em; vertical-align: super; line-height: 0; }
.citation a { display: inline-grid; place-items: center; min-width: 18px; height: 18px; padding: 0 3px; border-radius: 5px; background: var(--accent-soft); color: var(--accent); text-decoration: none; font-weight: 750; }
.source-list { list-style: none; padding: 0; }
.source-list > li { position: relative; margin: 0 0 14px; padding: 17px 20px; border: 1px solid var(--line); border-radius: 12px; background: #fafbf8; font-size: 13px; line-height: 1.75; scroll-margin-top: 96px; }
.source-list > li:target { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.source-number { display: inline-grid; place-items: center; width: 23px; height: 23px; margin-right: 8px; border-radius: 7px; background: var(--accent); color: white; font-size: 12px; font-weight: 750; }
.source-title { font-weight: 750; color: var(--ink); }
.source-meta { display: block; margin-top: 6px; color: var(--muted); }
.source-url { overflow-wrap: anywhere; }
.review-callout { margin-top: 42px; padding: 22px 24px; border: 1px solid #eadac4; border-radius: 14px; background: var(--warm-soft); font-size: 13px; color: #73502f; }
.review-callout strong { display: block; margin-bottom: 5px; color: var(--warm); font-size: 14px; }
.article-end { margin-top: 44px; padding-top: 20px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; text-align: center; }
.right-rail { position: sticky; top: 102px; align-self: start; color: var(--muted); font-size: 12px; }
.right-rail dl { display: grid; gap: 16px; margin: 0; }
.right-rail dt { margin-bottom: 3px; color: #879198; font-size: 10px; font-weight: 750; letter-spacing: .12em; }
.right-rail dd { margin: 0; color: #455861; line-height: 1.65; }
.mobile-tools { display: none; }
dialog { width: min(820px, calc(100vw - 32px)); max-height: min(86vh, 900px); padding: 0; border: 1px solid var(--line); border-radius: 18px; background: var(--paper); color: var(--ink); box-shadow: var(--shadow); }
dialog::backdrop { background: rgba(16, 34, 45, .44); backdrop-filter: blur(3px); }
.dialog-header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 22px 26px; border-bottom: 1px solid var(--line); background: var(--paper); }
.dialog-header h2 { margin: 0; font-size: 20px; }
.close-button { display: grid; place-items: center; width: 36px; height: 36px; border: 1px solid var(--line); border-radius: 9px; background: white; color: var(--ink); cursor: pointer; font-size: 22px; line-height: 1; }
.dialog-body { padding: 0 26px 28px; }
.tabs { display: flex; gap: 6px; padding: 16px 0; border-bottom: 1px solid var(--line); }
.tab { min-height: 36px; padding: 6px 12px; border: 0; border-radius: 8px; background: transparent; color: var(--muted); cursor: pointer; font-size: 13px; font-weight: 650; }
.tab[aria-selected="true"] { background: var(--accent-soft); color: var(--accent); }
.tab-panel { padding-top: 20px; }
.tab-panel[hidden] { display: none; }
.meta-list { margin: 0; }
.meta-row { display: grid; grid-template-columns: 120px minmax(0, 1fr); gap: 20px; padding: 13px 0; border-bottom: 1px solid #edf0ed; font-size: 13px; line-height: 1.75; }
.meta-row dt { color: var(--muted); }
.meta-row dd { margin: 0; }
.claim-card { margin-bottom: 12px; padding: 17px; border: 1px solid var(--line); border-radius: 12px; background: #fafbf8; }
.claim-top { display: flex; align-items: center; gap: 7px; font-size: 11px; }
.claim-id { font-weight: 800; }
.priority { padding: 1px 6px; border-radius: 4px; background: #e9eeec; color: #4c5d64; }
.pending { margin-left: auto; color: var(--warm); }
.claim-card p { margin: 10px 0; font-size: 14px; }
.claim-sources { color: var(--muted); font-size: 11px; line-height: 1.7; }
.toc-dialog { width: min(390px, calc(100vw - 32px)); }
.toc-dialog .dialog-body { padding-top: 20px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
@media (max-width: 1180px) {
  .layout { grid-template-columns: 210px minmax(0, 800px); gap: 38px; }
  .right-rail { display: none; }
}
@media (max-width: 860px) {
  .site-header { height: 60px; }
  .header-inner { padding: 0 18px; gap: 12px; }
  .breadcrumb { display: none; }
  .button .optional-label { display: none; }
  .layout { display: block; padding: 0 0 56px; }
  .sidebar { display: none; }
  .hero { margin: 0 20px; padding: 34px 0 26px; }
  h1 { font-size: 34px; }
  .lead { font-size: 16px; }
  .mobile-tools { position: sticky; top: 60px; z-index: 15; display: flex; align-items: center; gap: 10px; margin-top: 12px; padding: 9px 20px; border-bottom: 1px solid var(--line); background: rgba(244, 245, 242, .96); backdrop-filter: blur(12px); }
  .mobile-tools .button { min-height: 34px; background: transparent; }
  .reading-label { margin-left: auto; color: var(--muted); font-size: 11px; }
  .article { padding: 14px 22px 0; font-size: 16px; line-height: 1.95; }
  .article > h2 { margin-top: 44px; font-size: 25px; }
  .article h3 { font-size: 18px; }
  .review-callout { margin-right: 22px; margin-left: 22px; }
  .article-end { margin-right: 22px; margin-left: 22px; }
  .source-list > li { padding: 15px; }
  .meta-row { grid-template-columns: 92px minmax(0, 1fr); gap: 12px; }
}
@media (max-width: 480px) {
  .brand { font-size: 14px; }
  .brand-mark { width: 28px; height: 28px; }
  .header-actions { gap: 7px; }
  .header-actions .button { width: 36px; min-height: 36px; padding: 0; }
  .header-actions .print-button { display: none; }
  h1 { font-size: 30px; }
  .hero { margin: 0 18px; }
  .article { padding-right: 18px; padding-left: 18px; }
  .dialog-header { padding: 18px; }
  .dialog-body { padding: 0 18px 22px; }
  .tabs { gap: 2px; }
  .tab { padding: 6px 9px; }
  .meta-row { display: block; }
  .meta-row dd { margin-top: 3px; }
  th, td { min-width: 110px; padding: 11px 13px; }
}
@media print {
  @page { size: A4; margin: 20mm 18mm; }
  :root { --ink: #000; --muted: #444; --line: #bbb; }
  body { background: white; font-size: 11pt; }
  .site-header, .sidebar, .right-rail, .mobile-tools, .review-callout, .article-end, .citation { display: none !important; }
  .layout { display: block; max-width: none; padding: 0; }
  .hero { padding-top: 0; }
  h1 { font-size: 25pt; }
  .lead { font-size: 11pt; }
  .article { padding: 0; font-size: 10.5pt; }
  .article > h2 { margin-top: 24px; font-size: 17pt; break-after: avoid; }
  .article h3 { break-after: avoid; }
  p, li { orphans: 3; widows: 3; }
  .table-scroll { overflow: visible; break-inside: avoid; }
  table { font-size: 9pt; }
  .source-list > li { break-inside: avoid; background: white; }
  .source-url::after { content: " (" attr(href) ")"; font-size: 8pt; }
  dialog { display: none !important; }
}
"""

JS = r"""
const tocDialog = document.querySelector('#toc-dialog');
document.querySelector('#open-toc').addEventListener('click', () => tocDialog.showModal());
document.querySelectorAll('dialog').forEach(dialog => {
  dialog.addEventListener('click', event => {
    if (event.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    }
  });
});
const tocLinks = [...document.querySelectorAll('.toc a[href^="#section-"]')];
const headings = tocLinks.map(link => document.querySelector(link.getAttribute('href'))).filter(Boolean);
const observer = new IntersectionObserver(entries => {
  const visible = entries.filter(entry => entry.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
  if (!visible.length) return;
  tocLinks.forEach(link => link.classList.toggle('active', link.getAttribute('href') === '#' + visible[0].target.id));
}, { rootMargin: '-90px 0px -68% 0px', threshold: 0 });
headings.forEach(heading => observer.observe(heading));
"""


def write_html(path, document):
    """显式写 LF，避免 Windows 文本模式把换行改成 CRLF 造成整文件 diff。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(document)


def build(slug):
    candidates = list((ROOT / "content" / "guides").rglob(f"{slug}.md"))
    if len(candidates) != 1:
        raise SystemExit(f"Expected one guide named {slug}.md, found {len(candidates)}")
    guide_path = candidates[0]
    text = guide_path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        raise SystemExit("Guide is missing YAML frontmatter")
    data = normalize_dates(yaml.safe_load(match.group(1)))
    body = match.group(2)
    source_items = yaml.safe_load((ROOT / "content" / "sources.yaml").read_text(encoding="utf-8"))
    source_by_id = {item["id"]: item for item in source_items}
    claims_data = yaml.safe_load(
        (ROOT / "content" / "review" / "claims" / f"{slug}.yaml").read_text(encoding="utf-8")
    )
    claims = claims_data["claims"]
    source_numbers = {source_id: index for index, source_id in enumerate(data["sources"], 1)}
    body_before_sources, _, sources_body = body.partition("## 来源与核验\n")
    verification = re.search(r"\n核验日期：[0-9-]+。(.*)", sources_body, re.S)
    article, headings = render_markdown(body_before_sources, source_numbers)
    sources_markup = "\n".join(
        f'<li id="source-{source_numbers[source_id]}">'
        f'<span class="source-number">{source_numbers[source_id]}</span>'
        f'<span class="source-title">{escape(source_by_id[source_id]["title"])}</span>'
        f'<span class="source-meta">{escape(source_by_id[source_id]["issuer"])} · '
        f'{escape(str(source_by_id[source_id].get("published_at", "现行官方文本")))}</span>'
        f'<span class="source-meta">{escape(source_by_id[source_id]["notes"])}</span>'
        f'<a class="source-url" href="{escape(source_by_id[source_id]["url"], quote=True)}" '
        f'rel="noopener noreferrer">官方原文</a></li>'
        for source_id in data["sources"]
    )
    toc = "\n".join(f'<a href="#{anchor}">{escape(title)}</a>' for anchor, title in headings)
    headings.append(("section-sources", "来源与核验"))
    toc += '\n<a href="#section-sources">来源与核验</a>'
    article += '<h2 id="section-sources">来源与核验</h2>'
    article += f'<ol class="source-list">{sources_markup}</ol>'
    if verification:
        article += f'<p class="verification-note">{inline(verification.group(1), source_numbers)}</p>'
    regions = "、".join(data["jurisdiction"].get("regions", []))
    region_note = f"<span>{escape(regions)}示例</span>" if regions else ""
    depth_label = "核心指南" if data["depth"] == "core" else "简短指南"
    stage_chip = STAGE_NAMES.get(data["stages"][0], data["stages"][0]) if data["stages"] else ""
    domain_chip = DOMAIN_NAMES.get(data["domains"][0], data["domains"][0]) if data["domains"] else ""
    chips = "".join(
        f'<span class="chip">{escape(label)}</span>' for label in (stage_chip, domain_chip, depth_label) if label
    )
    pending_count = sum(claim["status"] == "pending-professional-review" for claim in claims)
    hanzi_count = len(re.findall(r"[\u4e00-\u9fff]", body_before_sources))
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="description" content="{escape(data['summary'], quote=True)}">
<title>{escape(data['title'])} · 没人教的东西</title>
<style>{CSS}</style>
</head>
<body>
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="#article-title" aria-label="没人教的东西，返回正文开头"><span class="brand-mark">没</span>没人教的东西</a>
    <nav class="breadcrumb" aria-label="当前位置"><span>日常生活</span><span aria-hidden="true">/</span><span>{escape(data['title'])}</span></nav>
    <div class="header-actions">
      <button class="button print-button" type="button" onclick="window.print()" aria-label="打印或另存为PDF">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 8V3h10v5M7 17H4V9h16v8h-3M7 14h10v7H7z"/><path d="M17 11h.01"/></svg><span class="optional-label">打印 / PDF</span>
      </button>
    </div>
  </div>
</header>
<div class="layout">
  <aside class="sidebar" aria-label="文章目录">
    <p class="sidebar-label">本文目录</p>
    <nav class="toc">{toc}</nav>
  </aside>
  <main>
    <section class="hero" aria-labelledby="article-title">
      <div class="eyebrow">{chips}</div>
      <h1 id="article-title">{escape(data['title'])}</h1>
      <p class="lead">{escape(data['summary'])}</p>
      <div class="byline"><span>编辑组</span><span>约{data['reading_time']}分钟</span>{region_note}</div>
    </section>
    <nav class="mobile-tools" aria-label="阅读工具"><button class="button" id="open-toc" type="button">目录</button><span class="reading-label">正文阅读模式</span></nav>
    <article class="article">{article}</article>
    <footer class="article-end">没人教的东西 · 生活常识手册 · 内容原创转述</footer>
  </main>
  <aside class="right-rail" aria-label="稿件概况">
    <dl><div><dt>内容深度</dt><dd>{depth_label}<br>约{hanzi_count:,}个汉字</dd></div></dl>
  </aside>
</div>
<dialog id="toc-dialog" class="toc-dialog" aria-labelledby="toc-title">
  <div class="dialog-header"><h2 id="toc-title">本文目录</h2><button class="close-button" type="button" data-close-dialog aria-label="关闭目录">×</button></div>
  <div class="dialog-body"><nav class="toc">{toc}</nav></div>
</dialog>
<script>{JS}
document.querySelectorAll('[data-close-dialog]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
document.querySelectorAll('.toc a').forEach(link => link.addEventListener('click', () => {{ if (link.closest('dialog')) link.closest('dialog').close(); }}));
</script>
</body>
</html>
"""
    output = ROOT / "preview" / f"{slug}.html"
    write_html(output, document)
    print(f"Wrote {output.relative_to(ROOT)} ({output.stat().st_size:,} bytes)")


INDEX_CSS = r"""
:root {
  color-scheme: light;
  --paper: #fffefb;
  --canvas: #f4f5f2;
  --ink: #172b3a;
  --muted: #64737d;
  --line: #dfe4e3;
  --accent: #166b74;
  --accent-soft: #e7f2f1;
  --warm: #9a5b20;
  --warm-soft: #fbf1e4;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--canvas); color: var(--ink); line-height: 1.8; }
a { color: var(--accent); }
.wrap { max-width: 1180px; margin: auto; padding: 0 32px 72px; }
.site-header { border-bottom: 1px solid var(--line); background: var(--paper); }
.header-inner { max-width: 1180px; margin: auto; padding: 16px 32px; display: flex; align-items: center; gap: 12px; }
.brand { display: flex; align-items: center; gap: 11px; color: var(--ink); text-decoration: none; font-weight: 750; letter-spacing: .04em; }
.brand-mark { display: grid; place-items: center; width: 31px; height: 31px; border-radius: 9px; background: var(--ink); color: #fff; font-family: Georgia, serif; font-size: 19px; }
.header-note { margin-left: auto; color: var(--muted); font-size: 12px; }
.hero { padding: 46px 0 26px; border-bottom: 1px solid var(--line); }
h1 { margin: 0 0 14px; font-family: Georgia, "Noto Serif SC", "Songti SC", SimSun, serif; font-size: clamp(30px, 4vw, 44px); line-height: 1.3; letter-spacing: -.03em; }
.lead { margin: 0; max-width: 760px; color: #53636d; font-size: 16px; }
.stats { display: flex; flex-wrap: wrap; gap: 10px 26px; margin-top: 24px; }
.stat { display: flex; align-items: baseline; gap: 7px; color: var(--muted); font-size: 12px; }
.stat b { color: var(--ink); font-family: Georgia, serif; font-size: 24px; }
.notice { margin: 26px 0 0; padding: 15px 18px; border: 1px solid #eadac4; border-radius: 12px; background: var(--warm-soft); color: #73502f; font-size: 13px; }
.filters { display: grid; gap: 10px; margin: 28px 0 6px; }
.filter-row { display: flex; align-items: flex-start; gap: 7px; }
.filter-set { display: flex; flex-wrap: wrap; gap: 7px; flex: 1; }
.filter-label { width: 68px; flex: none; padding-top: 4px; color: var(--muted); font-size: 11px; font-weight: 750; letter-spacing: .12em; }
.filter { min-height: 30px; padding: 3px 11px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); color: #4c5d64; cursor: pointer; font: inherit; font-size: 12px; }
.filter:hover { border-color: #aebfbe; }
.filter[aria-pressed="true"] { border-color: var(--accent); background: var(--accent); color: #fff; }
.result-line { margin: 12px 0 18px; color: var(--muted); font-size: 12px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
.card { display: flex; flex-direction: column; padding: 20px 22px; border: 1px solid var(--line); border-radius: 14px; background: var(--paper); }
.card[hidden] { display: none; }
.card-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.chip { display: inline-flex; align-items: center; min-height: 24px; padding: 2px 8px; border-radius: 6px; background: #e9eeec; color: #4c5d64; font-size: 11px; font-weight: 650; }
.chip.status { background: var(--warm-soft); color: var(--warm); }
.card h2 { margin: 0 0 8px; font-size: 18px; line-height: 1.55; }
.card h2 a { text-decoration: none; }
.card h2 a:hover { text-decoration: underline; }
.card p { flex: 1; margin: 0 0 12px; color: #53636d; font-size: 13px; line-height: 1.8; }
.card-meta { padding-top: 11px; border-top: 1px solid #edf0ed; color: var(--muted); font-size: 11px; }
footer { margin-top: 44px; padding-top: 20px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; text-align: center; }
@media (max-width: 720px) { .wrap, .header-inner { padding-left: 18px; padding-right: 18px; } .grid { grid-template-columns: 1fr; } }
@media print { .filters, .header-note, .result-line { display: none !important; } body { background: #fff; } .card { break-inside: avoid; } }
"""

INDEX_JS = r"""
const state = { stage: 'all', domain: 'all' };
const cards = [...document.querySelectorAll('.card')];
const counter = document.querySelector('#result-count');
function apply() {
  let shown = 0;
  cards.forEach(card => {
    const stages = card.dataset.stages.split(' ').filter(Boolean);
    const domains = card.dataset.domains.split(' ').filter(Boolean);
    const ok = (state.stage === 'all' || stages.includes(state.stage)) &&
               (state.domain === 'all' || domains.includes(state.domain));
    card.hidden = !ok;
    if (ok) shown += 1;
  });
  counter.textContent = `显示 ${shown} 篇`;
}
document.querySelectorAll('[data-filter]').forEach(button => {
  button.addEventListener('click', () => {
    const group = button.dataset.group;
    state[group] = button.dataset.value;
    document.querySelectorAll(`[data-group="${group}"]`).forEach(item => {
      item.setAttribute('aria-pressed', String(item === button));
    });
    apply();
  });
});
apply();
"""


def load_guide_meta(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        raise SystemExit(f"{path} 缺少 YAML frontmatter")
    data = normalize_dates(yaml.safe_load(match.group(1)))
    claims_file = ROOT / "content" / "review" / "claims" / f"{data['slug']}.yaml"
    claims = []
    if claims_file.exists():
        claims = yaml.safe_load(claims_file.read_text(encoding="utf-8")).get("claims", [])
    body = match.group(2)
    article_body = body.partition("## 来源与核验\n")[0]
    data["_hanzi"] = len(re.findall(r"[\u4e00-\u9fff]", article_body))
    data["_claims"] = len(claims)
    data["_pending"] = sum(
        1 for claim in claims if claim.get("status") == "pending-professional-review"
    )
    data["_path"] = path
    return data


def build_index():
    stage_order = {
        item["id"]: item["order"]
        for item in yaml.safe_load((ROOT / "content" / "stages.yaml").read_text(encoding="utf-8"))
    }
    guides = [load_guide_meta(path) for path in (ROOT / "content" / "guides").rglob("*.md")]
    guides.sort(key=lambda item: (min(stage_order.get(stage, 99) for stage in item["stages"] or ["x"]), item["title"]))
    total_hanzi = sum(item["_hanzi"] for item in guides)
    total_claims = sum(item["_claims"] for item in guides)
    total_pending = sum(item["_pending"] for item in guides)
    source_count = len(yaml.safe_load((ROOT / "content" / "sources.yaml").read_text(encoding="utf-8")))

    used_stages = [
        stage for stage in sorted(stage_order, key=stage_order.get)
        if any(stage in item["stages"] for item in guides)
    ]
    used_domains = []
    for item in guides:
        for domain in item["domains"]:
            if domain not in used_domains:
                used_domains.append(domain)
    domain_order = {
        item["id"]: item["order"]
        for item in yaml.safe_load((ROOT / "content" / "domains.yaml").read_text(encoding="utf-8"))
    }
    used_domains.sort(key=lambda domain: domain_order.get(domain, 99))

    def buttons(group, values, names):
        markup = [
            f'<div class="filter-set">',
            f'<button class="filter" type="button" data-group="{group}" data-value="all" aria-pressed="true">全部</button>',
        ]
        for value in values:
            markup.append(
                f'<button class="filter" type="button" data-group="{group}" data-value="{escape(value, quote=True)}" '
                f'aria-pressed="false">{escape(names.get(value, value))}</button>'
            )
        markup.append("</div>")
        return "\n".join(markup)

    cards = []
    for item in guides:
        depth = "核心指南" if item["depth"] == "core" else "简短指南"
        stage_titles = list_text(item["stages"], STAGE_NAMES)
        domain_titles = list_text(item["domains"], DOMAIN_NAMES)
        cards.append(
            '<article class="card" '
            f'data-stages="{escape(" ".join(item["stages"]), quote=True)}" '
            f'data-domains="{escape(" ".join(item["domains"]), quote=True)}">'
            '<div class="card-chips">'
            f'<span class="chip">{escape(depth)}</span></div>'
            f'<h2><a href="{escape(item["slug"], quote=True)}.html">{escape(item["title"])}</a></h2>'
            f'<p>{escape(item["summary"])}</p>'
            '<div class="card-meta">'
            f'{escape(stage_titles)} · {escape(domain_titles)}<br>'
            f'约{item["reading_time"]}分钟 · {item["_hanzi"]:,} 个汉字'
            '</div></article>'
        )

    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="description" content="没人教的东西 {len(guides)} 篇生活常识指南索引。">
<title>全部指南 · 没人教的东西</title>
<style>{INDEX_CSS}</style>
</head>
<body>
<header class="site-header"><div class="header-inner">
  <a class="brand" href="index.html"><span class="brand-mark">没</span>没人教的东西</a>
  <span class="header-note">生活常识手册</span>
</div></header>
<div class="wrap">
  <section class="hero">
    <h1>{len(guides)} 篇生活常识指南</h1>
    <p class="lead">从第一次租房、第一份劳动合同，到生育待遇、长护险申请和身后安排。每篇都按同一套结构写成：全国通用规则在前，属地差异只在文末作为示例。</p>
    <div class="stats">
      <span class="stat"><b>{len(guides)}</b>篇指南</span>
      <span class="stat"><b>{total_hanzi:,}</b>个汉字</span>
    </div>
  </section>
  <section class="filters" aria-label="筛选">
    <div class="filter-row"><span class="filter-label">人生阶段</span>{buttons("stage", used_stages, STAGE_NAMES)}</div>
    <div class="filter-row"><span class="filter-label">知识领域</span>{buttons("domain", used_domains, DOMAIN_NAMES)}</div>
  </section>
  <p class="result-line" id="result-count">显示 {len(guides)} 篇</p>
  <main class="grid">
{"".join(cards)}
  </main>
  <footer>没人教的东西 · 内容原创转述 · 正文 CC BY-NC-SA 4.0 · 构建脚本 MIT</footer>
</div>
<script>{INDEX_JS}</script>
</body>
</html>
"""
    output = ROOT / "preview" / "index.html"
    write_html(output, document)
    print(f"Wrote {output.relative_to(ROOT)} ({output.stat().st_size:,} bytes)")


def build_all():
    slugs = sorted(path.stem for path in (ROOT / "content" / "guides").rglob("*.md"))
    for slug in slugs:
        build(slug)
    build_index()
    print(f"{len(slugs)} guides + index")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if not arguments or arguments[0] == "--all":
        build_all()
    elif arguments[0] == "--index":
        build_index()
    else:
        build(arguments[0])
