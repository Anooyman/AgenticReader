"""IndexingTools, IndexingNodes.chunk_text and ChapterProcessor for one local PDF."""
from src.runtime import argparse, client, complete, config, digest, load, output, Path, profile, save
from src.sections import group_data_by_sections_with_titles
from src.chapter_prompts import CHAPTER_EXTRACT, CONTENT_SUMMARY, CONTENT_MERGE
from concurrent.futures import ThreadPoolExecutor
import json


def split_pdf_raw_data(pdf_raw_data, chunk_count=20):
    return [pdf_raw_data[i:i + chunk_count] for i in range(0, len(pdf_raw_data), chunk_count)]


def extract_sections(batch, api, model, toc=False):
    combined = "\n\n".join(f"[Page {item['page']}]\n{item['data']}" for item in batch)
    instruction = ("Extract only an explicit table of contents. Return [] if missing or page numbering differs. "
                   if toc else "Find headings in this batch of pages or return []. ")
    response = complete(api, model, CHAPTER_EXTRACT,
                        instruction + "Use the physical [Page N] labels.\n" + combined)
    # Some reasoning models prefix their structured output with a separate block.
    response = response.rsplit('</think>', 1)[-1]
    rows = json.loads(response[response.index('['):response.rindex(']')+1])
    result = []
    for row in rows:
        number = row.get('page', row.get('pages'))
        if isinstance(number, list):
            number = number[0] if number else None
        if str(number).isdigit() and isinstance(row.get('title'), str) and row['title'].strip():
            result.append(dict(title=row['title'].strip(), page=int(number)))
    return result


def structure(rows, info, api):
    model = info['model']
    try:
        starts = extract_sections(rows[:10], api, model, toc=True)
    except (ValueError, TypeError, AttributeError):
        starts = []
    has_toc = bool(starts) and all(1 <= s['page'] <= len(rows) for s in starts)
    if not has_toc:
        starts = []
        for batch in split_pdf_raw_data(rows):
            valid = {int(p['page']) for p in batch}
            starts.extend(s for s in extract_sections(batch, api, model) if s['page'] in valid)
    if not starts:
        starts = [dict(title=t, page=n) for _, t, n in info['bookmarks'] if 1 <= n <= len(rows)]
    if not starts or min(s['page'] for s in starts) > 1:
        starts.insert(0, dict(title='Opening pages' if starts else info['name'], page=1))
    _, agenda = group_data_by_sections_with_titles(starts, rows)
    agenda_dict = {item['title']:item['pages'] for item in agenda}
    if {p for pages in agenda_dict.values() for p in pages} != set(range(1,len(rows)+1)):
        raise ValueError('Incomplete chapter coverage')
    return dict(agenda_dict=agenda_dict, has_toc=has_toc)


def chunk_text(agenda_dict, json_data_dict):
    agenda_data_list = []
    for title, page_numbers in agenda_dict.items():
        chapter_data = {}
        for page_num in page_numbers:
            page_key = str(page_num)
            chapter_data[page_key] = json_data_dict[page_key]
        agenda_data_list.append(dict(title=title, data=chapter_data, pages=page_numbers))
    return agenda_data_list


def chapters(folder, provider):
    info = profile(folder, provider)
    if digest(folder / 'data.json') != info['data_hash']:
        raise ValueError('Page data changed')
    path = folder / 'chapters.json'
    if path.exists():
        return len(load(path))
    api = client(provider)
    rows = load(folder / 'data.json')
    toc = folder / 'structure.json'
    if not toc.exists():
        save(toc, structure(rows, info, api))
    chunks = chunk_text(load(toc)['agenda_dict'], {r['page']:r['data'] for r in rows})
    save(folder / 'chunks.json', chunks)
    result = []
    with ThreadPoolExecutor(2) as pool:
        for i, item in enumerate(chunks):
            cache = folder / f'chapter_{i}.json'
            if not cache.exists():
                title = item['title']
                content_values = list(item['data'].values())
                summary_prompt = f"Summarize the chapter titled {title}\nPages: {content_values}"
                refactor_prompt = f"Organize the following chapter pages.\n\nContent: {content_values}"
                summary = pool.submit(complete, api, info['model'], CONTENT_SUMMARY, summary_prompt)
                refactor = pool.submit(complete, api, info['model'], CONTENT_MERGE, refactor_prompt)
                save(cache, dict(item, summary=summary.result(), refactor=refactor.result()))
            record = load(cache)
            if any(record[k] != item[k] for k in item):
                raise ValueError('Chapter cache mismatch. Use a fresh library.')
            result.append(record)
    save(path, result)
    return len(result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    config(parser)
    args = parser.parse_args()
    output(dict(chapters=chapters(args.folder, args.provider)))
