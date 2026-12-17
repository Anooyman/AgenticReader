"""src/memory/ 子系统的配置桥接层。

不重新发明凭证体系——复用 AgenticReader 已有的 LLM_CONFIG/LLM_EMBEDDING_CONFIG
（src/config/settings.py）和 LLMBase（src/core/llm/client.py）。这里只额外提供
两件事：
1. 记忆库自己的存储路径、namespace 常量；
2. 每个 embedding 模型对应的向量维度——LanceDB 建表时需要固定 schema 宽度，
   且这个数字不能从 LLMBase 的懒加载 embedding_model 实例反向推导（推导需要
   先真的调一次 API），所以在这里维护一份显式映射。
"""
import logging
import os
from typing import List, Optional

from src.config.settings import (
    DATA_ROOT,
    get_embedding_model_env_var,
    get_embedding_model_name,
    resolve_provider,
)

logger = logging.getLogger(__name__)

MEMORY_DB_DIR = os.path.join(DATA_ROOT, "memory_db")

# 上游路上"卡片 → 摘要 JSON"的落地处。上游的 ingest 只读**一个文件**
# （isfile + size guard + allow/deny 检查都冲着文件去），所以轻量入库那条
# 上游路必须先把卡片写成一份结构上像 ai_research 摘要的 JSON 再递过去——
# 这个目录就是那份中转，不是第二个库：内容随时可以从 BRIEFS_DIR 重算，
# 删了也不掉任何事实。落盘一律走 write_json_atomic 那套惯例。
MEMORY_STAGING_DIR = os.path.join(DATA_ROOT, "memory_staging", "brief")

# 每篇论文/文章一个 source_id（=doc_name），namespace 用来把"论文/文章摘要"
# 和"webapp 对话历史"分开检索（两者语义不同，混在一起会互相污染 top-k）。
NAMESPACE_AI_RESEARCH = "ai-research"
NAMESPACE_WEBAPP_CHAT = "webapp-chat"

# DA 裁决：本地 brief 加载写入 A 自库 data/memory_db/ 时落在这个
# namespace——已由 brief_ingest.load_brief_date_local 实装（/briefs 页
# "轻量入库"驱动），缺省检索作用域不含它，按需经会话 memory-scope 勾选。
NAMESPACE_AATF = "AATF"

# D-B 检索作用域语义（唯一实现处在 src/memory/gateway.py 的
# resolve_search_namespaces）：
#   namespaces=None → 本白名单（自库两车道：pipeline 摘要 + 对话入库）
#   namespaces="*"  → 全部 namespace
#   显式列表        → 按列表子集
# 底层 vector_store._where 对 None/"*" 的不生成过滤行为保持不变，
# 天花板只加在 gateway 层。
DEFAULT_SEARCH_NAMESPACES: List[str] = [NAMESPACE_AI_RESEARCH, NAMESPACE_WEBAPP_CHAT]

# 会话检索范围校验用的外部 namespace 白名单占位（现恒空；将来接外部
# 记忆源时在这里登记，gateway 与 sessions PATCH 端点共用同一来源）。
EXTERNAL_SEARCH_NAMESPACES: List[str] = []

# ---- 记忆读写路由开关（收敛 Phase 1）----
# policy 只在这里定义，选路动作在 gateway（policy 在本层 / 执行在别处，与
# browse/delete 的分工同构）。这里刻意**不含**任何 namespace 知识：三个显式
# 名字（ai-research / webapp-chat / AATF）还是上面的常量，路由只决定"走哪条
# 路"，不决定"写哪个 ns"。
MEMORY_STORE_MODE_ENV = "MEMORY_STORE_MODE"
MEMORY_MODE_AUTO = "auto"        # 缺省：上游可用走上游，否则本地旧路
MEMORY_MODE_LOCAL = "local"      # kill switch：即使上游可用也强制本地旧路
# "放弃旧 workflow"这件事需要一个能硬切干净的档位：auto 在上游不可达时仍然
# 会退回本地库，那对开发机是便利、对"记忆只应该有一个家"这条要求是漏洞——
# 差口就是从这里长出来的。upstream 档把这条退路明着关掉：不可达就报错，
# 报错里带上游失败原因，让人去修上游而不是让记忆悄悄落到第二个库里。
MEMORY_MODE_UPSTREAM = "upstream"
MEMORY_MODES = (MEMORY_MODE_AUTO, MEMORY_MODE_LOCAL, MEMORY_MODE_UPSTREAM)

