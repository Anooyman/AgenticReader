"""Section grouping from AgenticReader src/utils/helpers.py."""
import logging
import re
import unicodedata
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

def full_to_half(text: str) -> str:
    """
    将全角字符转换为半角

    Args:
        text (str): 输入的文本字符串

    Returns:
        str: 转换后的半角字符串
    """
    normalized = []
    for char in text:
        # 全角转半角
        if unicodedata.east_asian_width(char) == 'F':
            normalized_char = unicodedata.normalize('NFKC', char)
            normalized.append(normalized_char)
        else:
            normalized.append(char)
    return ''.join(normalized)

def normalize_chapter(name: str) -> str:
    """
    标准化章节名称

    Args:
        name (str): 原始章节名称

    Returns:
        str: 标准化后的章节名称
    """
    # 1. 全角转半角
    name = full_to_half(name)
    # 2. 移除所有标点和空白
    name = re.sub(r'[^\w\u4e00-\u9fa5]', '', name)
    # 3. 转为小写（如果有英文）
    return name.lower()

def deduplicate_by_title(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    根据标题去重数据项

    Args:
        data (List[Dict[str, Any]]): 包含标题的数据项列表

    Returns:
        List[Dict[str, Any]]: 去重后的数据项列表
    """
    seen = set()
    result = []
    for item in data:
        title = normalize_chapter(item.get('title', ''))
        if title not in seen:
            seen.add(title)
            result.append(item)
    return result

def group_data_by_sections_with_titles(total_sections: List[Dict[str, Any]], raw_data: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    根据章节信息对数据进行分组

    增强功能：
    - 改进错误处理
    - 添加数据验证
    - 优化内存使用
    - 增强日志记录

    Args:
        total_sections: 章节信息列表
        raw_data: 原始数据列表

    Returns:
        tuple: (数据结果, 议程结果)

    Raises:
        ValidationError: 数据验证失败
    """
    logger.info(f"开始分组数据，输入章节数: {len(total_sections)}, 原始数据条数: {len(raw_data)}")

    # 输入验证
    if not total_sections:
        logger.warning("章节列表为空，返回空结果")
        return [], []

    if not raw_data:
        logger.warning("原始数据为空，返回空结果")
        return [], []

    # 去重章节
    unsort_sections = deduplicate_by_title(total_sections)
    logger.info(f"去重后章节数: {len(unsort_sections)}")

    if not unsort_sections:
        logger.warning("去重后章节列表为空")
        return [], []

    # 安全排序章节
    sections = _safe_sort_sections(unsort_sections)
    logger.debug(f"章节排序完成，共 {len(sections)} 个章节")

    # 构建页码到内容的映射
    page_to_data = _build_page_mapping(raw_data)
    logger.debug(f"构建页码映射完成，共 {len(page_to_data)} 页")

    # 找到最大页码
    max_page = max((int(item['page']) for item in raw_data), default=0)
    logger.debug(f"最大页码: {max_page}")

    # 按相同页码分组
    groups = _group_sections_by_page(sections)
    logger.debug(f"章节分组完成，共 {len(groups)} 组")

    # 处理每个组并生成结果
    data_result, agenda_result = _process_section_groups(
        groups, page_to_data, max_page
    )

    logger.info(f"数据分组完成: 数据结果 {len(data_result)} 项, 议程结果 {len(agenda_result)} 项")
    return data_result, agenda_result


def _safe_sort_sections(sections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """安全地对章节进行排序"""
    try:
        return sorted(
            sections,
            key=lambda x: int(x.get("page", float('inf'))) if x.get("page") else float('inf')
        )
    except (ValueError, TypeError) as e:
        logger.warning(f"章节排序失败，使用原始顺序: {e}")
        return sections


def _build_page_mapping(raw_data: List[Dict[str, Any]]) -> Dict[int, Any]:
    """构建页码到内容的映射"""
    page_to_data = {}

    for item in raw_data:
        try:
            page = int(item['page'])
            page_to_data[page] = item.get('data', "")
        except (ValueError, KeyError) as e:
            logger.warning(f"跳过无效数据项: {e}")
            continue

    return page_to_data


def _group_sections_by_page(sections: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """按相同页码对章节进行分组"""
    if not sections:
        return []

    groups = []
    current_group = [sections[0]]
    current_page = int(sections[0].get('page', 0))

    for sec in sections[1:]:
        try:
            page = int(sec.get('page', 0))
            if page == current_page:
                current_group.append(sec)
            else:
                groups.append(current_group)
                current_group = [sec]
                current_page = page
        except (ValueError, TypeError):
            logger.warning(f"跳过页码无效的章节: {sec}")
            continue

    if current_group:
        groups.append(current_group)

    return groups


def _process_section_groups(groups: List[List[Dict[str, Any]]],
                          page_to_data: Dict[int, Any],
                          max_page: int) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """处理章节组并生成最终结果"""
    data_result = []
    agenda_result = []

    for group_idx, group in enumerate(groups):
        # 获取下一组的起始页码
        if group_idx < len(groups) - 1:
            next_group_start = int(groups[group_idx + 1][0].get('page', max_page))
        else:
            next_group_start = max_page

        # 处理组内每个章节
        for sec_idx, sec in enumerate(group):
            try:
                start = int(sec.get('page', 0))

                # 确定结束页码
                if sec_idx == len(group) - 1:  # 组内最后一个章节
                    end = next_group_start if group_idx < len(groups) - 1 else max_page
                else:
                    end = start  # 组内非最后章节只包含当前页

                # 生成页码范围
                pages = [start] if start == end else list(range(start, end + 1))

                # 收集章节数据
                section_data = {}
                for page in pages:
                    section_data[page] = page_to_data.get(page, "")

                # 添加到结果
                data_result.append({
                    'title': sec.get('title', f'未命名章节_{len(data_result)}'),
                    'pages': pages,
                    'data': section_data
                })

                agenda_result.append({
                    'title': sec.get('title', f'未命名章节_{len(agenda_result)}'),
                    'pages': pages,
                })

            except (ValueError, TypeError) as e:
                logger.error(f"处理章节时出错: {e}, 章节: {sec}")
                continue

    return data_result, agenda_result
