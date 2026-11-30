"""页面路由与统一模板环境（含静态资源自动缓存戳 asset_url）"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from ..config import APP_VERSION, STATIC_DIR, TEMPLATES_DIR

router = APIRouter()
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def asset_url(rel_path: str) -> str:
    """生成带文件 mtime 指纹的 `/static/...` URL，文件变更后自动失效旧缓存。"""
    clean = str(rel_path or "").lstrip("/")
    target = STATIC_DIR / clean
    try:
        stamp = int(target.stat().st_mtime)
    except OSError:
        stamp = APP_VERSION
    return f"/static/{clean}?v={stamp}"


templates.env.globals["asset_url"] = asset_url


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """主页（Dashboard）"""
    return templates.TemplateResponse(request, "dashboard.html")


@router.get("/chat", response_class=HTMLResponse)
async def chat(request: Request):
    """聊天页面"""
    return templates.TemplateResponse(request, "chat.html")


@router.get("/config", response_class=HTMLResponse)
async def config(request: Request):
    """配置管理页面"""
    return templates.TemplateResponse(request, "config.html")


@router.get("/data", response_class=HTMLResponse)
async def data_management(request: Request):
    """数据管理页面"""
    return templates.TemplateResponse(request, "manage.html")


@router.get("/structure", response_class=HTMLResponse)
async def structure_editor(request: Request):
    """文档结构编辑器页面"""
    return templates.TemplateResponse(request, "structure_editor.html")


@router.get("/briefs", response_class=HTMLResponse)
async def briefs_page(request: Request):
    """每日简报加载页面"""
    return templates.TemplateResponse(request, "briefs.html")


@router.get("/memory", response_class=RedirectResponse)
async def memory_page():
    """/memory 简报记忆页已并入 /briefs（老书签 302 重定向）。"""
    return RedirectResponse(url="/briefs", status_code=302)
