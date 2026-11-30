"""全站 UI 页面、静态资源缓存戳与核心只读 API 完整性回归守卫。"""

import re

from fastapi.testclient import TestClient

from src.ui.backend.app import app

_STATIC_REF_RE = re.compile(r'(?:href|src)="(/static/[^"]+)"')


def test_all_ui_pages_render_and_static_assets_exist():
    """验证全部 6 个正式页面正常渲染、静态资源存在且均带 ?v= 自动缓存戳，/memory 正常 302。"""
    with TestClient(app) as client:
        r_mem = client.get("/memory", follow_redirects=False)
        assert r_mem.status_code == 302
        assert r_mem.headers.get("location") == "/briefs"

        checked_assets = set()
        for route in ("/", "/chat", "/config", "/data", "/structure", "/briefs"):
            resp = client.get(route)
            assert resp.status_code == 200, f"页面 {route} 返回异常状态码: {resp.status_code}"
            html = resp.text
            refs = _STATIC_REF_RE.findall(html)
            assert refs, f"页面 {route} 未包含任何静态资源引用"
            for ref in refs:
                assert "?v=" in ref, f"页面 {route} 的静态资源漏掉自动缓存戳: {ref}"
                if ref not in checked_assets:
                    asset_resp = client.get(ref)
                    assert asset_resp.status_code == 200, f"静态资源 404: {ref} (来自 {route})"
                    assert len(asset_resp.content) > 0, f"静态资源为空: {ref}"
                    checked_assets.add(ref)


def test_core_ui_readonly_endpoints_healthy():
    """验证各 UI 页面依赖的核心只读接口路由完整、无重构断链。"""
    endpoints = (
        "/health",
        "/api/v1/documents/list",
        "/api/v1/documents/available-pdfs",
        "/api/v1/sessions/list",
        "/api/v1/config",
        "/api/v1/config/models",
        "/api/v1/data/overview",
        "/api/v1/data/documents",
        "/api/v1/data/documents/pending",
        "/api/v1/data/sessions/stats",
        "/api/v1/briefs/dates",
        "/api/v1/jobs",
    )
    with TestClient(app) as client:
        for ep in endpoints:
            resp = client.get(ep)
            assert resp.status_code == 200, f"接口 {ep} 异常 ({resp.status_code}): {resp.text[:200]}"
