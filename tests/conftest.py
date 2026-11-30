"""
pytest 全局配置：测试分层隔离与外部依赖保护。

测试目录分层：
    - tests/test_imports.py  —— 顶层模块导入冒烟
    - tests/unit/            —— 纯离线单测（核心底座、PDF 语料库、Agent 逻辑、Pipeline）
    - tests/memory/          —— 对话与每日简报记忆子系统（src/memory 及上游门面/收敛契约）
    - tests/api/             —— Web UI FastAPI 路由与前后端契约测试
    - tests/integration/     —— 需要真实 LLM / Embedding 调用并可能读写本地索引的集成测试

默认策略：
    `pytest` 默认跳过 `tests/integration/`（即便本地 `.env` 配了 API Key，也不会在日常回归
    中误打线上 API 或污染仓库真实的 `data/vector_db/`）。需要跑真实集成测试时，显式传入
    `pytest --run-live`（或设置环境变量 `RUN_LIVE_TESTS=1`）。
"""
import os

import pytest

LLM_CREDENTIAL_ENVS = (
    "CHAT_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "EMBEDDING_API_KEY",
)

LLM_DEPENDENT_FILES = {
    "test_answer_agent.py": "需要真实 LLM 凭据",
    "test_indexing_agent.py": "需要真实 LLM 凭据（解析与向量化）",
    "test_retrieval_agent.py": "需要真实 LLM 凭据",
    "test_llm_client.py": "需要真实 LLM 凭据",
    "test_llm_providers.py": "需要真实 LLM Provider 配置",
    "test_history_compression.py": "LLM 总结模式需要真实 LLM 凭据",
    "test_multi_pdf.py": "需要真实 LLM / Embedding 凭据",
    "test_manual_selection_mode.py": "需要真实 LLM 凭据",
    "test_metadata_dedup.py": "重建元数据索引需要 Embedding 凭据",
    "test_vector_db_content.py": "需要 Embedding 凭据",
}

LLM_DEPENDENT_STEMS = {name[:-3] for name in LLM_DEPENDENT_FILES}


def pytest_addoption(parser):
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="运行 tests/integration/ 下依赖真实 LLM/Embedding 服务的集成测试",
    )


def has_llm_credentials() -> bool:
    """仓库未设置任何 API key 环境变量时返回 False"""
    return any(os.environ.get(key) for key in LLM_CREDENTIAL_ENVS)


def is_live_enabled(config) -> bool:
    if config.getoption("--run-live", default=False):
        return True
    return (os.environ.get("RUN_LIVE_TESTS") or "").strip().lower() in ("1", "true", "yes", "on")


def pytest_collection_modifyitems(config, items):
    """收集阶段：默认跳过 integration 用例；开启 --run-live 时仍校验凭据。"""
    live_enabled = is_live_enabled(config)
    creds_ok = has_llm_credentials()

    for item in items:
        path = getattr(item, "path", None)
        filename = path.name if path is not None else ""
        in_integration = path is not None and "integration" in path.parts
        reason = LLM_DEPENDENT_FILES.get(filename)

        if in_integration or reason is not None:
            if not live_enabled:
                item.add_marker(
                    pytest.mark.skip(
                        reason="集成测试默认跳过（避免误调真实 LLM 或改写 data/）；显式传 --run-live 执行"
                    )
                )
            elif not creds_ok:
                item.add_marker(
                    pytest.mark.skip(
                        reason=f"{reason or '需要真实 LLM 凭据'}；缺少环境变量 {list(LLM_CREDENTIAL_ENVS)} 之一"
                    )
                )


@pytest.fixture(autouse=True)
def skip_without_llm_credentials(request):
    """兜底：单文件指定执行时同样遵守 --run-live 与凭据守卫"""
    nodeid = getattr(getattr(request, "node", None), "nodeid", "") or ""
    module = nodeid.split("::")[0].split("/")[-1]
    if module[:-3] in LLM_DEPENDENT_STEMS:
        if not is_live_enabled(request.config):
            pytest.skip("集成测试默认跳过；请传 --run-live 执行")
        if not has_llm_credentials():
            pytest.skip("缺少 LLM 凭据环境变量，跳过依赖真实 LLM 的用例")


@pytest.fixture(autouse=True)
def _memory_upstream_off_by_default(monkeypatch):
    """测试期默认关闭上游 LLM-Memory 寻址，避免单测误连本机真实库。"""
    monkeypatch.delenv("LLM_MEMORY_REPO", raising=False)
    monkeypatch.delenv("LLM_MEMORY_MCP_ENABLED", raising=False)
    try:
        from src.memory import upstream

        monkeypatch.setattr(upstream, "_client", None, raising=False)
    except Exception:  # noqa: BLE001
        pass
