"""工作台里的 BidWare 门。只负责启动、停止和抄模型，不写标书业务。"""

from fastapi import APIRouter

from app.bidware.launcher import copy_model, start_runtime, status_runtime, stop_runtime
from app.core.response import fail, ok

router = APIRouter()

# 与 modules/bidware/manifest.yaml 的 id 一致
_MODULE_ID = "bidware"


@router.get("/bidware/status")
def bidware_status():
    data, error = status_runtime(_MODULE_ID)
    if error:
        return fail(error)
    return ok(data)


@router.post("/bidware/start")
def bidware_start():
    """打开页面时启动。工作台本身启动时不会调用这里。"""

    data, error = start_runtime(_MODULE_ID)
    if error:
        return fail(error)
    return ok(data)


@router.post("/bidware/stop")
def bidware_stop():
    error = stop_runtime(_MODULE_ID)
    if error:
        return fail(error)
    data, status_error = status_runtime(_MODULE_ID)
    if status_error:
        return fail(status_error)
    return ok(data)


@router.post("/bidware/copy-model")
def bidware_copy_model():
    data, error = copy_model(_MODULE_ID)
    if error:
        return fail(error)
    return ok(data)
