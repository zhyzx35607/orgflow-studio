"""只读核对基线文件、原冒烟断言与错误守卫，并导出完整差异。"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import stat
import subprocess
from collections import Counter
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="3fe8280fffb4b408d396261c29700de985309683")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("输出目录必须为空。")

    def git(*arguments: str) -> str:
        return subprocess.check_output(["git", *arguments], text=True)

    entries = git("ls-tree", "-r", args.baseline).splitlines()
    files = []
    for entry in entries:
        metadata, filename = entry.split("\t", 1)
        baseline_mode, _, baseline_blob = metadata.split()
        current_path = Path(filename)
        if baseline_mode == "160000":
            current_blob = git("rev-parse", f":{filename}").strip()
            current_mode = "160000" if current_path.is_dir() else "MISSING"
        elif current_path.is_symlink():
            current_blob = subprocess.check_output(
                ["git", "hash-object", "--stdin"], input=os.fsencode(os.readlink(current_path)),
            ).decode().strip()
            current_mode = "120000"
        elif current_path.is_file():
            current_blob = git("hash-object", filename).strip()
            current_mode = "100755" if current_path.stat().st_mode & stat.S_IXUSR else "100644"
        else:
            current_blob = current_mode = "MISSING"
        category = "other"
        if filename.startswith(".github/workflows/"):
            category = "workflow"
        elif re.search(r"(^|/)(tests|__tests__)/|\.(test|spec)\.[^/]+$", filename):
            category = "test"
        elif filename.startswith(("src/", "backend/", "orgflow_studio/", "examples/")):
            category = "product-or-example"
        files.append({"path": filename, "category": category, "baselineBlob": baseline_blob,
                      "deliveryBlob": current_blob, "baselineMode": baseline_mode,
                      "deliveryMode": current_mode,
                      "unchanged": baseline_blob == current_blob and baseline_mode == current_mode})
    (output / "tracked-files.tsv").write_text(
        "category\tpath\tbaseline_blob\tdelivery_blob\tbaseline_mode\tdelivery_mode\tunchanged\n" + "".join(
            f"{item['category']}\t{item['path']}\t{item['baselineBlob']}\t{item['deliveryBlob']}\t"
            f"{item['baselineMode']}\t{item['deliveryMode']}\t{item['unchanged']}\n"
            for item in files
        ), encoding="utf-8",
    )
    path = "scripts/smoke_task_calendar.py"
    old_source = git("show", f"{args.baseline}:{path}")
    new_source = Path(path).read_text()
    old_tree, new_tree = ast.parse(old_source), ast.parse(new_source)

    def expressions(tree: ast.Module, category: str) -> list[ast.AST]:
        found = []
        for node in ast.walk(tree):
            if category == "expect" and isinstance(node, ast.Await):
                call = node.value
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr.startswith("to_"):
                    found.append(node)
            if category == "raise" and isinstance(node, ast.Raise):
                found.append(node)
            if category == "guard" and isinstance(node, ast.If) and any(isinstance(child, ast.Raise) for child in node.body):
                found.append(node.test)
            if (category == "timeout" and isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"set_default_timeout", "set_options"}):
                found.append(node)
        return sorted(found, key=lambda node: node.lineno)

    checks = {}
    for category in ("expect", "raise", "guard", "timeout"):
        old_nodes, new_nodes = expressions(old_tree, category), expressions(new_tree, category)
        available = Counter(ast.dump(node) for node in new_nodes)
        records = []
        for node in old_nodes:
            key = ast.dump(node)
            retained = available[key] > 0
            available[key] -= 1
            delivery_line = next((candidate.lineno for candidate in new_nodes if ast.dump(candidate) == key), None)
            records.append({"baselineLine": node.lineno, "deliveryLine": delivery_line,
                            "expression": ast.unparse(node), "retainedExactly": retained})
        checks[category] = records
    unchanged_helpers = {}
    for name in ("free_port", "wait_for_server", "stop", "request_json", "format_date"):
        old_function = next(node for node in old_tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
        new_function = next(node for node in new_tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
        unchanged_helpers[name] = ast.dump(old_function) == ast.dump(new_function)
    old_seed = next(node for node in old_tree.body if isinstance(node, ast.FunctionDef) and node.name == "seed_tasks")
    new_seed = next(node for node in new_tree.body if isinstance(node, ast.FunctionDef) and node.name == "seed_tasks")
    seed_body_unchanged = [ast.dump(node) for node in old_seed.body[1:]] == [
        ast.dump(node) for node in new_seed.body[1:]
    ]
    unexpected_changes = [item["path"] for item in files if not item["unchanged"] and item["path"] not in {"README.md", path}]
    protected = [item for item in files if item["category"] in {"test", "workflow", "product-or-example"}]
    report = {
        "baseline": args.baseline,
        "inputHead": git("rev-parse", "HEAD").strip(),
        "smokeBaselineBlob": git("rev-parse", f"{args.baseline}:{path}").strip(),
        "smokeDeliveryBlob": git("hash-object", path).strip(),
        "trackedFileCount": len(files),
        "gitlinkAuditScope": "仅比较三个未初始化子模块的 gitlink 索引与目录存在性，不声称审计其内部文件",
        "protectedCounts": dict(Counter(item["category"] for item in protected)),
        "protectedFilesUnchanged": all(item["unchanged"] for item in protected),
        "unexpectedExistingChanges": unexpected_changes,
        "originalExpressions": checks,
        "unchangedHelpers": unchanged_helpers,
        "seedBodyAfterReferenceDateUnchanged": seed_body_unchanged,
    }
    report["passed"] = (
        report["protectedFilesUnchanged"] and not unexpected_changes
        and all(unchanged_helpers.values()) and seed_body_unchanged
        and all(record["retainedExactly"] for records in checks.values() for record in records)
    )
    (output / "preservation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "original-smoke-full.diff").write_text(git("diff", args.baseline, "--", path), encoding="utf-8")
    (output / "baseline-smoke.py.txt").write_text(old_source, encoding="utf-8")
    (output / "delivery-smoke.py.txt").write_text(new_source, encoding="utf-8")
    (output / "workflow-ci.yml.txt").write_text(Path(".github/workflows/ci.yml").read_text(), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "originalExpressions"}, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
