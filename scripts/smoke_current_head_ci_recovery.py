"""通过真实会议入口回放验证当前 HEAD 的 CI 修复。"""

from __future__ import annotations

from smoke_meeting_agenda import main as run_meeting_agenda_smoke


def main() -> int:
    return run_meeting_agenda_smoke()


if __name__ == "__main__":
    raise SystemExit(main())
