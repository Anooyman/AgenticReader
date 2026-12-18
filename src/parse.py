"""AgenticReader PDF rendering and page extraction. Commit only complete page sets."""
from src.runtime import argparse, client, complete, config, digest, load, output, Path, save
from src.vision_prompt import IMAGE_EXTRACT
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
import pymupdf


def options(p):
    p.add_argument('pdf', type=Path)
    p.add_argument('--library', type=Path, default=Path('.agenticreader'))
    config(p)
    p.add_argument('--vision', default='qwen2.5vl:7b')
    p.add_argument('--model', default='qwen3:8b')
    p.add_argument('--embed', default='nomic-embed-text')
    p.add_argument('--mode', choices=['vision', 'hybrid', 'text'], default='vision')
    p.add_argument('--dpi', type=int, default=216)
    p.add_argument('--jobs', type=int, choices=range(1, 9), default=2)


def render(page, dpi):
    scale = min(dpi / 72, 4800 / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale),
                           alpha=False, annots=True).tobytes('png')


def extract(args):
    if not 72 <= args.dpi <= 400 or args.pdf.suffix.lower() != '.pdf':
        raise ValueError('Expected a .pdf file and DPI from 72 to 400')
    if args.provider == 'ollama' and any(':cloud' in v or '-cloud' in v for v in
                                          (args.model, args.vision, args.embed)):
        raise ValueError('Choose installed local Ollama models.')
    if args.provider == 'openai' and any(v in ('qwen2.5vl:7b','qwen3:8b','nomic-embed-text')
                                         for v in (args.model, args.vision, args.embed)):
        raise ValueError('Specify --vision, --model and --embed for OpenAI')
    with pymupdf.open(str(args.pdf)) as doc:
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError('Provide an unlocked, nonempty PDF.')
        fingerprint = digest(args.pdf)
        settings = dict(version=2, provider=args.provider, vision=args.vision, model=args.model,
                        embed=args.embed, mode=args.mode, dpi=args.dpi)
        revision = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:16]
        folder = args.library.resolve() / (fingerprint + '-' + revision)
        if folder.is_symlink():
            raise ValueError('Use a private local library.')
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if (folder / 'document.json').exists():
            info = load(folder / 'document.json')
            if info['sha256'] != fingerprint or digest(folder / 'data.json') != info['data_hash']:
                raise ValueError('Damaged page cache. Use a fresh library.')
            return folder
        images = folder / 'images'
        pages = folder / 'pages'
        for path in (images, pages):
            if path.is_symlink():
                raise ValueError('Invalid cache path')
            path.mkdir(exist_ok=True)
        api = client(args.provider) if args.mode != 'text' else None

        def extract_single_page(number, image):
            # PageExtractor: extract Markdown from each rendered page in page order.
            encoded = base64.b64encode(image.read_bytes()).decode('ascii')
            content = [dict(type='text', text=IMAGE_EXTRACT),
                       dict(type='image_url', image_url=dict(url='data:image/png;base64,' + encoded))]
            data = complete(api, args.vision, 'Transcribe the PDF page faithfully.', content)
            save(pages / f'{number}.json', dict(page=str(number), data=data, source='vision'))

        # PyMuPDF stays on the calling thread. Only model calls run concurrently.
        with ThreadPoolExecutor(args.jobs) as pool:
            pending = []
            for number, page in enumerate(doc, 1):
                dest = pages / f'{number}.json'
                if dest.exists():
                    continue
                text = page.get_text('text', sort=True).strip() if args.mode != 'vision' else ''
                if text:
                    save(dest, dict(page=str(number), data=text, source='text'))
                elif args.mode == 'text':
                    raise ValueError(f'Page {number} has no text. Use vision or hybrid mode.')
                else:
                    image = images / f'page_{number}.png'
                    save(image, render(page, args.dpi))
                    pending.append(pool.submit(extract_single_page, number, image))
                    if len(pending) >= args.jobs:
                        pending.pop(0).result()
            for job in pending:
                job.result()
        rows = [load(pages / f'{n}.json') for n in range(1, len(doc)+1)]
        if not all(r['page'] == str(i) and r['data'].strip() for i,r in enumerate(rows,1)):
            raise ValueError('Incomplete extraction')
        if digest(args.pdf) != fingerprint:
            raise ValueError('PDF changed during parsing. Use a fresh library.')
        save(folder / 'data.json', rows)
        save(folder / 'document.json', dict(settings, name=args.pdf.name, sha256=fingerprint,
             pages=len(doc), bookmarks=doc.get_toc(), data_hash=digest(folder / 'data.json')))
        return folder


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    options(parser)
    output(dict(folder=str(extract(parser.parse_args()))))
