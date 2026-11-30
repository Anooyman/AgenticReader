"""
输入清理与文件名标准化工具（纯底层模块，不依赖上层配置包）
"""
import os
import re

from .exceptions import ValidationError


def sanitize_filename(filename: str) -> str:
    """
    清理和标准化文件名，移除路径分隔符与控制字符并限制长度。

    Raises:
        ValidationError: 文件名无效或清理后为空
    """
    if not filename or not isinstance(filename, str):
        raise ValidationError("文件名不能为空")

    filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
    filename = ''.join(char for char in filename if ord(char) >= 32)

    if len(filename) > 255:
        name, ext = os.path.splitext(filename)
        max_name_len = 255 - len(ext)
        filename = name[:max_name_len] + ext

    filename = filename.strip('. ')
    if not filename:
        raise ValidationError("清理后的文件名为空")

    return filename
