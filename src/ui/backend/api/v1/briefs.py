"""简报浏览 REST API——每日简报的读取与按需加载。改自 ai-research-pipeline
的 webapp/api/briefs.py。

这一组接口让 WebUI 成为操作入口：先浏览、再挑感兴趣的加载，而不是像批
处理脚本那样一跑就是把当天全部条目都处理掉（十几篇 PDF 要四五个小时）。

GET 是纯读（解析 HTML，不写任何状态），POST 才会登记 queue 并派发后台
任务——任务本身由 job_runner 串行执行。
"""
import asyncio
import logging
import os
import re
import threading
import uuid
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException

from src.ui.backend.services import briefs_data, job_runner
from ...config import PDF_DIR

router = APIRouter()

# 轻量入库的日期参数——沿用原 /memory 页 /load-jobs 的 _normalize_dates
# 语义：dates 列表或单个串、格式校验、去重排序、跨日单次上限 40。
# 格式错误挡在入队之前，别让它晚一步在 job 里才炸出来。
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_DATES_PER_REQUEST = 40


def _normalize_dates(body: dict) -> list:
    """dates: [...] / "YYYY-MM-DD"，或旧参数 coverage_date 单值（兼容保留）。"""
    raw = (body or {}).get("dates")
    if raw is None:
        raw = (body or {}).get("coverage_date")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise HTTPException(status_code=400,
                            detail="dates: 需要非空的 YYYY-MM-DD 日期列表（或 coverage_date 单值）")
    valid = sorted({d.strip() for d in raw if isinstance(d, str) and _DATE_RE.match(d.strip())})
    if not valid:
        raise HTTPException(status_code=400, detail="dates 中没有合法的 YYYY-MM-DD 条目")
    if len(valid) > _MAX_DATES_PER_REQUEST:
        raise HTTPException(status_code=400,
                            detail=f"一次最多排 {_MAX_DATES_PER_REQUEST} 个日期，请分批")
    return valid


async def _build_memory_meta() -> dict:
    """收集 /briefs 界面解释性与日历状态所需的元数据（全部降级容错，不炸主接口）。"""
    storage_mode = "local"
    upstream_available = False
    upstream_aatf_rows = None
    upstream_ai_research_rows = None

    try:
        from src.memory import gateway
        from src.memory.config import MEMORY_MODE_AUTO, get_memory_store_mode

        mode = get_memory_store_mode()
        avail = await gateway.upstream_available()
        upstream_available = bool(avail)
        if mode == MEMORY_MODE_AUTO and upstream_available:
            storage_mode = "upstream"
        if upstream_available:
            ns_list = await gateway.upstream_namespaces()
            for entry in ns_list or []:
                name = str(entry.get("name") or "")
                rows = entry.get("rows")
                if name == "AATF":
                    upstream_aatf_rows = rows
                elif name == "ai-research":
                    upstream_ai_research_rows = rows
    except Exception:  # noqa: BLE001 - 上游探测失败只降级，不拖垮简报页
        logger.warning("memory-status: 读取上游元数据失败，按 local 降级", exc_info=True)

    html_dates, queue_by_date = await asyncio.gather(
        asyncio.to_thread(briefs_data.html_dates_presence),
        asyncio.to_thread(briefs_data.queue_stats_by_date),
    )
    return {
        "storage_mode": storage_mode,
        "upstream_available": upstream_available,
        "upstream_aatf_rows": upstream_aatf_rows,
        "upstream_ai_research_rows": upstream_ai_research_rows,
        "html_dates": html_dates,
        "queue_by_date": queue_by_date,
    }


