"""聊天 API"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List

router = APIRouter()


class ChatInitRequest(BaseModel):
    """聊天初始化请求"""
    enabled_tools: Optional[List[str]] = None  # ["retrieve_documents", "search_web"]
    selected_docs: Optional[List[str]] = None  # ["paper_a.pdf", "paper_b.pdf"]
    session_id: Optional[str] = None  # 可选：加载指定会话


@router.post("/initialize")
async def initialize_chat(request: ChatInitRequest):
    """
    初始化聊天服务

    Args:
        request: 初始化请求，包含工具/文档选择和可选的会话ID
    """
    try:
        from ...services.chat_service import chat_service

        result = chat_service.initialize(
            enabled_tools=request.enabled_tools,
            selected_docs=request.selected_docs,
            session_id=request.session_id,
        )

        if result.get("success"):
            return {
                "status": "success",
                "message": "聊天服务初始化成功",
                "session_id": result.get("session_id"),
                "enabled_tools": result.get("enabled_tools"),
                "selected_docs": result.get("selected_docs"),
                "title": result.get("title"),
                "message_count": result.get("message_count"),
                "messages": result.get("messages", []),
                "has_more_messages": result.get("has_more_messages", False)
            }
        else:
            error_msg = result.get("error", "聊天服务初始化失败")
            raise HTTPException(status_code=400, detail=error_msg)

    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ 初始化聊天服务失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class ChatClearRequest(BaseModel):
    """清空聊天历史请求（session_id 缺省时作用于最近活跃会话）"""
    session_id: Optional[str] = None


@router.post("/clear")
async def clear_chat(request: Optional[ChatClearRequest] = None):
    """清空指定会话的聊天历史"""
    try:
        from ...services.chat_service import chat_service

        session_id = request.session_id if request else None
        chat_service.reset(session_id=session_id)

        return {
            "status": "success",
            "message": "聊天历史已清空"
        }

    except Exception as e:
        print(f"❌ 清空聊天历史失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/load-more-messages")
async def load_more_messages(offset: int = 0, limit: int = 20,
                            session_id: Optional[str] = None):
    """
    加载更多历史消息（用于分页加载）

    Args:
        offset: 偏移量（已加载的消息数）
        limit: 每次加载的消息数（默认20）
        session_id: 目标会话ID，缺省时取最近活跃会话

    Returns:
        {
            "messages": [...],
            "total": int,
            "has_more": bool
        }
    """
    try:
        from ...services.chat_service import chat_service

        result = chat_service.load_more_messages(
            offset=offset, limit=limit, session_id=session_id
        )

        return {
            "status": "success",
            "messages": result.get("messages", []),
            "total": result.get("total", 0),
            "has_more": result.get("has_more", False)
        }

    except Exception as e:
        print(f"❌ 加载更多消息失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class DocumentAskRequest(BaseModel):
    """强制指定 PDF 文档的问答请求（不经过记忆检索）。"""
    question: str
    doc_names: List[str]


@router.post("/ask-documents")
async def ask_documents(request: DocumentAskRequest):
    """只针对显式指定的已索引 PDF 提问。

    与 Orchestrator 的 memory ask 分开：这里固定走 AnswerAgent 的
    retrieve_documents 路径，支持单文档和多个已索引 PDF 的联合检索/综合，
    不自动搜索 AATF 或其他记忆库。
    """
    question = (request.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 不能为空")
    doc_names: List[str] = []
    for raw in request.doc_names or []:
        name = str(raw).strip()
        if name and name not in doc_names:
            doc_names.append(name)
    if not doc_names:
        raise HTTPException(status_code=400, detail="doc_names 不能为空，需要至少一个已索引 PDF")

    try:
        from src.agents.answer import AnswerAgent
        from src.config.settings import resolve_provider

        provider = resolve_provider(None)
        agent = AnswerAgent(provider=provider)
        valid_docs, invalid_docs = agent.validate_manual_selected_docs(doc_names)
        if invalid_docs:
            raise HTTPException(
                status_code=400,
                detail=f"以下文档不存在或尚未索引: {', '.join(invalid_docs)}",
            )
        result = await agent.query(
            user_query=question,
            enabled_tools=["retrieve_documents"],
            selected_docs=valid_docs,
        )
        answer = (result or {}).get("final_answer", "")
        if not answer:
            raise HTTPException(
                status_code=500,
                detail=f"PDF 阅读没有返回答案: {(result or {}).get('error') or 'empty answer'}",
            )
        return {
            "answer": answer,
            "doc_names": valid_docs,
            "is_complete": bool((result or {}).get("is_complete")),
            "error": (result or {}).get("error"),
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ PDF 文档问答失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
