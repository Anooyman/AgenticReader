"""PDF 文档索引后台任务服务（写入本地 PDF 语料库 data/vector_db/，与对话/简报记忆库严格隔离）"""

import logging
import traceback
from pathlib import Path
from typing import Optional

from ..config import PDF_DIR
from src.config.settings import resolve_provider
from src.utils.path_guard import normalize_doc_name

logger = logging.getLogger(__name__)


async def run_index_document_task(
    doc_name: str,
    provider: Optional[str],
    pdf_preset: str = "high",
    pdf_dir: Optional[Path] = None,
) -> None:
    """执行单篇 PDF 文档解析、分块与本地 FAISS 向量索引构建。"""
    try:
        logger.info("📄 开始索引文档: %s", doc_name)
        from src.agents.indexing import IndexingAgent

        doc_name_clean = normalize_doc_name(doc_name)
        base_dir = pdf_dir or PDF_DIR
        pdf_path = base_dir / doc_name

        indexing_agent = IndexingAgent(
            provider=resolve_provider(provider),
            pdf_preset=pdf_preset,
        )
        result = await indexing_agent.index_document(
            doc_name=doc_name_clean,
            doc_path=str(pdf_path),
            doc_type="pdf",
        )
        if result.get("is_complete"):
            logger.info("✅ 文档索引完成: %s", doc_name)
        else:
            logger.error(
                "❌ 文档索引失败: %s, 错误: %s",
                doc_name,
                result.get("error") or "未知错误",
            )
    except Exception as e:  # noqa: BLE001
        logger.error("❌ 索引任务执行失败: %s\n%s", e, traceback.format_exc())