@router.get("/memory-status")
async def get_memory_status(include_meta: bool = False):
    """各日期的真实入库计数：{"dates": {"2026-11-12": {"aatf": 37, "heavy_done": 2}, ...}}

    供 /briefs 页区分"有 HTML 未入库 / 有 HTML 已入库 / 无 HTML"三种状态
    （无 HTML 的日期根本不会出现在列表里）。数据来源是**行** + queue 事实，
    **不是任务账本**——bridge 时代的 done ≠ 库里有数据，按账本显示只会造出
    满屏"已入库"的假象（state-auditor 审计实锤）。这里的"行"走的是
    `gateway.browse_*` 那条 auto 路由：上游可用时算的是上游库，落不动才回本地
    并留一条 warning——所以 2026-11-24 实跑一次，这一屏的总数就是上游那
    5204 行，而不是 A 自库里那几十行。
    纯读，LanceDB 全行扫描是函数级 to_thread，不阻塞事件循环。

    include_meta=True（opt-in）时额外返回 meta 对象（storage_mode、上游
    AATF/ai-research 行数、各日期 HTML 存在性、重管线排队/失败计数）；
    默认 False 保持响应结构向后兼容。"""
    # 先抹掉上一轮的记号再动手读——不然一次故障会永久挂成 "degraded"，
    # 之后每一次正常读取都会被读成还在坏着。
    briefs_data.clear_read_errors()
    counts = await asyncio.to_thread(briefs_data.date_memory_counts)
    if include_meta:
        body = {"dates": counts, "meta": await _build_memory_meta()}
    else:
        body = {"dates": counts}
    errors = briefs_data.read_errors()
    if errors:
        body["degraded"] = True
        body["read_errors"] = errors
    return body


@router.get("/dates")
async def get_dates():
    return {"dates": briefs_data.available_dates()}


@router.get("/cards")
async def get_cards(coverage_date: str, include_state: bool = False, compact: bool = False):
    return await asyncio.to_thread(
        briefs_data.load_cards,
        coverage_date,
        include_state=include_state,
        compact=compact,
    )


@router.post("/load")
async def post_load(body: dict):
    """把勾选的条目登记进 queue 并派发处理任务。

    每个条目一个任务，串行跑：下载 -> 索引 -> 多维度问答 -> 摘要 -> 入库。
    PDF 单篇 15-30 分钟，所以这里只负责入队，立刻返回，进度靠 /api/v1/jobs
    轮询。"""
    coverage_date = (body or {}).get("coverage_date")
    item_ids = (body or {}).get("item_ids") or []
    if not coverage_date:
        raise HTTPException(status_code=400, detail="coverage_date is required")
    if not item_ids:
        raise HTTPException(status_code=400, detail="item_ids is required")

    to_run = await briefs_data.register_for_processing(coverage_date, item_ids)
    jobs = [
        await job_runner.enqueue(
            "process_item", entry["item_id"],
            title=entry["title"], item_type=entry["type"],
        )
        for entry in to_run
    ]
    return {"requested": len(item_ids), "queued": len(jobs), "jobs": jobs}


@router.post("/sync-memory")
async def post_sync_memory():
    """把所有还没入库的摘要补灌进 memory。

    正常路径下每篇处理完会自动入库，这个按钮是给历史欠账用的——比如
    memory 库被清空过、或早期处理的条目当时 inline ingest 失败了。"""
    job = await job_runner.enqueue("sync_memory", "__all_pending__",
                                   title="补灌全部未入库摘要")
    return {"job": job}


@router.post("/light-load")
async def post_light_load(body: dict):
    """轻量入库：这一天的简报卡片直接写进 A 自库 memory 的 namespace
    AATF，走 load_brief_date 任务——不下载 PDF、不做多维问答，零 LLM
    调用，一天几秒到几十秒就完事。

    与 /load 的分工（取代原 /memory 页的日期加载）：
      /load        重管线，条目级，产摘要 + 入 ai-research；
      /light-load  轻量级，日期级，卡片导读原文直接入 AATF。
    驱动在 gateway.load_brief_date（恒 local 直写；外部桥 driver 已退役，
    MEMORY_BRIEF_DRIVER 设旧值也只会 warning→local）。

    日期参数：{dates: [...]} 一次给多天（沿用原 /load-jobs 的批量语义），
    或 {coverage_date: "YYYY-MM-DD"} 单日兼容旧调用。逐日一个
    load_brief_date job——job_runner 对同一 target 直接返回在飞的旧 job，
    重复点同一个日期不会跑两遍。"""
    dates = _normalize_dates(body)
    jobs = [await job_runner.enqueue("load_brief_date", d, title=f"轻量入库 {d}")
            for d in dates]
    return {"requested": len(dates), "queued": len(jobs),
            "dates": dates, "jobs": jobs}


