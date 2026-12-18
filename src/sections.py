"""Section grouping from AgenticReader src/utils/helpers.py."""
import logging
import re
import unicodedata
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def full_to_half(text: str) -> str:
    """Normalize full-width characters."""
    normalized = []
    for char in text:
        if unicodedata.east_asian_width(char) == 'F':
            normalized_char = unicodedata.normalize('NFKC', char)
            normalized.append(normalized_char)
        else:
            normalized.append(char)
    return ''.join(normalized)

def normalize_chapter(name: str) -> str:
    """Create a case-insensitive title key without punctuation or spaces."""
    name = full_to_half(name)
    name = re.sub(r'[^\w\u4e00-\u9fa5]', '', name)
    return name.lower()

def deduplicate_by_title(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep the first occurrence of each normalized heading."""
    seen = set()
    result = []
    for item in data:
        title = normalize_chapter(item.get('title', ''))
        if title not in seen:
            seen.add(title)
            result.append(item)
    return result

def group_data_by_sections_with_titles(total_sections: List[Dict[str, Any]], raw_data: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build chapter text and page ranges from the ordered page transcriptions."""

    if not total_sections:
        logger.warning("No headings supplied")
        return [], []

    if not raw_data:
        logger.warning("No pages supplied")
        return [], []

    unsort_sections = deduplicate_by_title(total_sections)

    if not unsort_sections:
        logger.warning("No unique headings")
        return [], []

    sections = _safe_sort_sections(unsort_sections)

    page_to_data = _build_page_mapping(raw_data)

    max_page = max((int(item['page']) for item in raw_data), default=0)

    groups = _group_sections_by_page(sections)

    data_result, agenda_result = _process_section_groups(
        groups, page_to_data, max_page
    )

    return data_result, agenda_result


def _safe_sort_sections(sections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sort headings by their starting page."""
    try:
        return sorted(
            sections,
            key=lambda x: int(x.get("page", float('inf'))) if x.get("page") else float('inf')
        )
    except (ValueError, TypeError) as e:
        logger.warning(f"Keeping original heading order after sort error: {e}")
        return sections


def _build_page_mapping(raw_data: List[Dict[str, Any]]) -> Dict[int, Any]:
    """Map physical page numbers to transcriptions."""
    page_to_data = {}

    for item in raw_data:
        try:
            page = int(item['page'])
            page_to_data[page] = item.get('data', "")
        except (ValueError, KeyError) as e:
            logger.warning(f"Skipping invalid page: {e}")
            continue

    return page_to_data


def _group_sections_by_page(sections: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group headings that start on the same page."""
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
            logger.warning(f"Skipping heading with an invalid page: {sec}")
            continue

    if current_group:
        groups.append(current_group)

    return groups


def _process_section_groups(groups: List[List[Dict[str, Any]]],
                          page_to_data: Dict[int, Any],
                          max_page: int) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Share a boundary page between adjacent sections to preserve context."""
    data_result = []
    agenda_result = []

    for group_idx, group in enumerate(groups):
        if group_idx < len(groups) - 1:
            next_group_start = int(groups[group_idx + 1][0].get('page', max_page))
        else:
            next_group_start = max_page

        for sec_idx, sec in enumerate(group):
            try:
                start = int(sec.get('page', 0))

                if sec_idx == len(group) - 1:
                    end = next_group_start if group_idx < len(groups) - 1 else max_page
                else:
                    end = start

                pages = [start] if start == end else list(range(start, end + 1))

                section_data = {}
                for page in pages:
                    section_data[page] = page_to_data.get(page, "")

                data_result.append({
                    'title': sec.get('title', f'Untitled section {len(data_result)}'),
                    'pages': pages,
                    'data': section_data
                })

                agenda_result.append({
                    'title': sec.get('title', f'Untitled section {len(agenda_result)}'),
                    'pages': pages,
                })

            except (ValueError, TypeError) as e:
                logger.error(f"Failed to group section {sec}: {e}")
                continue

    return data_result, agenda_result
