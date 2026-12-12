"""兼容入口，转发到项目日历浏览器冒烟流程。"""

from orgflow_studio.project_calendar.smoke import (
    ROOT,
    api_request,
    free_port,
    main,
    stop,
    wait_for_server,
)

__all__ = ["ROOT", "api_request", "free_port", "main", "stop", "wait_for_server"]

if __name__ == "__main__":
    raise SystemExit(main())