# ---- 论文"下载入库"：把卡片 PDF 拉进 data/pdf 并触发本地索引 --------------
# 原 /memory 页对话回复里「⬇下载入库」能力的本地化替身——旧实现靠 B 侧
# deepread 端点下载，本地库路线下这一步必须自己完成：下载→落 data/pdf→
# 复用 documents.py 的同一条 IndexingAgent 后台流。
_FETCH_PDF_MAX_BYTES = 100 * 1024 * 1024
_FETCH_MAX_REDIRECTS = 5
_NAME_SAFE_RE = re.compile(r"^[\w][\w.+ -]*$", re.UNICODE)
_ARXIV_URL_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})(?:v\d+)?(?:[.#][^/?]*)?(?:[?#].*)?$",
                           re.IGNORECASE)
# 摘要页/直链的 path 形状：/abs/<id>[vN][.pdf] 或 /pdf/<id>[vN][.pdf]
_ARXIV_PATH_RE = re.compile(r"^/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})(v\d+)?(?:\.pdf)?/?$",
                            re.IGNORECASE)

logger = logging.getLogger(__name__)


def _tmp_name(target):
    """本次下载独占的临时文件名——沿用 write_json_atomic 的 pid+tid 约定，
    再加 8 位 hex 熵：本端点是 async 的，两个并发协程跑在同一条事件循环
    线程上、tid 相同，光靠 pid+tid 会撞名（json_io 是同步栈，够它用；这里
    不够）。固定名 `.part` 的坏处不只是互相抢 rename——失败分支的
    unlink(missing_ok) 会删掉另一路正在写的手柄，最终 os.replace 出一份
    交错损坏的 PDF，而魔数只校验了首块，没人能发现。
    """
    return target.with_name(
        f"{target.name}.part.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}"
    )


# SSRF 护栏：规则单源住在 src/utils/ssrf_guard.py——/fetch-pdf 与
# process_pdf_queue 的下载面共用同一套"只挡内网"的黑名单，避免两个入口
# 各自漂移（覆盖范围、6to4/Teredo 兜底、DNS-TOCTOU 的已知边界都在那边写明）。
# 这里只保留 HTTP 适配层。
from src.utils import ssrf_guard


def _guard_url(url: str) -> None:
    """scheme + 主机地址双重校验；违规转成 400。"""
    try:
        ssrf_guard.ensure_public_url(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def _pdf_doc_name_from_url(url: str) -> str:
    """从 URL 推 PDF 的入库文档名（不带 .pdf 后缀）。

    arXiv 优先：id 走 briefs_parser.arxiv_id_no_version——与重管线
    process_pdf_queue 的 doc_name=item_id 约定同源，同一个条目在重管线
    和这里入的库指向同一个文档名，registry 不裂。非 arXiv 取路径末段
    消毒；认不出返回空串，由调用方 400。
    """
    m = _ARXIV_URL_RE.search(url)
    if m:
        from src.pipeline.briefs_parser import arxiv_id_no_version
        return arxiv_id_no_version(m.group(1))
    from urllib.parse import urlparse, unquote
    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    last = unquote(last)
    if last.lower().endswith(".pdf"):
        last = last[:-4]
    if not last or not _NAME_SAFE_RE.match(last):
        return ""
    return last


def _pdf_url_for_download(url: str) -> str:
    """把 arXiv 摘要页链接换成同 id 的 PDF 直链，其余原样返回。

    /abs/<id> 是 HTML 摘要页：返回 200、**不**往 /pdf/<id> 跳转，直接 GET 拿回
    来的是 text/html，过不了下面的 %PDF- 魔数校验——用户看到的就是右上角那条
    "下载入库失败：目标不是有效的 PDF 文件"。而对话里点得到的 arxiv 链接恰好
    都是 abs 形态（memory_search 的兜底 url、模型正文里的链接、AATF 卡的
    "链接："行），重管线那侧下载的却是 briefs_parser 造好的
    pdf_url=/pdf/{id}——两边不对称的缝正好漏在这条按钮路上。

    这里只做 path 段的 abs→pdf 替换：主机（含 export.arxiv.org 镜像）与版本
    号都原样留着，SSRF 校验仍逐跳照旧，多跳/镜像的行为一条没动。
    """
    parsed = urlsplit(url)
    if not (parsed.hostname or "").lower().endswith("arxiv.org"):
        return url
    m = _ARXIV_PATH_RE.match(parsed.path or "")
    if not m:
        return url
    return urlunsplit(parsed._replace(path=f"/pdf/{m.group(1)}{m.group(2) or ''}"))


def _index_status_of(doc_name_no_suffix: str) -> tuple[str, str]:
    """问 registry：这个条目索引到什么地步了，返回 (state, registry_doc_name)。

    state ∈ "indexed" / "not_indexed" / "indexed_elsewhere" / "unknown"：
      * indexed            —— 有精确同名记录且 index_path 在。判据与
                               documents.list / get_pending_pdfs 完全同源，
                               别自己再发明一套；
      * not_indexed        —— 有同名记录但索引不在，即跑挂过或半途而废；
      * indexed_elsewhere  —— 同名记录没有，但有个带版本号的兄弟条目
                               （2607.11185 → 2607.11185v1）已经索引好了。
                               注意那是**另一个文件**（data/pdf/ 里躺着的是
                               2607.11185v1.pdf，实测 registry 的名字与磁盘
                               文件名一致），所以既不能说这条已索引（虚假宣
                               称），也不该再排一次索引——同一篇论文白烧一遍
                               LLM，registry 还裂成两条；
      * unknown            —— 压根没记录，多半是用户自己把 PDF 丢进
                               data/pdf 的。不算失败，UI 别刷红字。

    认兄弟条目是必要的：doc_name 有两种历史写法——重管线与 fetch-pdf 都走
    briefs_parser 的 arxiv_id_no_version 去版本号，而 documents 页手动上传
    那批保留着版本号。只认精确名，用户点一次"下载入库"就会在同一篇论文上
    再开一份索引。
    """
    try:
        from src.core.document_management.registry import DocumentRegistry
        records = DocumentRegistry().list_all()
    except Exception:  # noqa: BLE001 - registry 缺失不影响下载入库这条路
        logger.warning("fetch-pdf: 读取 registry 失败，索引状态按 unknown 计", exc_info=True)
        return "unknown", ""

    sibling_indexed = ""
    exact_seen = False
    for rec in records:
        name = str(rec.get("doc_name") or "")
        if not name:
            continue
        index_ok = bool(rec.get("index_path")) and os.path.exists(rec["index_path"])
        if name == doc_name_no_suffix:
            exact_seen = True
            if index_ok:
                return "indexed", name
        elif re.fullmatch(rf"{re.escape(doc_name_no_suffix)}v\d+", name, re.IGNORECASE) and index_ok:
            sibling_indexed = sibling_indexed or name
    if exact_seen:
        return "not_indexed", doc_name_no_suffix
    return ("indexed_elsewhere", sibling_indexed) if sibling_indexed else ("unknown", "")


def _start_index_task(background_tasks: BackgroundTasks, doc_name: str) -> None:
    """将下载好的论文 PDF 排入后台索引任务（写入本地 PDF 语料库）。"""
    from src.ui.backend.api.v1 import documents
    try:
        from src.ui.backend.api.v1 import config as uiconfig
        preset = uiconfig.get_current_pdf_preset()
    except Exception:  # noqa: BLE001 - 配置层出问题时退到默认，别挡住入库
        preset = "high"
    background_tasks.add_task(documents._index_document_task, doc_name=doc_name,
                              provider=None, pdf_preset=preset)


@router.post("/fetch-pdf")
async def post_fetch_pdf(body: dict, background_tasks: BackgroundTasks):
    """下载论文 PDF 到 data/pdf/ 并启动索引，返回 {doc_name, status, indexed?}。

    - status="exists"：文件已在 data/pdf，同时如实带回索引状态——
      indexed=True 直接完事；未索引的顺手补排一次索引（这正是这个按钮
      该有的语义）。否则前端（paper-ingest.js）只会死等"出现在已索引
      列表"，一个之前索引失败过的条目要等满 30 分钟才等到"继续检查索引"。
    - status="started"：刚下载完，索引已进后台任务流
    - 校验 %PDF- 魔数 + 100MB 上限 + 目标不得指向内网/保留地址
    - 重定向由我们自己逐跳跟，每一跳都重新过 SSRF 校验（见 _guard_url 注记）
    """
    url = ((body or {}).get("url") or "").strip()
    # force: true —— 强制重下一遍，跳过"文件已存在"这条捷径。给前端的
    # "重试/继续检查索引"用的：文件可能是半截的（截断/写坏），光等索引
    # 永远等不出来，重试总得有点新动作。
    # force 这条键 UI 侧已经接通：api.js 的 briefs.fetchPdf 会原样带出
    # force，paper-ingest.js 在"文件已在库但没索引"的下一次重试里会带上它。
    force = bool((body or {}).get("force"))
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="url 必须是 http(s) 链接")
    doc_base = _pdf_doc_name_from_url(url)
    if not doc_base:
        raise HTTPException(status_code=400, detail="URL 推不出安全的 PDF 文件名")

    target = PDF_DIR / f"{doc_base}.pdf"
    if target.exists() and not force:
        state, registry_name = _index_status_of(doc_base)
        payload = {"status": "exists", "doc_name": target.name,
                   "indexed": state == "indexed", "index_state": state}
        # 名字对不上时把 registry 的真名给出去，前端轮询 documents.list
        # 才有得比（paper-ingest.js 拿它当第二个比对键）。
        if registry_name:
            payload["registry_doc_name"] = registry_name
        if state == "indexed":
            return payload
        if state == "indexed_elsewhere":
            # 同一篇论文的带版本号条目已入库，不再排索引（否则 registry 裂两条、
            # LLM 白烧一遍）；registry_doc_name 已带在上面，前端照它轮询就能看到。
            payload["note"] = (f"该文件的索引还没做过，但同一篇论文已按 {registry_name} "
                               f"入库存档，无需重复索引")
            return payload
        _start_index_task(background_tasks, target.name)
        payload["reindex_started"] = True
        payload["note"] = ("文件已在 PDF 库，但此前索引未完成/失败，已重新排队索引"
                           if state == "not_indexed" else "文件已在 PDF 库，索引排队中")
        return payload

    PDF_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = _tmp_name(target)
    downloaded = 0
    try:
        # follow_redirects 关掉：开着自己跳的话，第二跳不经我们手，SSRF
        # 校验就成了只看第一跳的摆设。
        async with httpx.AsyncClient(follow_redirects=False,
                                     timeout=httpx.Timeout(30.0, read=120.0),
                                     headers={"User-Agent": "Mozilla/5.0 (AgenticReader brief fetch)"}) as client:
            # abs 摘要页先换成 PDF 直链，之后每跳仍走 _guard_url 重新校验
            current = _pdf_url_for_download(url)
            for _hop in range(_FETCH_MAX_REDIRECTS + 1):
                await asyncio.to_thread(_guard_url, current)
                async with client.stream("GET", current) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location") or ""
                        if not location:
                            raise HTTPException(status_code=502, detail="重定向缺 Location")
                        current = urljoin(current, location)
                        continue
                    if resp.status_code >= 400:
                        raise HTTPException(status_code=502,
                                            detail=f"下载失败：HTTP {resp.status_code}")
                    first = True
                    with tmp_path.open("wb") as f:
                        async for chunk in resp.aiter_bytes(1 << 16):
                            if first:
                                if not chunk.startswith(b"%PDF-"):
                                    # 带上返回的 content-type：这条 400 最常见的
                                    # 成因是链接根本不是 PDF 直链（摘要页/落地
                                    # 页），光说"不是有效 PDF"用户没法自查
                                    ctype = (resp.headers.get("content-type")
                                             or "").split(";")[0].strip()
                                    hint = f"（对方返回 {ctype}）" if ctype else ""
                                    raise HTTPException(
                                        status_code=400,
                                        detail=f"目标不是有效的 PDF 文件{hint}")
                                first = False
                            downloaded += len(chunk)
                            if downloaded > _FETCH_PDF_MAX_BYTES:
                                raise HTTPException(status_code=413, detail="PDF 超过 100MB 上限")
                            f.write(chunk)
                    # 正常收尾：原子换名，再不动它自己那份 tmp
                    tmp_path.replace(target)
                    tmp_path = None  # 已改名，finally 别再 unlink
                    break
            else:
                raise HTTPException(status_code=502, detail=f"重定向超过 {_FETCH_MAX_REDIRECTS} 跳")
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"下载失败：{exc}") from exc
    except Exception as e:  # noqa: BLE001 - 落盘/清理等本地错误
        raise HTTPException(status_code=500, detail=str(e)) from e
    finally:
        # 只删自己这一路的 tmp；失败/取消都走这里，不会碰并发的另一路
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("fetch-pdf: 临时文件 %s 清理失败: %s", tmp_path, exc)

    _start_index_task(background_tasks, target.name)
    return {"status": "started", "doc_name": target.name}
