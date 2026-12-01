"""BidWare 网站入口。单独运行时页面和接口都由这里提供。"""

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import ROOT, public_base
from app.duplicate import mark_interrupted as mark_duplicate_interrupted
from app.reject import mark_interrupted as mark_reject_interrupted
from app.routes import router
from app import store

app = FastAPI(title="BidWare", docs_url="/docs")
app.include_router(router, prefix="/api")


@app.on_event("startup")
def on_startup():
    """上次没解析完的项目，标成已中断。"""

    store.mark_interrupted()
    mark_duplicate_interrupted()
    mark_reject_interrupted()


@app.get("/health")
def health():
    """供工作台判断程序是否已经起来。"""

    return {"ok": True, "data": {"name": "BidWare", "url": public_base()}, "message": ""}


@app.exception_handler(Exception)
async def unhandled_error(_, exc: Exception):
    return JSONResponse(status_code=500, content={"ok": False, "data": None, "message": str(exc)})


web_dir = ROOT / "web"
if web_dir.is_dir():
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
