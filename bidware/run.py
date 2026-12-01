"""BidWare 启动入口。

单独运行：在本目录执行 python run.py
"""

from __future__ import annotations

import uvicorn

from app.config import app_config


def main() -> None:
    cfg = app_config()
    uvicorn.run(
        "app.main:app",
        host=str(cfg.get("bind_host") or "127.0.0.1"),
        port=int(cfg["port"]),
        reload=False,
    )


if __name__ == "__main__":
    main()
