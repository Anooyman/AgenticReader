"""后台任务车道——把耗时的 pipeline 操作从 HTTP 请求里挪出去。

改自 ai-research-pipeline 的 webapp/services/job_runner.py。

## 为什么需要它

处理一篇 PDF 要 15-30 分钟（下载 -> IndexingAgent 索引 -> 六维度问答 ->
生成摘要 -> 写入 memory），web 文章几分钟。这不可能放在请求里同步等，必须
后台跑、前端轮询进度。

## 只有一条车道

这里管的是会写 pipeline_queue.json 的那类任务，必须串行——queue 是整
文件读写，两个任务同时改会互相覆盖（queue_store.queue_transaction 的锁
保证单次读改写原子，但让两个长任务交错跑仍然没有意义：它们最终都要改
同一批条目的状态）。

对话入库是另一条独立车道（src/ui/backend/services/chat_ingest.py 自己的
worker），刻意不放进这里：它只写 memory、不碰 queue，没有串行必要，而且
挤在同一条队列里会被一个 30 分钟的 PDF 任务堵死。

## 直接函数调用，不是 subprocess

原 ai-research-pipeline 实现里，process_pdf_queue.py/process_web_queue.py
是通过 subprocess 用 AgenticReader 的 venv 跑的——因为当时两个仓库不在
同一个 Python 进程里（webapp 主进程要保持轻量）。合并进 AgenticReader
后，这些脚本的 main_async() 就是普通函数，直接 await 调用即可。

**这也意味着丢掉了 subprocess 天然带来的超时保护（进程被 kill）**——
原实现的 TIMEOUTS 字典本来是传给 subprocess_util.run_subprocess() 用的，
这里改用 asyncio.wait_for() 包一层，效果等价：超时即抛
asyncio.TimeoutError，被下面统一捕获为任务失败，不会让一次挂死的调用
拖垂整条任务车道。
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from src.config.settings import resolve_provider
from src.pipeline.paths import STATE_DIR, write_json_atomic

logger = logging.getLogger(__name__)

JOBS_PATH = STATE_DIR / "webapp_jobs.json"

# 任务历史只保留最近这么多条——这个文件每次写都是整体重写，不设上限的话
# 会随使用无限膨胀。运行中/排队中的任务永远保留，只裁剪已结束的。
MAX_JOB_HISTORY = 200

# 墙钟上限。取值依据：PDF 实测 15-30 分钟（含索引与多次串行 LLM 调用），
# 给到 45 分钟留足余量；超出基本可以断定是卡死而不是慢。
TIMEOUTS = {
    "process_pdf": 45 * 60,
    "process_web": 15 * 60,
    "sync_memory": 30 * 60,
    "render_report": 5 * 60,
    # 轻量入库：一天 ≈ 数十张卡片，每张递一次上游 `ingest(source_type=brief)`
    # 走 agentic 抽取（实测单份摘要级文档 ~94s，卡片量级同阶）。
    # 这里曾是 10min——那是"零 LLM 本地直写，解析 HTML+串行 embedding，一天
    # 几分钟"旧口径的遗产；2026-11-25 抬到 60min，按 ~30 卡/天 × ~90s 算留了
    # 一倍余量。60min 在 2026-12-07 实测被证伪：12-03～12-06 四个冷天批量
    # 入库全部精确撞 3600s 超时、日期分别卡在 153/161/221 行（完成日参照
    # ~240-250 行）。根因不是卡死：上游是单写者存储，per-card ingest 本身就
    # 是吞吐上限——`upstream_ingest` 的 `_get_ingest_lock` 让卡片排队执行
    # （上游 store_lock 全局独占，并发本身无收益，锁只是排队不挨刀），
    # 31 卡 × ~90s ≈ 47min 已经贴到 60min 天花板上，再遇上个别卡片磨到
    # 600s 硬 cap 就整批超时。dedup 是抽取前跳过的，"重试续上未入库的"
    # 属实，但每轮重试要为残余卡片再付一轮全额抽取，越攒越慢不是收敛。
    # 抬到 3h：让一个冷天在一次尝试内跑完，而不是靠反复 60min 撞墙碰运气。
    "load_brief_date": 180 * 60,
}

ACTIVE_STATUSES = ("queued", "running", "cancelling")

# 轻量入库撞时间盒后自动续排的轮数上限（不含首轮）。续排是幂等的
# （上游抽取前按 chunk hash 跳过已落库卡片），上限只防"上游真死了
# 却无限静默重排"——那该是失败，该让人看。
MAX_AUTO_RESUMES = 3

_queue: Optional[asyncio.Queue] = None
_state_lock: Optional[asyncio.Lock] = None

# 当前正在跑的任务——cancel_job() 需要拿到实际的 asyncio.Task 才能真正
# 中断一个"running"状态的任务（光改 JSON 里的状态字段并不会打断一个正在
# await 的协程）。同一时刻车道是单条串行的，所以只需要记一个，不需要
# 每个 job_id 一个 Task 的字典。
_running_job_id: Optional[str] = None
_running_task: Optional[asyncio.Task] = None
# 区分"我们自己主动取消了当前任务"和"整条 worker 被取消"（比如应用关闭）
# ——两者在 await 当前任务时都表现为 CancelledError，必须靠这个标记位
# 分辨：前者要吞掉异常继续跑下一个任务，后者要原样往上冒泡让 worker 停。
_job_cancel_requested = False


# ---- 状态文件 ----

def _load_jobs() -> dict:
    if not JOBS_PATH.exists():
        return {"jobs": []}
    try:
        with open(JOBS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        logger.warning("任务状态文件无法解析，按空状态重来: %s", JOBS_PATH)
        return {"jobs": []}
    data.setdefault("jobs", [])
    return data


def _save_jobs(data: dict) -> None:
    jobs = data.get("jobs", [])
    active = [j for j in jobs if j["status"] in ACTIVE_STATUSES]
    finished = [j for j in jobs if j["status"] not in ACTIVE_STATUSES]
    data["jobs"] = active + finished[-MAX_JOB_HISTORY:]
    write_json_atomic(JOBS_PATH, data)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


async def _update_job(job_id: str, **fields) -> None:
    async with _state_lock:
        data = _load_jobs()
        for job in data["jobs"]:
            if job["job_id"] == job_id:
                job.update(fields)
                break
        _save_jobs(data)


def list_jobs() -> list:
    """给 API 轮询用。最近创建的在前。"""
    jobs = _load_jobs()["jobs"]
    return sorted(jobs, key=lambda j: j.get("created_at", ""), reverse=True)


# ---- 入队 ----

async def enqueue(kind: str, target: str, title: str = "", item_type: str = None,
                  resume_attempt: int = None) -> dict:
    """登记一个任务并放进车道。

    同一个 target 已经在排队或运行中时直接返回那一条，不重复入队——用户
    连点两下"加载"不该跑两遍，而重复跑同一个 item 会让两次调用同时改
    同一批 queue 条目。

    resume_attempt 是给"轻量入库自动续跑"用的计数器：只有超时自动续排的
    任务带它（原任务 +1），手动重试不带——手动重试意味着用户看过这个任务，
    续跑预算该从头再算一次。
    """
    async with _state_lock:
        data = _load_jobs()
        for job in data["jobs"]:
            if job["target"] == target and job["status"] in ACTIVE_STATUSES:
                return job

        job = {
            "job_id": str(uuid.uuid4()),
            "kind": kind,
            "target": target,
            "item_type": item_type,
            "title": title,
            "status": "queued",
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
            "error": None,
        }
        if resume_attempt is not None:
            job["resume_attempt"] = int(resume_attempt)
        data["jobs"].append(job)
        _save_jobs(data)

    await _queue.put(job["job_id"])
    logger.info("任务入队 %s: %s (%s)", job["job_id"][:8], target, kind)
    return job


async def retry_job(job_id: str) -> dict:
    """把一个已结束的失败/中断任务重新入队。"""
    async with _state_lock:
        data = _load_jobs()
        job = next((j for j in data["jobs"] if j["job_id"] == job_id), None)
    if job is None:
        return {"ok": False, "error": f"任务不存在: {job_id}"}
    if job["status"] not in ("failed", "interrupted"):
        return {"ok": False, "error": f"任务当前状态为 {job['status']}，不是失败/中断，无需重试"}

    new_job = await enqueue(job["kind"], job["target"], title=job.get("title", ""),
                             item_type=job.get("item_type"))
    return {"ok": True, "job": new_job}


async def cancel_job(job_id: str) -> dict:
    """取消一个排队中或正在运行的任务。

    排队中：直接标记为 cancelled——job_id 仍然留在 asyncio.Queue 里，
    但 run_forever() 在真正取出执行前会重新读一遍当前状态，发现不再是
    queued 就跳过，不会执行 _run_job()。

    运行中：调用 asyncio.Task.cancel()。_run_job() 内部各分支用
    asyncio.wait_for 包着实际调用，取消会转化成 CancelledError 从
    wait_for 抛出——run_forever() 单独捕获这个异常，标记为 cancelled
    而不是 failed。底层 pipeline_queue.json 里对应条目会停在
    in_progress，交给 select_processable() 的 reset_stale_in_progress
    自愈（和服务器重启中断是同一套恢复机制，不用在这里特殊处理）。"""
    async with _state_lock:
        data = _load_jobs()
        job = next((j for j in data["jobs"] if j["job_id"] == job_id), None)
        if job is None:
            return {"ok": False, "error": f"任务不存在: {job_id}"}
        if job["status"] not in ACTIVE_STATUSES:
            return {"ok": False, "error": f"任务当前状态为 {job['status']}，无法取消"}
        job["status"] = "cancelling" if job["status"] == "running" else "cancelled"
        if job["status"] == "cancelled":
            job["finished_at"] = _now()
            job["error"] = "用户取消"
        _save_jobs(data)

    if job_id == _running_job_id and _running_task is not None:
        global _job_cancel_requested
        _job_cancel_requested = True
        _running_task.cancel()

    return {"ok": True}


async def delete_job(job_id: str) -> dict:
    """从账本删除一条已结束的任务（done/failed/interrupted/cancelled）。

    还在排队/运行中的不收——先取消。不是洁癖：账本行没了，那条任务照跑，
    跑完再想改状态就只能靠"找不到行就什么都不做"兜底，而用户在任务侧
    栏看到的就是"任务消失了但活还在干"。想清空就先取消再删，一步都不许跳。
    """
    async with _state_lock:
        data = _load_jobs()
        job = next((j for j in data["jobs"] if j["job_id"] == job_id), None)
        if job is None:
            return {"ok": False, "error": f"任务不存在: {job_id}"}
        if job["status"] in ACTIVE_STATUSES:
            return {"ok": False,
                    "error": "任务还在排队/运行中，请先取消再删除"}
        data["jobs"] = [j for j in data["jobs"] if j["job_id"] != job_id]
        _save_jobs(data)
    return {"ok": True}


def _summarize_brief_errors(errors: list) -> str:
    """将逐卡重复的相同错误归并成可读摘要，避免 20+ 张卡刷出几千字重复红墙。

    单一错误原样保留（向后兼容已有断言）；多张卡片报完全相同的错误原因时合并为
    `<原因>（共 N 项：id1, id2, ...）`。
    """
    if not errors:
        return "没有写入任何条目"
    if len(errors) == 1:
        return str(errors[0])

    grouped: dict[str, list[str]] = {}
    passthrough: list[str] = []
    for raw in errors:
        text = str(raw or "").strip()
        if not text:
            continue
        if ": " in text and not text.startswith("已熔断跳过"):
            item_id, reason = text.split(": ", 1)
            if item_id and len(item_id) <= 80 and " " not in item_id:
                grouped.setdefault(reason, []).append(item_id)
                continue
        passthrough.append(text)

    parts: list[str] = []
    for reason, ids in grouped.items():
        if len(ids) == 1:
            parts.append(f"{ids[0]}: {reason}")
        else:
            preview = "、".join(ids[:4])
            suffix = f" 等 {len(ids)} 项" if len(ids) > 4 else f" 共 {len(ids)} 项"
            parts.append(f"{reason}（{preview}{suffix}）")
    parts.extend(passthrough)
    return "；".join(parts) if parts else "; ".join(str(e) for e in errors)


# ---- 各类任务的执行 ----

async def _run_job(job: dict) -> dict:
    kind, target = job["kind"], job["target"]

    if kind == "process_item":
        item_type = job.get("item_type")
        timeout_key = "process_pdf" if item_type == "pdf_arxiv" else "process_web"
        try:
            if item_type == "pdf_arxiv":
                from src.pipeline.process_pdf_queue import main_async as process_pdf_main_async
                await asyncio.wait_for(
                    process_pdf_main_async(limit=0, provider=resolve_provider(None), item_id=target),
                    timeout=TIMEOUTS[timeout_key],
                )
            else:
                from src.pipeline.process_web_queue import main_async as process_web_main_async
                await asyncio.wait_for(
                    process_web_main_async(limit=0, item_id=target),
                    timeout=TIMEOUTS[timeout_key],
                )
        except asyncio.TimeoutError:
            return {"error": f"处理 {target} 超时（>{TIMEOUTS[timeout_key]}s）"}
        except Exception as e:  # noqa: BLE001
            return {"error": f"处理 {target} 失败: {e}"}
        # process_pdf_queue/process_web_queue 的 process_item() 已经在内部
        # inline 调用了一次 ingest_source（见两者实现），这里不需要再补一次
        # sync_memory_ingest——与合并前 ai-research-pipeline 的两阶段设计
        # （处理完摘要落盘 -> 单独再 ingest）不同，是本次合并时的简化。
        return {"ok": True}

    if kind == "sync_memory":
        try:
            from src.pipeline.sync_memory_ingest import main_async as sync_memory_main_async
            await asyncio.wait_for(
                sync_memory_main_async(limit=0, provider=resolve_provider(None), item_id=None),
                timeout=TIMEOUTS["sync_memory"],
            )
        except asyncio.TimeoutError:
            return {"error": f"批量入库超时（>{TIMEOUTS['sync_memory']}s）"}
        except Exception as e:  # noqa: BLE001
            return {"error": f"批量入库失败: {e}"}
        return {"ok": True}

    if kind == "render_report":
        try:
            from src.pipeline.paths import OUTPUT_DIR
            from src.pipeline.render_report import render_report

            html_content = await asyncio.wait_for(
                asyncio.to_thread(render_report, target), timeout=TIMEOUTS["render_report"],
            )
            out_dir = OUTPUT_DIR / target
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "report.html").write_text(html_content, encoding="utf-8")
        except asyncio.TimeoutError:
            return {"error": f"生成报告超时（>{TIMEOUTS['render_report']}s）"}
        except Exception as e:  # noqa: BLE001
            return {"error": f"生成报告失败: {e}"}
        return {"ok": True}

    if kind == "load_brief_date":
        # 把一天的简报灌进记忆（namespace AATF）。
        # target 就是一个 YYYY-MM-DD；driver 白名单只剩 local（桥已退役），
        # 但"写进哪个库"仍由 gateway 的 auto 路由决定：上游可用→逐卡递
        # upstream ingest(source_type=brief)（agentic，这就是下面预算的由来），
        # 否则本地直写。
        from src.memory import gateway

        try:
            outcome = await asyncio.wait_for(
                gateway.load_brief_date(target), timeout=TIMEOUTS["load_brief_date"],
            )
        except asyncio.TimeoutError:
            # 超时不该直接刷红：上游是单写者，冷天耗时只能贴着
            # 卡数×单卡抽取时间走，个别长尾卡再磨蹭一下就会越过时间盒。
            # load_brief_date 天然幂等续跑（上游在抽取前就按 chunk hash
            # 跳过已落库的卡片），续排一个任务没有额外代价，红字才是
            # 代价——所以这里自动续排，用满 MAX_AUTO_RESUMES 轮才认输
            # （那时多半真是上游出了状况，值得让人看一眼）。
            attempt = int(job.get("resume_attempt") or 0)
            if attempt < MAX_AUTO_RESUMES:
                return {"ok": True,
                        "detail": (f"时间盒（{TIMEOUTS['load_brief_date'] // 60}分钟）用尽，"
                                   f"当天尚未全部入库——已在后台自动续跑"
                                   f"（第 {attempt + 1}/{MAX_AUTO_RESUMES} 轮，幂等不重复）"),
                        "auto_enqueue": {"kind": "load_brief_date", "target": target,
                                         "title": job.get("title") or f"轻量入库 {target}",
                                         "resume_attempt": attempt + 1}}
            return {"error": f"加载简报 {target} 超时"
                             f"（>{TIMEOUTS['load_brief_date']}s）"
                             f"——自动续跑 {MAX_AUTO_RESUMES} 轮后仍未完成，"
                             "请检查上游 LLM-Memory 服务是否正常"}
        except Exception as e:  # noqa: BLE001
            return {"error": f"加载简报 {target} 失败: {e}"}

        if not outcome.get("loaded"):
            # skipped-only（该天早已入库 / 空日期）是正常结局不是失败——
            # /briefs 的"轻量入库"按钮不区分已加载日期，重复点就走这里。
            if outcome.get("skipped") and not outcome.get("errors"):
                return {"ok": True, "detail": "已是最新，无新条目写入"}
            errors = outcome.get("errors") or ["没有写入任何条目"]
            return {"error": f"加载简报 {target} 未完成: {_summarize_brief_errors(errors)}"}
        # 日期本身处理了，但个别 kind 抽取/入库失败——任务算成功完成，把
        # 警告留在 job.detail 里让 UI 显示，别把整体判成失败。
        if outcome.get("errors"):
            logger.warning("简报日期 %s 有警告: %s", target, outcome["errors"])
            return {"ok": True, "detail": _summarize_brief_errors(outcome["errors"])}
        return {"ok": True}

    return {"error": f"未知任务类型: {kind}"}


# ---- worker ----

async def run_forever() -> None:
    """管线任务车道的常驻 worker。

    循环体整个包在 try/except 里：asyncio task 里逃出去的异常会被静默
    吞掉，worker 就此死掉而外部毫无察觉——之后所有任务都会永远停在
    queued。"""
    logger.info("管线任务 worker 已启动")
    while True:
        job_id = None
        global _running_job_id, _running_task, _job_cancel_requested
        try:
            job_id = await _queue.get()
            async with _state_lock:
                data = _load_jobs()
                job = next((j for j in data["jobs"] if j["job_id"] == job_id), None)
            if job is None:
                continue
            # 排队期间被 cancel_job() 取消——状态已经不是 queued 了，
            # 直接跳过，不真正执行。
            if job["status"] != "queued":
                logger.info("任务已被取消，跳过 %s: %s", job_id[:8], job.get("target"))
                continue

            await _update_job(job_id, status="running", started_at=_now())
            logger.info("任务开始 %s: %s", job_id[:8], job["target"])

            _running_job_id = job_id
            _running_task = asyncio.create_task(_run_job(job))
            try:
                outcome = await _running_task
            except asyncio.CancelledError:
                if _job_cancel_requested:
                    # 我们自己发起的取消：吞掉异常，标记状态，继续跑下一
                    # 个任务，不能 raise——那样会连累整条 worker 停摆。
                    _job_cancel_requested = False
                    await _update_job(job_id, status="cancelled", finished_at=_now(), error="用户取消")
                    logger.info("任务已取消 %s: %s", job_id[:8], job["target"])
                    continue
                raise  # 不是我们发起的取消（比如应用关闭），原样往上冒泡
            finally:
                _running_job_id = None
                _running_task = None
                # 任务无论如何收尾都要把取消标志清掉：只在 CancelledError
                # 分支复位，就会留下"cancel 落在正常完成之后"的窗口——
                # 标志 True 残留，下一轮把一次正常结束误读成用户取消。
                _job_cancel_requested = False

            if "error" in outcome:
                await _update_job(job_id, status="failed", finished_at=_now(), error=outcome["error"])
                logger.warning("任务失败 %s: %s", job_id[:8], outcome["error"])
            else:
                # detail 是"成功但有警告"（比如某天里某个 kind 抽取失败）——
                # 不影响状态，只是别把它藏着。
                fields = {"status": "done", "finished_at": _now()}
                if outcome.get("detail"):
                    fields["detail"] = outcome["detail"]
                await _update_job(job_id, **fields)
                logger.info("任务完成 %s: %s", job_id[:8], job["target"])
                # 轻量入库撞时间盒的自动续排：上一轮标记成 done（带
                # detail 说明）、续排的任务紧接着进车道——用户看到的
                # 是一串"续跑中"而不是最后一根红针。
                if outcome.get("auto_enqueue"):
                    spec = outcome["auto_enqueue"]
                    await enqueue(spec["kind"], spec["target"],
                                  title=spec.get("title", ""),
                                  resume_attempt=spec.get("resume_attempt"))
        except asyncio.CancelledError:
            logger.info("管线任务 worker 停止")
            raise
        except Exception as e:  # noqa: BLE001
            logger.exception("任务执行出错，worker 继续运行")
            if job_id:
                try:
                    await _update_job(job_id, status="failed", finished_at=_now(), error=f"worker 异常: {e}")
                except Exception:  # noqa: BLE001
                    pass


async def recover_on_startup() -> None:
    """把上次进程被杀时留下的任务收拾干净。

    留在 running 的任务对应的调用早就随父进程一起没了，标成 interrupted；
    留在 queued 的重新入队继续跑。

    不需要在这里重置 queue 条目的 in_progress 状态——process_pdf_queue.py/
    process_web_queue.py 每次启动都会调 select_processable，它内部的
    reset_stale_in_progress 会把遗留的 in_progress 打回 pending。"""
    async with _state_lock:
        data = _load_jobs()
        requeue = []
        for job in data["jobs"]:
            if job["status"] == "running":
                # 轻量入库 / 补写记忆均为 chunk-hash 幂等：服务热重载或重启时自动回队续跑，
                # 已落库的卡片毫秒级幂等跳过，不让一次重启把跑了一半的整日任务打成红字中断。
                if job.get("kind") in ("load_brief_date", "sync_memory"):
                    job["status"] = "queued"
                    job["started_at"] = None
                    requeue.append(job["job_id"])
                else:
                    job["status"] = "interrupted"
                    job["finished_at"] = _now()
                    job["error"] = "服务重启，任务被中断"
            elif job["status"] == "cancelling":
                # 取消请求发出后、worker 还没来得及处理 CancelledError
                # 就被重启打断——直接按取消收尾，不重新入队。
                job["status"] = "cancelled"
                job["finished_at"] = _now()
                job["error"] = "用户取消"
            elif job["status"] == "queued":
                requeue.append(job["job_id"])
        _save_jobs(data)

    for job_id in requeue:
        await _queue.put(job_id)
    if requeue:
        logger.info("重启后重新入队 %d 个任务", len(requeue))


def init() -> None:
    """在事件循环里创建队列与锁（asyncio 原语必须绑定到运行中的 loop，
    不能在 import 时建）。"""
    global _queue, _state_lock
    _queue = asyncio.Queue()
    _state_lock = asyncio.Lock()
