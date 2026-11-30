/**
 * /chat 页右侧 PDF 语料库阅读与页码定位面板模块
 */
(function () {
    class _Mixin {
    async jumpToPage(docName, page) {
        console.log('Jump to:', docName, 'page', page);

        // 如果不是当前文档，需要先加载
        if (!this.pdfDoc || this.currentDocName !== docName) {
            await this.loadPdf(docName);
        }

        if (page >= 1 && page <= this.totalPages) {
            this.scrollToPage(parseInt(page));
            document.getElementById('pdf-section').classList.remove('hidden');
            Utils.notify('已跳转到第 ' + page + ' 页', 'info');
        }
    }

    async setupPdfSelector(docList) {
        const selector = document.getElementById('pdf-selector');
        const select = document.getElementById('pdf-select');

        // 清空选项
        select.innerHTML = '<option value="">-- 请选择文档 --</option>';

        // 添加文档选项
        docList.forEach(doc => {
            const option = document.createElement('option');
            option.value = doc;
            option.textContent = doc;
            select.appendChild(option);
        });

        // 显示选择器
        selector.style.display = 'block';

        // 不自动显示PDF区域，等待用户选择文档后再加载
        // document.getElementById('pdf-section').classList.remove('hidden');

        console.log('PDF选择器已设置，文档数:', docList.length);
    }

    async setupPdfSelectorForCross() {
        try {
            // 获取所有已索引的文档
            const result = await API.documents.list();
            const docNames = result.map(doc => doc.doc_name);

            if (docNames.length > 0) {
                await this.setupPdfSelector(docNames);
                // 显示PDF区域，让用户可以选择文档预览
                document.getElementById('pdf-section').classList.remove('hidden');
            } else {
                console.log('没有可用的文档');
            }
        } catch (error) {
            console.error('获取文档列表失败:', error);
        }
    }

    async loadPdf(docName) {
        UIComponents.showLoading('加载PDF...');
        try {
            const pdfUrl = API.pdf.viewUrl(docName);
            const loadingTask = pdfjsLib.getDocument(pdfUrl);
            this.pdfDoc = await loadingTask.promise;
            this.totalPages = this.pdfDoc.numPages;
            this.currentDocName = docName;  // 保存当前显示的文档名

            document.getElementById('page-total').textContent = '/ ' + this.totalPages;
            document.getElementById('page-num').max = this.totalPages;
            document.getElementById('pdf-toolbar').style.display = 'flex';

            // 更新选择器的值
            const select = document.getElementById('pdf-select');
            if (select && select.style.display !== 'none') {
                select.value = docName;
            }

            // 渲染所有页面（支持滚动查看）
            await this.renderAllPdfPages();

            // 设置滚动监听以更新当前页码
            this.setupPdfScrollListener();

            Utils.notify('PDF加载成功: ' + docName, 'success');
        } catch (error) {
            console.error('加载PDF失败:', error);
            Utils.notify('加载PDF失败: ' + error.message, 'error');
        } finally {
            UIComponents.hideLoading();
        }
    }

    async renderAllPdfPages() {
        if (!this.pdfDoc) return;

        const viewer = document.getElementById('pdf-viewer');
        viewer.innerHTML = '<div id="pdf-pages-container"></div>';
        const container = document.getElementById('pdf-pages-container');

        // 重置渲染状态
        this.renderedPages.clear();
        this.renderQueue = [];

        // 创建所有页面的占位符（快速显示结构）
        await this.createPagePlaceholders(container);

        // 初始渲染前几页
        console.log(`初始渲染前 ${this.initialRenderCount} 页...`);
        for (let i = 1; i <= Math.min(this.initialRenderCount, this.totalPages); i++) {
            await this.renderPage(i);
        }

        // 更新缩放级别显示
        document.getElementById('zoom-level').textContent = Math.round(this.scale * 100) + '%';
        
        console.log('PDF加载完成，剩余页面将在滚动时加载');
    }

    async createPagePlaceholders(container) {
        // 获取第一页来计算尺寸
        const size = await PdfViewer.measurePageSize(this.pdfDoc, this.scale);

        // 使用DocumentFragment优化DOM操作
        const fragment = document.createDocumentFragment();

        // 为所有页面创建占位符
        for (let pageNum = 1; pageNum <= this.totalPages; pageNum++) {
            const pageDiv = PdfViewer.createPageElement(pageNum, size, {
                placeholderText: (n) => `第 ${n} 页（滚动时加载）`,
                decoratePage: (pageEl) => {
                    pageEl.style.marginBottom = '20px';
                    pageEl.style.minHeight = size.height + 'px';
                },
                decoratePlaceholder: (placeholder) => {
                    placeholder.style.backgroundColor = '#f0f0f0';
                    placeholder.style.display = 'flex';
                    placeholder.style.alignItems = 'center';
                    placeholder.style.justifyContent = 'center';
                    placeholder.style.color = '#999';
                    placeholder.style.fontSize = '14px';
                    placeholder.style.boxShadow = '0 0 10px rgba(0,0,0,0.1)';
                }
            });
            fragment.appendChild(pageDiv);
        }

        // 一次性添加所有占位符
        container.appendChild(fragment);
    }

    async renderPage(pageNum) {
        // 渲染细节（已渲染标记、画质因子、canvas 替换占位符、失败回滚）在
        // pdf-viewer.js 的 PdfViewer.renderPage 里，与结构编辑器共用一份。
        await PdfViewer.renderPage({
            pdfDoc: this.pdfDoc,
            pageNum,
            pageDiv: document.getElementById('pdf-page-' + pageNum),
            scale: this.scale,
            devicePixelRatio: this.devicePixelRatio,
            renderedPages: this.renderedPages,
            decorateCanvas: (canvas) => {
                canvas.style.boxShadow = '0 0 10px rgba(0,0,0,0.5)';
                canvas.style.display = 'block';
            }
        });
    }

    getVisiblePages() {
        const viewer = document.getElementById('pdf-viewer');
        if (!viewer) return [];

        // 检查页面是否在可见区域内（包含缓冲区）
        return PdfViewer.collectVisiblePageNumbers(
            viewer,
            Array.from(viewer.querySelectorAll('.pdf-page')),
            1000
        );
    }

    async renderVisiblePages() {
        if (this.isRendering) return;
        this.isRendering = true;

        try {
            const visiblePages = this.getVisiblePages();
            
            // 渲染可见页面及其缓冲区
            for (const pageNum of visiblePages) {
                if (!this.renderedPages.has(pageNum)) {
                    await this.renderPage(pageNum);
                }
            }
        } finally {
            this.isRendering = false;
        }
    }

    setupPdfScrollListener() {
        const viewer = document.getElementById('pdf-viewer');
        if (!viewer) return;

        // 使用防抖优化滚动性能
        let scrollTimeout;
        viewer.addEventListener('scroll', () => {
            const pages = viewer.querySelectorAll('.pdf-page');
            let currentPage = 1;

            // 找到当前可见的页面
            for (let i = 0; i < pages.length; i++) {
                const page = pages[i];
                const rect = page.getBoundingClientRect();
                const viewerRect = viewer.getBoundingClientRect();

                if (rect.top <= viewerRect.top + viewerRect.height / 2 && rect.bottom >= viewerRect.top) {
                    currentPage = i + 1;
                    break;
                }
            }

            this.currentPage = currentPage;
            document.getElementById('page-num').value = currentPage;

            // 懒加载：滚动时渲染可见页面
            clearTimeout(scrollTimeout);
            scrollTimeout = setTimeout(() => {
                this.renderVisiblePages();
            }, 100);  // 100ms防抖
        });

        // 初始触发一次，加载当前可见页面
        setTimeout(() => this.renderVisiblePages(), 200);
    }

    scrollToPage(pageNum) {
        PdfViewer.scrollToPage(pageNum);
    }

    changePage(delta) {
        const newPage = this.currentPage + delta;
        if (newPage >= 1 && newPage <= this.totalPages) {
            this.scrollToPage(newPage);
        }
    }

    async zoom(factor) {
        this.scale *= factor;
        // 重新渲染（懒加载模式）
        await this.renderAllPdfPages();
        // 重新设置滚动监听
        this.setupPdfScrollListener();
        // 滚动到当前页面
        this.scrollToPage(this.currentPage);
    }

    }
    const descriptors = Object.getOwnPropertyDescriptors(_Mixin.prototype);
    delete descriptors.constructor;
    window.ChatPdfPanelMixin = descriptors;
})();
