/**
 * /data 页待索引 PDF 语料库队列与源文件清理模块
 */
(function () {
    class _Mixin {
    // ==================== Pending PDFs Management ====================

    async loadPendingPdfs() {
        try {
            this.pendingPdfs = await API.data.pendingPdfs();
            this.renderPendingPdfs();
            this.renderOverview(); // Update counts
        } catch (error) {
            console.error('Error loading pending PDFs:', error);
            this.pendingPdfs = [];
        }
    }

    renderPendingPdfs() {
        const section = document.getElementById('pending-section');
        const countText = document.getElementById('pending-count-text');
        const pendingList = document.getElementById('pending-list');
        const emptyState = document.getElementById('pending-empty');

        const count = this.pendingPdfs.length;
        countText.textContent = `${count} 个文件待索引`;

        if (count > 0) {
            section.style.display = 'block';
            emptyState.style.display = 'none';
            pendingList.style.display = 'grid';

            pendingList.innerHTML = this.pendingPdfs.map(pdf => `
                <div class="pending-pdf-item" style="background: var(--bg-secondary); padding: 1rem; border-radius: 0.5rem; display: flex; justify-content: space-between; align-items: center; position: relative;">
                    <input type="checkbox" class="pending-checkbox" data-filename="${pdf.filename}" style="position: absolute; top: 1rem; left: 1rem; width: 18px; height: 18px; cursor: pointer;">
                    <div style="flex: 1; margin-left: 2rem;">
                        <div style="font-weight: 600; margin-bottom: 0.25rem;">📄 ${pdf.filename}</div>
                        <div style="font-size: 0.875rem; color: var(--text-muted);">
                            ${pdf.size_mb.toFixed(2)} MB | ${new Date(pdf.created_at).toLocaleDateString('zh-CN')}
                        </div>
                    </div>
                    <button class="btn btn-primary" onclick="dataManager.indexPdf('${pdf.filename}')" style="margin-left: 1rem;">
                        🔄 索引
                    </button>
                    <button class="btn btn-danger" onclick="dataManager.confirmDeletePendingPdf('${pdf.filename}')" style="margin-left: 0.5rem;" title="删除本地 PDF 源文件">
                        🗑️
                    </button>
                </div>
            `).join('');

            // Add event listeners for checkboxes
            document.querySelectorAll('.pending-checkbox').forEach(checkbox => {
                checkbox.addEventListener('change', () => this.updatePendingSelectionUI());
            });
        } else if (this.overview && this.overview.total_documents > 0) {
            // 有已索引文档但没有待索引的
            section.style.display = 'none';
        } else {
            // 完全没有文档
            section.style.display = 'none';
        }
    }

    togglePendingSection() {
        const content = document.getElementById('pending-content');
        const icon = document.getElementById('pending-toggle-icon');

        if (content.style.display === 'none') {
            content.style.display = 'block';
            icon.style.transform = 'rotate(180deg)';
        } else {
            content.style.display = 'none';
            icon.style.transform = 'rotate(0deg)';
        }
    }

    async indexPdf(filename) {
        if (!await (window.I18N ? I18N.confirm(`确定要索引 "${filename}" 吗？\n\n索引将在后台进行，完成后会通知您。`, '确认索引') : Promise.resolve(confirm(`确定要索引 "${filename}" 吗？\n\n索引将在后台进行，完成后会通知您。`)))) {
            return;
        }

        try {
            const result = await API.data.indexDocument(filename, 'Index failed');

            if (result.status === 'started') {
                // 添加到活跃任务
                this.activeTasks.set(result.task_id, {
                    filename: filename,
                    taskId: result.task_id,
                    startTime: Date.now()
                });

                // 开始轮询
                this.startTaskPolling();

                this.showSuccess(`✅ ${filename} 开始索引（后台运行）...`);
            }
        } catch (error) {
            console.error('Error indexing PDF:', error);
            this.showError(`索引失败: ${error.message}`);
        }
    }

    startTaskPolling() {
        // 如果已经在轮询，不重复启动
        if (this.taskCheckInterval) return;

        console.log('📊 开始轮询后台任务状态...');

        this.taskCheckInterval = setInterval(() => {
            this.checkActiveTasks();
        }, 3000); // 每3秒检查一次
    }

    async checkActiveTasks() {
        if (this.activeTasks.size === 0) {
            // 没有活跃任务，停止轮询
            if (this.taskCheckInterval) {
                clearInterval(this.taskCheckInterval);
                this.taskCheckInterval = null;
                console.log('📊 所有任务完成，停止轮询');
            }
            return;
        }

        for (const [taskId, taskInfo] of this.activeTasks) {
            try {
                const response = await API.data.task(taskId, { raw: true });
                if (!response.ok) continue;

                const task = await response.json();

                if (task.status === 'completed') {
                    // 任务成功完成
                    if (!this.completedTasks.has(taskId)) {
                        this.showSuccess(`✅ ${taskInfo.filename} 索引完成！`, 5000);
                        this.completedTasks.add(taskId);

                        // 刷新数据（只刷新一次）
                        await this.loadAllData();

                        // 更新pending badge
                        if (typeof updatePendingBadge === 'function') {
                            updatePendingBadge();
                        }
                    }

                    this.activeTasks.delete(taskId);

                } else if (task.status === 'failed') {
                    // 任务失败
                    if (!this.completedTasks.has(taskId)) {
                        this.showError(`❌ ${taskInfo.filename} 索引失败: ${task.error || '未知错误'}`, 7000);
                        this.completedTasks.add(taskId);
                    }

                    this.activeTasks.delete(taskId);
                }
            } catch (error) {
                console.error('检查任务状态失败:', error);
            }
        }
    }

    updatePendingSelectionUI() {
        const checkboxes = document.querySelectorAll('.pending-checkbox:checked');
        const count = checkboxes.length;

        // Update button visibility and count
        const batchIndexBtn = document.getElementById('pending-batch-index-btn');
        const countSpan = document.getElementById('pending-selected-count');
        const batchDeleteBtn = document.getElementById('pending-batch-delete-btn');
        const deleteCountSpan = document.getElementById('pending-delete-count');

        if (batchIndexBtn && countSpan) {
            if (count > 0) {
                batchIndexBtn.style.display = 'inline-block';
                countSpan.textContent = count;
            } else {
                batchIndexBtn.style.display = 'none';
            }
        }

        if (batchDeleteBtn && deleteCountSpan) {
            if (count > 0) {
                batchDeleteBtn.style.display = 'inline-block';
                deleteCountSpan.textContent = count;
            } else {
                batchDeleteBtn.style.display = 'none';
            }
        }

        // Update item styling
        document.querySelectorAll('.pending-pdf-item').forEach(item => {
            const checkbox = item.querySelector('.pending-checkbox');
            if (checkbox && checkbox.checked) {
                item.style.background = 'rgba(0, 123, 255, 0.1)';
                item.style.border = '2px solid var(--primary-color)';
            } else {
                item.style.background = 'var(--bg-secondary)';
                item.style.border = 'none';
            }
        });
    }

    togglePendingSelectAll() {
        const checkboxes = document.querySelectorAll('.pending-checkbox');
        const allChecked = Array.from(checkboxes).every(cb => cb.checked);

        checkboxes.forEach(cb => {
            cb.checked = !allChecked;
        });

        this.updatePendingSelectionUI();

        // Update button text
        const selectAllText = document.getElementById('pending-select-all-text');
        if (selectAllText) {
            selectAllText.textContent = allChecked ? '☑️ 全选' : '⬜ 取消全选';
        }
    }

    async batchIndexPdfs() {
        const checkboxes = document.querySelectorAll('.pending-checkbox:checked');
        const filenames = Array.from(checkboxes).map(cb => cb.dataset.filename);

        if (filenames.length === 0) {
            this.showError('请先选择要索引的PDF文件');
            return;
        }

        if (!await (window.I18N ? I18N.confirm(`确定要批量索引 ${filenames.length} 个PDF文件吗？\n\n所有文件将在后台索引，完成后会通知您。`, '确认批量索引') : Promise.resolve(confirm(`确定要批量索引 ${filenames.length} 个PDF文件吗？\n\n所有文件将在后台索引，完成后会通知您。`)))) {
            return;
        }

        this.showSuccess(`正在启动 ${filenames.length} 个索引任务...`);

        let startedCount = 0;
        let failedCount = 0;

        for (const filename of filenames) {
            try {
                const result = await API.data.indexDocument(filename, 'Start failed');

                if (result.status === 'started') {
                    // 添加到活跃任务
                    this.activeTasks.set(result.task_id, {
                        filename: filename,
                        taskId: result.task_id,
                        startTime: Date.now()
                    });
                    startedCount++;
                } else {
                    failedCount++;
                }
            } catch (error) {
                console.error(`Error starting index for ${filename}:`, error);
                failedCount++;
            }
        }

        // 开始轮询
        if (startedCount > 0) {
            this.startTaskPolling();
            this.showSuccess(`✅ ${startedCount} 个索引任务已启动（后台运行）`);
        }

        if (failedCount > 0) {
            this.showError(`❌ ${failedCount} 个任务启动失败`);
        }

        // Reset selection UI
        const selectAllText = document.getElementById('pending-select-all-text');
        if (selectAllText) {
            selectAllText.textContent = '☑️ 全选';
        }
        this.updatePendingSelectionUI();

        // 刷新待索引列表
        await this.loadPendingPdfs();
    }

    // ==================== Pending PDF Source File Deletion ====================

    confirmDeletePendingPdf(filename) {
        const pdf = this.pendingPdfs.find(p => p.filename === filename);
        const sizeText = pdf ? `（${pdf.size_mb.toFixed(2)} MB）` : '';

        const modal = document.getElementById('delete-modal');
        document.getElementById('modal-title').textContent = '删除 PDF 源文件';
        document.getElementById('modal-message').innerHTML = `
            <p>确定要删除 <strong>${filename}</strong>${sizeText} 吗？</p>
            <p style="color: var(--text-muted); font-size: 0.875rem;">
                该文件尚未索引，删除后无法再对此文件进行索引。
            </p>
            <p style="color: #dc3545; font-weight: 600;">此操作不可恢复！</p>
        `;

        const confirmBtn = document.getElementById('confirm-delete-btn');
        confirmBtn.onclick = () => {
            this.closeModal();
            this.deletePdfSourceFiles([filename]);
        };

        modal.style.display = 'flex';
    }

    confirmDeletePendingPdfs() {
        const checkboxes = document.querySelectorAll('.pending-checkbox:checked');
        const filenames = Array.from(checkboxes).map(cb => cb.dataset.filename);

        if (filenames.length === 0) {
            this.showError('请先选择要删除的PDF文件');
            return;
        }

        const modal = document.getElementById('delete-modal');
        document.getElementById('modal-title').textContent = '批量删除 PDF 源文件';
        document.getElementById('modal-message').innerHTML = `
            <p>确定要删除选中的 <strong>${filenames.length}</strong> 个 PDF 源文件吗？</p>
            <div style="max-height: 10rem; overflow-y: auto; margin: 0.75rem 0; padding: 0.5rem 0.75rem; background: var(--bg-secondary); border-radius: 0.4rem; font-size: 0.8125rem;">
                ${filenames.map(f => `<div>📄 ${f}</div>`).join('')}
            </div>
            <p style="color: var(--text-muted); font-size: 0.875rem;">
                这些文件尚未索引，删除后无法再对它们进行索引。
            </p>
            <p style="color: #dc3545; font-weight: 600;">此操作不可恢复！</p>
        `;

        const confirmBtn = document.getElementById('confirm-delete-btn');
        confirmBtn.onclick = () => {
            this.closeModal();
            this.deletePdfSourceFiles(filenames);
        };

        modal.style.display = 'flex';
    }

    async deletePdfSourceFiles(filenames) {
        try {
            const response = await API.data.deletePdfSources(filenames);

            const result = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(result.detail || 'Failed to delete PDF source files');
            }

            if (result.count > 0) {
                this.showSuccess(`已删除 ${result.count} 个 PDF 文件，释放 ${result.freed_mb.toFixed(2)} MB 空间`);
            }

            (result.failed || []).forEach(msg => this.showError(msg));

            await this.loadAllData();

            const selectAllText = document.getElementById('pending-select-all-text');
            if (selectAllText) {
                selectAllText.textContent = '☑️ 全选';
            }
            this.updatePendingSelectionUI();
        } catch (error) {
            console.error('Error deleting PDF source files:', error);
            this.showError('删除失败: ' + error.message);
        }
    }

    }
    const descriptors = Object.getOwnPropertyDescriptors(_Mixin.prototype);
    delete descriptors.constructor;
    window.DataManagerPendingMixin = descriptors;
})();