# 非法取值只 warning 一次，别每次 search/ingest 都刷屏（同 _DIMENSION_CHECK_LOGGED 的口径）。
_BAD_MODE_LOGGED: set = set()


def get_memory_store_mode() -> str:
    """读 MEMORY_STORE_MODE，返回 `"auto"` / `"local"` / `"upstream"`。

    未设 / 空 / 取值不在白名单 → `"auto"`（缺省行为＝上游可用就走上游）。这是
    纯 env 读取，不碰 settings 也不碰上游——路由决策链上唯一允许在 gateway
    之外读的 env 开关，其它上游可用性判断一律走 upstream.upstream_available()。

    `"upstream"` 是反向的硬档（不是"更高级的默认"）：gateway 在选不到上游时
    抛错而不是回落本地，所以这档要求"记忆只有一个家"这条要求真的被守住；
    选它的人同时该知道 `local` 那把 kill switch 仍然有效，别把两种开关混用成
    "既想走上游又想留在本地"。
    """
    raw = (os.environ.get(MEMORY_STORE_MODE_ENV) or "").strip().lower()
    if not raw:
        return MEMORY_MODE_AUTO
    if raw not in MEMORY_MODES:
        if raw not in _BAD_MODE_LOGGED:
            _BAD_MODE_LOGGED.add(raw)
            logger.warning("%s 取值 %r 不在白名单 %s，按 %s 处理",
                           MEMORY_STORE_MODE_ENV, raw, list(MEMORY_MODES), MEMORY_MODE_AUTO)
        return MEMORY_MODE_AUTO
    return raw


# 已知 embedding 模型 -> 向量维度。新增模型时在这里补一条即可。
_KNOWN_DIMENSIONS = {
    "text-embedding-ada-002": 1536,
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-004": 768,
    # Ollama 侧常见的 embedding 模型（settings 默认的 llama3 不是 embedding
    # 模型，维度未知，落到默认值并被下面的校验报错）。
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "all-minilm": 384,
    "snowflake-arctic-embed": 1024,
    # 火山方舟 Coding Plan 的多模态 embedding；当前按 2048 维使用。
    "doubao-embedding-vision-251215": 2048,
    "doubao-embedding-vision-250615": 2048,
}

_DEFAULT_DIMENSIONS = 1536  # ada-002 是当前配置里两个 provider 的共同默认

# 每个 provider 在不配任何环境变量时实际会用的模型名，用来区分
# "用户没配"（只警告）和"用户配了一个我们不知道维度的模型"（报错）。
_PROVIDER_DEFAULT_MODELS = {
    "azure": None,  # azure 侧 EMBEDDING_MODEL 本来就没有默认值
    "openai": "text-embedding-ada-002",
    "ollama": "llama3",
    "gemini": "text-embedding-004",
}

# 维度校验的报错只打一次，避免 ingest/search 每次调用都刷日志。
_DIMENSION_CHECK_LOGGED = set()


