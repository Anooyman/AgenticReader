/**
 * /chat 页工具/文档芯片、记忆作用域选择器与论文按需下载入库模块
 */
(function () {
    class _Mixin {
    // ==================== 工具/文档选择器方法 ====================

    /**
     * 更新芯片栏显示
     */
    updateChipsBar() {
        const chipsBar = document.getElementById('chips-bar');
        const container = document.getElementById('chips-container');
        if (!chipsBar || !container) return;

        container.innerHTML = '';
        let hasChips = false;

        // 文档芯片
        if (this.enabledTools.includes('retrieve_documents') && this.selectedDocs) {
            this.selectedDocs.forEach(doc => {
                const chip = document.createElement('span');
                chip.className = 'chip';
                chip.innerHTML = `📄 ${doc} <span class="chip-remove" data-doc="${doc}">✕</span>`;
                chip.querySelector('.chip-remove').addEventListener('click', (e) => {
                    this.removeDoc(e.target.dataset.doc);
                });
                container.appendChild(chip);
                hasChips = true;
            });
        } else if (this.enabledTools.includes('retrieve_documents') && !this.selectedDocs) {
            // 全局检索模式
            const chip = document.createElement('span');
            chip.className = 'chip';
            chip.innerHTML = `📚 全部文档 <span class="chip-remove" data-action="remove-all-docs">✕</span>`;
            chip.querySelector('.chip-remove').addEventListener('click', () => {
                this.enabledTools = this.enabledTools.filter(t => t !== 'retrieve_documents');
                this.selectedDocs = null;
                this.updateChipsBar();
                document.getElementById('btn-attach-doc').classList.remove('active');
            });
            container.appendChild(chip);
            hasChips = true;
        }

        // 记忆范围芯片（仅当显式设置过非缺省子集时显示；✕ 恢复缺省）
        if (this.memoryNamespaces && this.memoryNamespaces.length > 0) {
            const chip = document.createElement('span');
            chip.className = 'chip chip-memory';
            chip.innerHTML = `🧠 记忆: ${this.memoryNamespaces.join(' + ')} <span class="chip-remove" data-action="reset-memory-scope">✕</span>`;
            chip.querySelector('.chip-remove').addEventListener('click', () => {
                this.applyMemoryScope(null);
            });
            container.appendChild(chip);
            hasChips = true;
        }

        // 网络搜索芯片
        if (this.enabledTools.includes('search_web')) {
            const chip = document.createElement('span');
            chip.className = 'chip chip-search';
            chip.innerHTML = `🌐 网络搜索 <span class="chip-remove" data-action="remove-search">✕</span>`;
            chip.querySelector('.chip-remove').addEventListener('click', () => {
                this.enabledTools = this.enabledTools.filter(t => t !== 'search_web');
                this.updateChipsBar();
                document.getElementById('btn-web-search').classList.remove('active');
            });
            container.appendChild(chip);
            hasChips = true;
        }

        chipsBar.style.display = hasChips ? 'block' : 'none';
    }

    /**
     * 移除某个文档
     */
    removeDoc(docName) {
        if (!this.selectedDocs) return;
        this.selectedDocs = this.selectedDocs.filter(d => d !== docName);
        if (this.selectedDocs.length === 0) {
            this.selectedDocs = null;
            this.enabledTools = this.enabledTools.filter(t => t !== 'retrieve_documents');
            document.getElementById('btn-attach-doc').classList.remove('active');
            document.getElementById('pdf-section').classList.add('hidden');
        }
        this.updateChipsBar();
    }

    /**
     * 切换文档选择器弹窗
     */
    async toggleDocPicker() {
        const modal = document.getElementById('doc-picker-modal');
        if (modal.style.display === 'none' || !modal.style.display) {
            await this.showDocPicker();
        } else {
            this.hideDocPicker();
        }
    }

    /**
     * 显示文档选择器
     */
    async showDocPicker() {
        const modal = document.getElementById('doc-picker-modal');
        const list = document.getElementById('doc-picker-list');
        const selectAll = document.getElementById('doc-select-all');

        modal.style.display = 'block';
        list.innerHTML = '<div class="doc-picker-loading">加载中...</div>';

        try {
            // 获取已索引文档列表
            const result = await API.documents.list();
            const docs = result.documents || result || [];

            if (docs.length === 0) {
                list.innerHTML = '<div class="doc-picker-loading">暂无已索引文档</div>';
                return;
            }

            list.innerHTML = '';
            docs.forEach(doc => {
                const docName = doc.doc_name || doc.name || doc;
                const isChecked = this.selectedDocs && this.selectedDocs.includes(docName);
                const div = document.createElement('div');
                div.className = 'doc-picker-option';
                div.innerHTML = `<label><input type="checkbox" value="${docName}" ${isChecked ? 'checked' : ''}> ${docName}</label>`;
                list.appendChild(div);
            });

            // 设置"全选"状态
            selectAll.checked = this.enabledTools.includes('retrieve_documents') && !this.selectedDocs;
            if (selectAll.checked) {
                list.querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.disabled = true; });
            }
        } catch (error) {
            console.error('获取文档列表失败:', error);
            list.innerHTML = '<div class="doc-picker-loading">加载失败</div>';
        }
    }

    hideDocPicker() {
        document.getElementById('doc-picker-modal').style.display = 'none';
    }

    /**
     * 确认文档选择
     */
    confirmDocSelection() {
        const selectAll = document.getElementById('doc-select-all');

        if (selectAll.checked) {
            // 全部文档模式
            if (!this.enabledTools.includes('retrieve_documents')) {
                this.enabledTools.push('retrieve_documents');
            }
            this.selectedDocs = null;
        } else {
            // 选择特定文档
            const checkboxes = document.querySelectorAll('#doc-picker-list input[type="checkbox"]:checked');
            const selected = Array.from(checkboxes).map(cb => cb.value);

            if (selected.length > 0) {
                if (!this.enabledTools.includes('retrieve_documents')) {
                    this.enabledTools.push('retrieve_documents');
                }
                this.selectedDocs = selected;
            } else {
                // 没选任何文档 → 移除 retrieve_documents
                this.enabledTools = this.enabledTools.filter(t => t !== 'retrieve_documents');
                this.selectedDocs = null;
            }
        }

        this.hideDocPicker();
        this.updateChipsBar();

        // 更新按钮状态
        const btn = document.getElementById('btn-attach-doc');
        if (this.enabledTools.includes('retrieve_documents')) {
            btn.classList.add('active');
        } else {
            btn.classList.remove('active');
        }

        // 选了 PDF → 展开 PDF 预览面板并加载
        const pdfSection = document.getElementById('pdf-section');
        if (this.selectedDocs && this.selectedDocs.length > 0) {
            pdfSection.classList.remove('hidden');
            if (this.selectedDocs.length === 1) {
                this.loadPdf(this.selectedDocs[0]).catch(err => console.error('PDF加载失败:', err));
            } else {
                this.setupPdfSelector(this.selectedDocs).catch(err => console.error('PDF选择器失败:', err));
            }
        } else {
            pdfSection.classList.add('hidden');
        }
    }

    /**
     * 切换网络搜索
     */
    toggleWebSearch() {
        const btn = document.getElementById('btn-web-search');
        if (this.enabledTools.includes('search_web')) {
            this.enabledTools = this.enabledTools.filter(t => t !== 'search_web');
            btn.classList.remove('active');
        } else {
            this.enabledTools.push('search_web');
            btn.classList.add('active');
        }
        this.updateChipsBar();
    }

    // ==================== 记忆检索范围（会话级，D-B 缺省=白名单） ====================

    // 缺省作用域的展示视图，与 src/memory/gateway 的 DEFAULT_SEARCH_NAMESPACES
    // 逐字同源；gateway 侧新增/改名缺省项时这里要跟着对点。
    static get DEFAULT_MEMORY_SCOPES() {
        return ['ai-research', 'webapp-chat'];
    }

    /**
     * 从会话文件恢复 memory_namespaces（旧 session 缺该键 → null = 缺省，
     * 与 session_manager/chat_service 的向后兼容口径一致）。
     */
    async loadMemoryScope() {
        if (!this.sessionId) return;
        try {
            const session = await API.sessions.get(this.sessionId);
            const ns = (session && Array.isArray(session.memory_namespaces))
                ? session.memory_namespaces : null;
            this.memoryNamespaces = this.normalizeMemoryScope(ns);
        } catch (err) {
            console.warn('读取会话记忆范围失败:', err);
        }
        this.syncMemoryScopeUi();
    }

    /**
     * 与缺省两项完全一致的显式列表归一化成 null——不存、不占芯片位，
     * 保证"看起来是缺省"的状态在前后端口径都是 null。
     */
    normalizeMemoryScope(list) {
        if (!Array.isArray(list) || list.length === 0) return null;
        const sorted = [...list].sort();
        const def = [...ChatApp.DEFAULT_MEMORY_SCOPES].sort();
        if (sorted.length === def.length && sorted.every((v, i) => v === def[i])) {
            return null;
        }
        return sorted;
    }

    toggleMemoryScope() {
        const modal = document.getElementById('memory-scope-modal');
        if (!modal) return;
        if (modal.style.display === 'block') {
            this.hideMemoryScope();
        } else {
            this.syncMemoryScopeUi();
            modal.style.display = 'block';
        }
    }

    hideMemoryScope() {
        const modal = document.getElementById('memory-scope-modal');
        if (modal) modal.style.display = 'none';
    }

    async onMemoryScopeCheckChanged() {
        const checked = Array.from(
            document.querySelectorAll('.memory-scope-cb:checked')).map(cb => cb.value);
        await this.applyMemoryScope(checked);
    }

    /**
     * 落盘记忆范围。null/与缺省等值 → 恢复缺省（PATCH 显式 null）；
     * 空勾选也走缺省（空作用域服务端本就拒绝）。失败时回滚 UI，
     * 靠 api.js 的 errorText + toast 提示。
     */
    async applyMemoryScope(list) {
        const normalized = this.normalizeMemoryScope(list);
        const prev = this.memoryNamespaces;
        this.memoryNamespaces = normalized;
        this.syncMemoryScopeUi();
        if (!this.sessionId) {
            console.warn('会话尚未初始化，记忆范围未持久化');
            return;
        }
        try {
            await API.sessions.setMemoryScope(this.sessionId, normalized);
        } catch (err) {
            this.memoryNamespaces = prev;
            this.syncMemoryScopeUi();
            if (window.UIFeedback) {
                UIFeedback.toast('记忆范围保存失败', { type: 'error', duration: 4000 });
            }
            console.error('记忆范围保存失败:', err);
        }
    }

    /** 把浮层勾选态和按钮亮暗同步到 memoryNamespaces。 */
    syncMemoryScopeUi() {
        const effective = this.memoryNamespaces || ChatApp.DEFAULT_MEMORY_SCOPES;
        document.querySelectorAll('.memory-scope-cb').forEach(cb => {
            cb.checked = effective.includes(cb.value);
        });
        const btn = document.getElementById('btn-memory-scope');
        if (btn) btn.classList.toggle('active', !!this.memoryNamespaces);
        this.updateChipsBar();
    }

    // ==================== 论文按需"下载入库"（用户点选，绝不自动） ====================

    /**
     * 回复气泡里的 arxiv/pdf 外链旁挂「⬇ 下载入库」按钮。
     * 判据与 /briefs 卡片侧同源：arxiv.org 或 .pdf 结尾的 http(s) 链接；
     * 页内引用锚点（📄 p.N）不是外链，天然不受影响。每个 <a> 只挂一次
     * （dataset 防重入），点击才触发 PaperIngest——不点零动作。
     */
    attachPaperDownloadButtons(bubble) {
        if (!window.PaperIngest) return;
        const PDF_LINK_RE = /(arxiv\.org|\.pdf([?#]|$))/i;
        bubble.querySelectorAll('a[href]').forEach((a) => {
            const href = a.getAttribute('href');
            if (!href || !/^https?:\/\//i.test(href) || !PDF_LINK_RE.test(href)) return;
            if (a.dataset.paperIngest) return;
            a.dataset.paperIngest = '1';
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'paper-ingest-btn';
            btn.textContent = '⬇ 下载入库';
            btn.title = '下载到 data/pdf 并索引，完成后可直接深读（只下这一篇）';
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                this.ingestPaperLink(btn, href);
            });
            a.insertAdjacentElement('afterend', btn);
        });
    }

    /** 走共享原语 PaperIngest（fetch-pdf + 索引轮询），把状态画到按钮上。 */
    ingestPaperLink(btn, url) {
        btn.disabled = true;
        const render = (s) => {
            if (s.phase === 'downloading') {
                btn.textContent = '下载中…';
            } else if (s.phase === 'indexing') {
                btn.textContent = s.status === 'exists' ? '已在 PDF 库，检查索引…' : '已下载，索引中…';
            } else if (s.phase === 'indexed') {
                btn.textContent = '✅ 已入库';
                btn.classList.add('ok');
                if (!btn.dataset.deepLink && s.docName) {
                    btn.dataset.deepLink = '1';
                    const link = document.createElement('a');
                    link.href = '/chat?doc=' + encodeURIComponent(s.docName);
                    link.target = '_blank';
                    link.rel = 'noopener';
                    link.className = 'paper-deep-read-link';
                    link.textContent = '📖 深读 ↗';
                    btn.after(link);
                }
            } else if (s.phase === 'timeout') {
                btn.textContent = '继续检查索引';
                btn.disabled = false;
            } else if (s.phase === 'failed') {
                btn.textContent = '⬇ 下载失败，重试';
                btn.disabled = false;
                if (window.UIFeedback) {
                    UIFeedback.toast('下载入库失败：' + (s.error || ''), { type: 'error', duration: 5000 });
                }
            }
        };
        window.PaperIngest.start(url, render);
    }

    /**
     * 回复气泡底部"提及论文"条：每个检索命中一行、每行一个独立可选按钮
     * （点才下载，不点零动作）——覆盖"模型正文只写论文名、不给链接"的
     * 情形，这正是"我提到了这篇，想直接点下载"的主场景。
     * 行动面：带 url → ⬇下载入库；ai_research 的 doc_name → 📖深读；
     * 两者都没有的命中不显示（不放点不动的假按钮占空间）。
     */
    renderPaperMentions(bubble, hits) {
        const items = [];
        const seen = new Set();
        for (const h of hits) {
            if (!h) continue;
            const key = h.url || h.doc_name || h.source_id || '';
            if (!key || seen.has(key)) continue;
            if (!h.url && !h.doc_name) continue;
            seen.add(key);
            items.push(h);
            if (items.length >= 8) break;
        }
        if (!items.length) return;
        const wrap = document.createElement('div');
        wrap.className = 'paper-mentions';
        const title = document.createElement('div');
        title.className = 'paper-mentions-title';
        title.textContent = `📄 提及论文 ${items.length} 篇（点谁下谁，不点不下载）`;
        wrap.appendChild(title);
        for (const h of items) {
            const row = document.createElement('div');
            row.className = 'paper-mention-item';
            const label = document.createElement('span');
            label.className = 'paper-mention-label';
            const abstract = (h.abstract || '').replace(/\s+/g, ' ').trim();
            label.textContent = abstract ? abstract.slice(0, 90) : (h.source_id || h.doc_name || '');
            if (abstract.length > 90) label.title = abstract;
            row.appendChild(label);
            if (h.url && window.PaperIngest) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'paper-ingest-btn';
                btn.textContent = '⬇ 下载入库';
                btn.title = '只下载并索引这篇论文的 PDF';
                btn.addEventListener('click', (e) => {
                    e.preventDefault();
                    this.ingestPaperLink(btn, h.url);
                });
                row.appendChild(btn);
            } else if (h.doc_name) {
                const link = document.createElement('a');
                link.href = '/chat?doc=' + encodeURIComponent(h.doc_name);
                link.target = '_blank';
                link.rel = 'noopener';
                link.className = 'paper-deep-read-link';
                link.textContent = '📖 深读 ↗';
                row.appendChild(link);
            }
            wrap.appendChild(row);
        }
        bubble.appendChild(wrap);
    }

    }
    const descriptors = Object.getOwnPropertyDescriptors(_Mixin.prototype);
    delete descriptors.constructor;
    window.ChatScopeToolsMixin = descriptors;
})();
