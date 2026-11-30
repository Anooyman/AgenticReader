"""
自定义异常类定义

仅保留实际在用的文件处理与数据校验异常类型。
"""
from typing import Any, Optional


class LLMReaderBaseException(Exception):
    """项目基础异常类"""

    def __init__(self, message: str, error_code: Optional[str] = None, details: Optional[Any] = None):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.details = details

    def __str__(self) -> str:
        if self.error_code:
            return f"[{self.error_code}] {self.message}"
        return self.message


class FileProcessingError(LLMReaderBaseException):
    """文件处理相关错误"""


class ValidationError(LLMReaderBaseException):
    """数据验证相关错误"""