def _log_dimension_check(provider: str, model_name: Optional[str]) -> None:
    """静态维度一致性校验（不打 API）。

    LanceDB 建表时把向量列宽度写死，若建表用的维度和模型真实输出维度不一致，
    写入不会报错但库里的向量是错的——检索会静默给出无关结果，比崩掉更难查。
    这里只能做映射表层面的静态校验：模型名在 _KNOWN_DIMENSIONS 里就有明确
    维度可对照，否则只能按默认 1536 建表，所以必须把风险说清楚。
    真做实际 probe 代价太大（要联网打一次 embedding API），留在这里不做。
    # TODO: 若以后需要在首次建表前做真 probe（例如对未知模型打一次
    # embed_query 拿 len(result[0]) 与 _KNOWN_DIMENSIONS 对照），应加在 memory
    # 库初始化路径上且带超时，而不是每次 ingest/search 都打 API。
    """
    if model_name is not None and model_name in _KNOWN_DIMENSIONS:
        return
    key = (provider, model_name)
    if key in _DIMENSION_CHECK_LOGGED:
        return
    _DIMENSION_CHECK_LOGGED.add(key)

    env_var = get_embedding_model_env_var(provider)
    known = ", ".join(f"{k}={v}" for k, v in sorted(_KNOWN_DIMENSIONS.items()))
    if model_name is None:
        # 该 provider 没有默认模型名（azure 侧 EMBEDDING_MODEL 未设）：此时按
        # 本项目文档化的默认（ada-002 / 1536 维）建表是有意行为，不算配错，
        # 所以只给 warning 提示可以改哪条 env，避免默认安装下每开一次 /memory
        # 页面就刷一条 ERROR。
        logger.warning(
            "Embedding 维度校验：provider=%s 未配置 embedding 模型名，按本项目默认"
            " %d 维（text-embedding-ada-002）建表。若你实际用的是其它维度"
            "模型，请设置环境变量 %s。",
            provider, _DEFAULT_DIMENSIONS, env_var,
        )
    else:
        logger.error(
            "Embedding 维度校验：provider=%s 配置的模型 %r 不在已知维度表中，"
            "LanceDB 记忆库会按 %d 维建表；若该模型实际输出维度不是 %d 维，"
            "写入会静默失败或写坏记忆库。请改环境变量 %s，或把该模型的维度"
            "补进 src/memory/config.py 的 _KNOWN_DIMENSIONS（已知：%s）。",
            provider, model_name, _DEFAULT_DIMENSIONS, _DEFAULT_DIMENSIONS,
            env_var, known,
        )


def get_embedding_dimensions(provider: Optional[str] = None) -> int:
    """按当前配置的 embedding 模型名解析向量维度。解析不到时回退到 1536
    （text-embedding-ada-002 的维度，也是本项目目前所有 provider 的默认模型），
    不抛异常——维度只影响建表 schema，不该在配置加载阶段就让整个记忆子系统
    无法初始化。

    provider 缺省时走 settings.resolve_provider(None) 而不是写死 "azure"：
    默认值曾经让"调用方懒得传 provider"的路径按 azure 的 embedding 模型查
    维度表，而实际建库用的是 app_config/env 选中的那个 provider——两边模型
    不一样时维度就错配了（错配的后果按 provider 而定：建表能过、写入静默
    失败）。缺省即"跟全仓 provider 决策链一致"，与 gateway._store() 的调用
    方式统一。

    模型名走 settings.get_embedding_model_name()，与 client.py / providers.py
    创建 embedding 实例时读到的是同一个值；模型名不在已知维度表里时打 ERROR
    （见 _log_dimension_check），避免静默按 1536 建表写坏 LanceDB 库。"""
    provider = (provider or resolve_provider(None)).lower()
    model_name = get_embedding_model_name(provider)
    _log_dimension_check(provider, model_name)
    if model_name is None:
        # 配置缺失，沿用默认；同时说明"如果本意是别的模型请改 env"
        default_model = _PROVIDER_DEFAULT_MODELS.get(provider)
        if default_model and default_model in _KNOWN_DIMENSIONS:
            return _KNOWN_DIMENSIONS[default_model]
        return _DEFAULT_DIMENSIONS
    return _KNOWN_DIMENSIONS.get(model_name, _DEFAULT_DIMENSIONS)
