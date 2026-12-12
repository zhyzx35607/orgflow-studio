"""兼容入口，转发到项目日历浏览器冒烟流程。"""

from orgflow_studio.project_calendar.smoke import main

if __name__ == "__main__":
    raise SystemExit(main())
