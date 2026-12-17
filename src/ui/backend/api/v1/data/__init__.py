"""数据管理 API 聚合路由。

REFACTOR_REPORT P2-4 把原 ``data.py`` 拆成 documents / ops / storage 三个
子模块后，app.py 仍通过 ``data.router`` 统一挂载 ``/api/v1/data``。这里
把三个子路由按原顺序组合起来，保持拆分前后的 URL 不变。
"""

from fastapi import APIRouter

from . import documents, ops, storage

router = APIRouter()
router.include_router(documents.router)
router.include_router(ops.router)
router.include_router(storage.router)

__all__ = ["router"]
