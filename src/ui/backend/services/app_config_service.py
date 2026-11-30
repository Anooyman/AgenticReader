"""UI 应用配置持久化服务（data/config/app_config.json 的唯一读写服务层）

路由层（api/v1/config.py）与其他业务模块（structure / data / briefs）统一通过本服务
读取或持久化 UI 配置，避免跨路由互相 import。
"""
import json
import logging
from typing import Any, Dict

from src.config.settings import APP_CONFIG_FILE, get_default_provider
from src.utils.json_io import write_json_atomic

logger = logging.getLogger(__name__)

CONFIG_FILE = APP_CONFIG_FILE


def default_app_config() -> Dict[str, Any]:
    return {
        "provider": "openai",
        "pdf_preset": "high",
        "auto_save_outputs": True,
        "enable_notifications": True,
        "log_level": "INFO",
    }


def load_config(config_file=None) -> Dict[str, Any]:
    """从 app_config.json 加载配置，缺失或异常时回退默认值。"""
    target = config_file or CONFIG_FILE
    cfg = default_app_config()
    try:
        if target.exists():
            with open(target, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
            logger.info("已加载应用配置: %s", target)
        else:
            logger.debug("配置文件不存在，使用默认配置: %s", target)
    except Exception as e:
        logger.warning("加载配置文件失败，回退默认配置: %s", e)
    return cfg


def save_config(config: Dict[str, Any], config_file=None) -> None:
    """原子落盘保存配置。"""
    target = config_file or CONFIG_FILE
    write_json_atomic(target, config)
    logger.info("配置已保存: %s", target)


_current_config: Dict[str, Any] = load_config()


def get_cached_config() -> Dict[str, Any]:
    return _current_config


def reset_cached_config(config_file=None) -> Dict[str, Any]:
    global _current_config
    _current_config = default_app_config()
    save_config(_current_config, config_file=config_file)
    return _current_config


def get_current_provider() -> str:
    """当前生效的对话 provider（委托 settings.get_default_provider 单一事实源）。"""
    return get_default_provider()


def get_current_pdf_preset() -> str:
    """当前生效的 PDF 渲染质量预设。"""
    return str(_current_config.get("pdf_preset") or "high")
