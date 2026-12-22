"""运行项目时间线 CSV 导出的真实浏览器冒烟流程。"""

import sys


def main() -> int:
    from scripts.smoke_orgflow_project_timeline_export import main as export_smoke_main

    arguments = sys.argv
    if len(arguments) == 1:
        sys.argv = [arguments[0], "--launch"]
    try:
        return export_smoke_main()
    finally:
        sys.argv = arguments


if __name__ == "__main__":
    raise SystemExit(main())
