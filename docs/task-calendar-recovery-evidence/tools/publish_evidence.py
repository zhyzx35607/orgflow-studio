"""按白名单发布完整文本和 PNG，脱敏机器路径、邮箱及非回环 IP，不发布数据库或缓存。"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import re
from collections import Counter
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", required=True, help="公开目录名=原始证据目录")
    parser.add_argument("--replace-path", action="append", default=[], help="机器绝对路径=公开占位符")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("输出目录必须为空。")
    replacements = sorted(
        (value.split("=", 1) for value in args.replace_path), key=lambda item: len(item[0]), reverse=True,
    )
    aliases: dict[str, dict[str, str]] = {"email": {}, "ip": {}}
    totals: Counter[str] = Counter()
    records = []
    excluded = []
    ansi = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
    email = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
    ipv4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
    secret = re.compile(
        r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
    )

    def alias(kind: str, value: str) -> str:
        if value not in aliases[kind]:
            aliases[kind][value] = f"<{'邮箱' if kind == 'email' else 'IP地址'}-{len(aliases[kind]) + 1}>"
        totals[kind] += 1
        return aliases[kind][value]

    def redact_ip(match: re.Match[str]) -> str:
        try:
            address = ipaddress.ip_address(match[0])
        except ValueError:
            return match[0]
        return match[0] if address.is_loopback else alias("ip", match[0])

    for specification in args.source:
        label, directory = specification.split("=", 1)
        if not re.fullmatch(r"[a-z][a-z0-9-]*", label):
            parser.error("公开目录名仅允许小写字母、数字和连字符。")
        source = Path(directory).resolve()
        if not source.is_dir():
            parser.error(f"证据目录不存在：{source}")
        candidates = sorted(source.iterdir())
        if (source / "runner-temp").is_dir():
            candidates += sorted((source / "runner-temp").iterdir())
        for path in candidates:
            relative = Path(label) / path.relative_to(source)
            if not path.is_file() or path.suffix not in {".txt", ".log", ".json", ".diff", ".tsv", ".png"}:
                excluded.append(str(relative))
                continue
            if path.suffix == ".log":
                relative = relative.with_suffix(".log.txt")
            data = path.read_bytes()
            original_hash = hashlib.sha256(data).hexdigest()
            original_lines = None
            if path.suffix != ".png":
                text = data.decode("utf-8")
                original_lines = len(text.splitlines())
                text, count = ansi.subn("", text)
                totals["ansi"] += count
                for absolute, placeholder in replacements:
                    totals["machinePath"] += text.count(absolute)
                    text = text.replace(absolute, placeholder)
                text = email.sub(lambda match: alias("email", match[0]), text)
                text = ipv4.sub(redact_ip, text)
                text, count = secret.subn("<秘密已脱敏>", text)
                totals["secretPattern"] += count
                trimmed = "\n".join(line.rstrip(" \t\r") for line in text.split("\n"))
                totals["trailingWhitespaceLines"] += sum(
                    before != after for before, after in zip(text.split("\n"), trimmed.split("\n"), strict=True)
                )
                if len(trimmed.splitlines()) != original_lines:
                    raise ValueError(f"脱敏不允许删除或增加日志行：{relative}")
                data = trimmed.encode("utf-8")
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
            records.append({
                "path": str(relative), "sourceSha256": original_hash,
                "publishedSha256": hashlib.sha256(data).hexdigest(), "publishedBytes": len(data),
                "sourceLines": original_lines, "publishedLines": original_lines,
            })
    report = {
        "policy": "仅发布顶层及 runner-temp 白名单文件；.log 更名为 .log.txt；保留所有文本行、异常和请求状态；PNG 原样复制；不发布 SQLite、ZIP 或缓存",
        "loopbackPolicy": "保留功能性 127.0.0.1；邮箱和其他有效 IPv4 使用跨文件一致的占位符",
        "replacements": dict(totals), "excluded": excluded, "files": records,
    }
    (output / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"publishedFiles": len(records), "replacements": dict(totals), "excluded": excluded}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
