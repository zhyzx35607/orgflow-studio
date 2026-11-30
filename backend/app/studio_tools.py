"""Schema comparison and self-contained audit snapshot formats."""

import csv
import io
import json


def schema_diff(before, after):
    def by_key(schema):
        return {field["key"]: field for field in schema["fields"]}

    old, new = by_key(before), by_key(after)
    return {
        "fields": [
            {"key": key, "before": old.get(key), "after": new.get(key)}
            for key in dict.fromkeys([*old, *new]) if old.get(key) != new.get(key)
        ],
        "rulesChanged": before.get("crossFieldRules") != after.get("crossFieldRules"),
        "metadata": {
            key: {"before": before.get(key), "after": after.get(key)}
            for key in ("title", "description", "code") if before.get(key) != after.get(key)
        },
    }


def audit_snapshot(ticket, fmt):
    if fmt == "json":
        return json.dumps(ticket, ensure_ascii=False, indent=2), "application/json"
    if fmt == "md":
        return "## Audit snapshot\n\n### Ticket payload\n\n" + "\n".join(
            "    " + line for line in json.dumps(ticket, ensure_ascii=False, indent=2).splitlines()
        ) + "\n", "text/markdown"
    if fmt == "csv":
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(["type", "snapshot"])
        writer.writerow(["ticket", json.dumps({k: v for k, v in ticket.items() if k != "auditLogs"}, ensure_ascii=False)])
        writer.writerows(("audit", json.dumps(entry, ensure_ascii=False)) for entry in ticket["auditLogs"])
        return stream.getvalue(), "text/csv"
    raise ValueError("Use json, md, or csv")
