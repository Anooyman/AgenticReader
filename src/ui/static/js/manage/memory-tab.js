/**
 * /data 页长期记忆（对话与简报记忆库）Tab 模块
 */
(function () {
    class _Mixin {
    // ==================== Memory Tab ====================
    // 原 memory.html/memory.js 内容迁移到这里，作为数据管理页的第三个 tab
    // （不再是独立页面），沿用 dataManager 的 escapeHtml 等既有方法。

    async loadMemoryOverview() {
        try {
            this.memoryOverview = await API.memory.overview();
            this.renderMemoryOverview();
        } catch (error) {
            console.error('Error loading memory overview:', error);
        }
    }

    renderMemoryOverview() {
        const overview = this.memoryOverview;
        if (!overview) return;

        const statsEl = document.getElementById('memory-overview-stats');
        statsEl.innerHTML = `
            <div class="overview-card"><h3>总记忆条数</h3><div class="value">${overview.total}</div></div>
            <div class="overview-card"><h3>Namespace 数</h3><div class="value">${overview.total_namespaces}</div></div>
        `;

        const namespaceTabs = document.getElementById('memory-namespace-tabs');
        namespaceTabs.innerHTML = overview.namespaces.map((ns) =>
            `<button data-ns="${this.escapeHtml(ns.namespace)}">${this.escapeHtml(ns.namespace)} (${ns.total})</button>`
        ).join('');
        namespaceTabs.querySelectorAll('button').forEach((btn) => {
            btn.addEventListener('click', () => this.selectMemoryNamespace(btn.dataset.ns));
        });

        const searchNamespace = document.getElementById('memory-search-namespace');
        searchNamespace.innerHTML = '<option value="">全部 namespace</option>' +
            overview.namespaces.map((ns) => `<option value="${this.escapeHtml(ns.namespace)}">${this.escapeHtml(ns.namespace)}</option>`).join('');

        if (overview.namespaces.length && !this.currentMemoryNamespace) {
            this.selectMemoryNamespace(overview.namespaces[0].namespace);
        }
    }

    async selectMemoryNamespace(ns) {
        this.currentMemoryNamespace = ns;
        document.querySelectorAll('#memory-namespace-tabs button').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.ns === ns);
        });
        const data = await API.memory.namespace(ns, { checkOk: false });
        const groupsEl = document.getElementById('memory-groups');
        groupsEl.innerHTML = data.groups.length
            ? data.groups.map((g) => this.renderMemoryGroup(g)).join('')
            : '<p class="empty-hint" style="color: var(--text-muted); padding: 1rem;">此 namespace 暂无记忆</p>';
    }

    renderMemoryGroup(group) {
        const items = group.items.map((item) => `
            <div class="memory-item" data-id="${this.escapeHtml(item.id)}">
                <div>${item.is_summary ? '<b>[整篇摘要]</b> ' : ''}${this.escapeHtml(item.abstract)}</div>
                <div class="keywords">${(item.keywords || []).map((k) => `<span>${this.escapeHtml(k)}</span>`).join('')}</div>
                <button class="danger" onclick="dataManager.deleteMemoryItem('${this.escapeHtml(item.id)}')">删除这条</button>
            </div>
        `).join('');

        return `
            <div class="memory-group">
                <div class="group-header">
                    <div><b>${this.escapeHtml(group.source_type)}</b> · ${group.count} 条</div>
                    <div class="group-header-right">
                        <div class="source-id">${this.escapeHtml(group.source_id)}</div>
                        <button class="group-delete-btn" onclick="dataManager.deleteMemorySource('${this.escapeHtml(group.namespace)}', '${this.escapeHtml(group.source_id)}')">删除整组</button>
                    </div>
                </div>
                <p>${this.escapeHtml(group.representative_abstract)}</p>
                <details>
                    <summary>展开全部 ${group.count} 条</summary>
                    ${items}
                </details>
            </div>`;
    }

    async deleteMemoryItem(memoryId) {
        if (!await (window.I18N ? I18N.confirm('删除这一条记忆？', '确认操作') : Promise.resolve(confirm('删除这一条记忆？')))) return;
        await API.memory.deleteItem(memoryId, { checkOk: false, parse: 'none' });
        if (this.currentMemoryNamespace) this.selectMemoryNamespace(this.currentMemoryNamespace);
        this.loadMemoryOverview();
    }

    async deleteMemorySource(namespace, sourceId) {
        if (!await (window.I18N ? I18N.confirm(`删除来源 "${sourceId}" 的全部记忆？此操作不可撤销。`, '确认操作') : Promise.resolve(confirm(`删除来源 "${sourceId}" 的全部记忆？此操作不可撤销。`)))) return;
        await API.memory.deleteSource(namespace, sourceId, { checkOk: false, parse: 'none' });
        if (this.currentMemoryNamespace) this.selectMemoryNamespace(this.currentMemoryNamespace);
        this.loadMemoryOverview();
    }

    async clearMemoryNamespace() {
        const ns = this.currentMemoryNamespace;
        if (!ns) return;
        if (!await (window.I18N ? I18N.confirm(`清空 namespace "${ns}" 下的全部记忆？此操作不可撤销。`, '确认操作') : Promise.resolve(confirm(`清空 namespace "${ns}" 下的全部记忆？此操作不可撤销。`)))) return;
        await API.memory.deleteNamespace(ns, { checkOk: false, parse: 'none' });
        this.selectMemoryNamespace(ns);
        this.loadMemoryOverview();
    }

    async searchMemory() {
        const query = document.getElementById('memory-search-query').value.trim();
        if (!query) return;
        const namespace = document.getElementById('memory-search-namespace').value || null;
        const resultEl = document.getElementById('memory-search-result');
        resultEl.style.display = 'block';
        resultEl.textContent = '检索中...';
        const data = await API.memory.search(query, namespace, { checkOk: false });
        resultEl.textContent = data.answer || '(无结果)';
    }

    }
    const descriptors = Object.getOwnPropertyDescriptors(_Mixin.prototype);
    delete descriptors.constructor;
    window.DataManagerMemoryMixin = descriptors;
})();
