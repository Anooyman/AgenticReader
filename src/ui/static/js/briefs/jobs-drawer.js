/**
 * /briefs 右侧后台任务抽屉卡片与错误信息折叠模块
 */
(function () {
    'use strict';

    const JOB_STATUS_LABELS = {
        queued: '排队中',
        running: '执行中',
        cancelling: '取消中',
        done: '已完成',
        failed: '失败',
        interrupted: '已中断',
        cancelled: '已取消',
    };

    const JOB_STATUS_PILL_CLASS = {
        queued: 'state-running',
        running: 'state-running',
        cancelling: 'state-running',
        done: 'state-heavy',
        failed: 'state-error',
        interrupted: 'state-error',
        cancelled: 'state-unloaded',
    };

    function jobKindLabel(job) {
        const kind = String(job.kind || '');
        const target = String(job.target || '');
        if (kind === 'load_brief_date') return `整日入简报库 · ${target}`;
        if (kind === 'process_item') {
            const type = String(job.item_type || '');
            if (type === 'pdf_arxiv' || target.match(/^\d{4}\.\d{4,5}$/)) return `深度精析（论文） · ${target}`;
            return `深度精析（条目） · ${target}`;
        }
        if (kind === 'sync_memory') return target === '__all_pending__' ? '补写漏同步摘要 · 全部待补灌摘要' : `补写漏同步摘要 · ${target}`;
        if (kind === 'render_report') return '生成简报汇总页';
        return job.title || kind || target || '未命名任务';
    }

    function summarizeJobMessage(raw) {
        const text = String(raw || '').trim();
        if (!text) return { summary: '', hasMore: false, count: 0 };

        let prefix = '';
        let body = text;
        const prefixMatch = /^([^:：]+[:：]\s*)(.+)$/.exec(text);
        if (prefixMatch && prefixMatch[2].includes('; ')) {
            prefix = prefixMatch[1];
            body = prefixMatch[2];
        }
        const segments = body.split(/;\s+/).map((s) => s.trim()).filter(Boolean);
        if (segments.length <= 2 && text.length <= 240) {
            return { summary: text, hasMore: false, count: segments.length };
        }
        if (segments.length >= 2) {
            const grouped = new Map();
            const others = [];
            segments.forEach((seg) => {
                const idx = seg.indexOf(': ');
                if (idx > 0 && idx <= 80 && !seg.slice(0, idx).includes(' ')) {
                    const id = seg.slice(0, idx);
                    const reason = seg.slice(idx + 2);
                    if (!grouped.has(reason)) grouped.set(reason, []);
                    grouped.get(reason).push(id);
                } else {
                    others.push(seg);
                }
            });
            const parts = [];
            grouped.forEach((ids, reason) => {
                if (ids.length === 1) {
                    parts.push(`${ids[0]}: ${reason}`);
                } else {
                    const preview = ids.slice(0, 3).join('、');
                    const suffix = ids.length > 3 ? ` 等 ${ids.length} 项` : ` 共 ${ids.length} 项`;
                    parts.push(`${reason}（${preview}${suffix}）`);
                }
            });
            others.forEach((o) => parts.push(o));
            const joined = `${prefix}${parts.join('；')}`;
            return {
                summary: joined.length > 280 ? `${joined.slice(0, 280)}…` : joined,
                hasMore: joined !== text || segments.length > 2,
                count: segments.length,
            };
        }
        return {
            summary: `${text.slice(0, 240)}…`,
            hasMore: true,
            count: 1,
        };
    }

    function makeJobMessageBox(dom, rawText, className) {
        const box = dom('div', className);
        const parsed = summarizeJobMessage(rawText);
        if (!parsed.hasMore) {
            box.textContent = parsed.summary;
            return box;
        }
        const summaryEl = dom('div', 'job-msg-summary', parsed.summary);
        const rawEl = dom('div', 'job-msg-raw', rawText);
        rawEl.hidden = true;
        const toggleBtn = dom(
            'button',
            'job-msg-toggle',
            parsed.count > 1 ? `展开原始明细 (${parsed.count} 条)` : '展开完整信息'
        );
        toggleBtn.type = 'button';
        toggleBtn.addEventListener('click', () => {
            const expanding = rawEl.hidden;
            rawEl.hidden = !expanding;
            summaryEl.hidden = expanding;
            toggleBtn.textContent = expanding
                ? '收起明细'
                : (parsed.count > 1 ? `展开原始明细 (${parsed.count} 条)` : '展开完整信息');
        });
        box.appendChild(summaryEl);
        box.appendChild(rawEl);
        box.appendChild(toggleBtn);
        return box;
    }

    function createJobCard(job, ctx) {
        const { dom, pill, formatShortTime, formatDuration, onAction, onDelete } = ctx;
        const card = dom('div', 'job-card');
        const top = dom('div', 'job-card-top');
        const title = dom('div', 'job-card-title', job.title || job.target || job.job_id);
        const status = pill(JOB_STATUS_LABELS[job.status] || job.status, JOB_STATUS_PILL_CLASS[job.status] || 'state-unloaded');
        top.appendChild(title);
        top.appendChild(status);

        const meta = dom('div', 'job-card-meta');
        meta.appendChild(dom('span', '', jobKindLabel(job)));
        const time = dom('span', '', formatShortTime(job.created_at || job.started_at || job.finished_at));
        if (job.started_at && job.finished_at) {
            time.title = `耗时 ${formatDuration(job.started_at, job.finished_at)}`;
        }
        meta.appendChild(time);
        meta.appendChild(dom('span', '', `状态：${JOB_STATUS_LABELS[job.status] || job.status}`));

        const actions = dom('div', 'job-card-actions');
        if (job.status === 'queued' || job.status === 'running') {
            const btn = dom('button', 'btn btn-secondary btn-xs job-cancel-btn', '取消');
            btn.type = 'button';
            btn.addEventListener('click', () => onAction(job.job_id, 'cancel', btn, '取消中…'));
            actions.appendChild(btn);
        } else if (job.status === 'cancelling') {
            actions.appendChild(dom('span', 'btn btn-ghost btn-xs', '取消中…'));
        } else if (job.status === 'failed' || job.status === 'interrupted') {
            const btn = dom('button', 'btn btn-secondary btn-xs job-retry-btn', '重试');
            btn.type = 'button';
            btn.addEventListener('click', () => onAction(job.job_id, 'retry', btn, '重排队…'));
            actions.appendChild(btn);
            const del = dom('button', 'btn btn-ghost btn-xs job-delete-btn', '删除');
            del.type = 'button';
            del.addEventListener('click', () => onDelete(job.job_id, del));
            actions.appendChild(del);
        } else if (job.status === 'done' || job.status === 'cancelled') {
            const del = dom('button', 'btn btn-ghost btn-xs job-delete-btn', '删除');
            del.type = 'button';
            del.addEventListener('click', () => onDelete(job.job_id, del));
            actions.appendChild(del);
        }

        card.appendChild(top);
        card.appendChild(meta);
        if (job.error) card.appendChild(makeJobMessageBox(dom, job.error, 'job-card-error'));
        else if (job.detail) card.appendChild(makeJobMessageBox(dom, job.detail, 'job-card-detail'));
        if (actions.children.length) card.appendChild(actions);
        return card;
    }

    window.BriefsJobsDrawer = {
        jobKindLabel,
        summarizeJobMessage,
        makeJobMessageBox,
        createJobCard,
    };
})();
