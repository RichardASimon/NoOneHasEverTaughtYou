"""检查正文是否“像人写的”：句子长度、分号堆叠、公文腔密度、数字堆砌。

写作铁律第 2.10 条：以人的阅读习惯为准，禁止机器语言，
术语首次出现必须解释。本脚本只做机械可测的那部分，语义判断仍靠人工复核。

用法：
  python scripts/check_readability.py            # 全部指南与词条
  python scripts/check_readability.py --top 10   # 只看最差 10 篇
  python scripts/check_readability.py --guide graduate-file-transfer
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"

# 单句超过这个汉字数就提示：人一口气读不完
MAX_SENTENCE_CN = 75
# 平均句长上限
MAX_AVG_SENTENCE_CN = 38
# 一句里出现这么多分号，说明是把条款直接搬过来了
MAX_SEMICOLONS_PER_SENTENCE = 3
# 公文腔/书面缀词，每百字命中次数上限
MAX_FORMAL_PER_100 = 6.0
# 一句里阿拉伯数字 token 上限（超过就是数据罗列）
MAX_NUMBERS_PER_SENTENCE = 3

FORMAL_WORDS = [
    "予以", "据此", "亦", "其", "该", "并", "且", "之", "须", "不得",
    "严禁", "应当", "根据", "规定", "按照", "予以处理", "另行",
]

SENTENCE_END = re.compile(r"[。！？\n]")
CN_CHAR = re.compile(r"[\u4e00-\u9fff]")
# 带单位的数字（年龄、期限、日期、文号）是内容本身，不算“数字堆砌”
UNIT_NUMBER = re.compile(
    r"\d+(?:\.\d+)?\s*(?:周岁|岁|个月|月|日|年|时|点|分钟|天|周|个工作日|个|号|次)"
)
NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)?%?")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENTENCE_END.split(text)]
    return [p for p in parts if p]


def cn_len(text: str) -> int:
    return len(CN_CHAR.findall(text))


def analyze(name: str, blocks: list[tuple[str, str]]) -> dict:
    """blocks: [(字段名, 文本)]"""
    findings: list[str] = []
    total_cn = 0
    sentence_lengths: list[int] = []

    for field, text in blocks:
        if not text:
            continue
        sentences = split_sentences(text)
        for sentence in sentences:
            length = cn_len(sentence)
            if length == 0:
                continue
            sentence_lengths.append(length)
            total_cn += length
            if length > MAX_SENTENCE_CN:
                head = sentence[:24]
                findings.append(
                    f"长句 {length} 字（{field}）：{head}……"
                )
            semicolons = sentence.count("；")
            if semicolons >= MAX_SEMICOLONS_PER_SENTENCE:
                findings.append(
                    f"一句 {semicolons + 1} 段用分号连缀（{field}）：{sentence[:24]}……"
                )
            numbers = NUMBER_TOKEN.findall(UNIT_NUMBER.sub("", sentence))
            # 文号（如 财教〔2024〕188号）是引用必需，不算数字堆砌
            if len(numbers) >= MAX_NUMBERS_PER_SENTENCE + 1 and "〔" not in sentence:
                findings.append(
                    f"一句塞了 {len(numbers)} 个数字（{field}）：{sentence[:24]}……"
                )

    joined = "".join(text for _, text in blocks if text)
    formal_hits = sum(joined.count(word) for word in FORMAL_WORDS)
    formal_per_100 = round(formal_hits * 100 / total_cn, 1) if total_cn else 0.0
    if formal_per_100 > MAX_FORMAL_PER_100:
        findings.append(f"公文腔词每百字 {formal_per_100} 次，超过 {MAX_FORMAL_PER_100}")

    avg = round(sum(sentence_lengths) / len(sentence_lengths), 1) if sentence_lengths else 0.0
    if avg > MAX_AVG_SENTENCE_CN:
        findings.append(f"平均句长 {avg} 字，超过 {MAX_AVG_SENTENCE_CN}")

    return {
        "name": name,
        "cn": total_cn,
        "sentences": len(sentence_lengths),
        "avg": avg,
        "max": max(sentence_lengths) if sentence_lengths else 0,
        "formal": formal_per_100,
        "findings": findings,
    }


def load_frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not match:
        raise ValueError(f"{path.name}: 缺少 Frontmatter")
    return yaml.safe_load(match.group(1)), match.group(2)


def guide_blocks(path: Path) -> tuple[str, list[tuple[str, str]]]:
    data, body = load_frontmatter(path)
    # 出处清单是书目信息，不是给读者读的散文，整节排除
    body = body.split("## 来源与核验")[0]
    # 去掉引用标记、词条标记与链接网址，只留读者实际看到的文字
    clean = re.sub(r"\[\[(?:src|term):[^\]]*\]\]", "", body)
    clean = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", clean)
    clean = re.sub(r"https?://\S+", "", clean)
    clean = re.sub(r"[#>*|`\-]", "", clean)
    return data["id"], [
        ("summary", data.get("summary", "")),
        ("正文", clean),
    ]


def term_blocks(term: dict) -> tuple[str, list[tuple[str, str]]]:
    return term["id"], [
        ("summary", term.get("summary", "")),
        ("definition", term.get("definition", "")),
        ("not_what", term.get("not_what", "")),
        ("why_it_matters", term.get("why_it_matters", "")),
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=0, help="只显示最差的 N 项")
    parser.add_argument("--guide", help="只看某篇指南")
    parser.add_argument("--kind", choices=["guide", "term"], help="只看指南或只看词条")
    args = parser.parse_args()

    rows = []
    for path in sorted((CONTENT / "guides").rglob("*.md")):
        name, blocks = guide_blocks(path)
        if args.guide and name != args.guide:
            continue
        if args.kind == "term":
            continue
        rows.append(analyze(f"guide:{name}", blocks))

    terms = yaml.safe_load((CONTENT / "glossary.yaml").read_text(encoding="utf-8")) or []
    for term in terms:
        name, blocks = term_blocks(term)
        if args.guide or args.kind == "guide":
            continue
        rows.append(analyze(f"term:{name}", blocks))

    rows.sort(key=lambda r: (-len(r["findings"]), -r["formal"]))

    shown = rows[: args.top] if args.top else rows
    clean_count = 0
    for row in shown:
        if not row["findings"]:
            clean_count += 1
            continue
        print(f"\n{row['name']}  （{row['cn']} 字，{row['sentences']} 句，均长 {row['avg']}，最长 {row['max']}，公文腔 {row['formal']}/百字）")
        for finding in row["findings"]:
            print(f"  - {finding}")

    noisy = [r for r in rows if r["findings"]]
    print(
        f"\n合计 {len(rows)} 项：{len(noisy)} 项有提示，{len(rows) - len(noisy)} 项通顺。"
    )
    if noisy:
        worst = noisy[0]
        print(f"最需要改：{worst['name']}（{len(worst['findings'])} 条提示）")
    return 0 if not noisy else 1


if __name__ == "__main__":
    sys.exit(main())
