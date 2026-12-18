"""AgenticReader VectorDBClient for a single PDF, with portable JSON metadata."""
from src.runtime import require_vision, argparse, client, config, digest, load, output, Path, profile, save
from src.documents import build_documents
import hashlib
import faiss
import numpy as np
from langchain_core.embeddings import Embeddings
from langchain_community.docstore.in_memory import InMemoryDocstore
from langchain_community.vectorstores import FAISS


class ReaderEmbeddings(Embeddings):
    def __init__(self, info):
        self.api = client(info['provider'])
        self.model = info['embed']
        self.failure = None

    def embed_documents(self, texts):
        result = []
        for start in range(0, len(texts), 8):
            batch = texts[start:start+8]
            reply = self.api.embeddings.create(input=batch, model=self.model, encoding_format='float')
            rows = sorted(reply.data, key=lambda x:x.index)
            if [r.index for r in rows] != list(range(len(batch))):
                raise ValueError('Incomplete embedding batch')
            result.extend(r.embedding for r in rows)
        matrix = np.asarray(result, dtype='float32')
        if matrix.ndim != 2 or not np.isfinite(matrix).all() or not matrix.any(axis=1).all():
            raise ValueError('Invalid embeddings')
        return result

    def embed_query(self, text):
        try:
            vector = self.embed_documents([text])[0]
            if hasattr(self, 'dimension') and len(vector) != self.dimension:
                raise ValueError('Embedding dimension changed. Restore the original model.')
            return vector
        except Exception as exc:
            self.failure = exc
            raise


def records(folder, info):
    chapters = load(folder / 'chapters.json')
    agenda = load(folder / 'structure.json')['agenda_dict']
    if not agenda or list(agenda) != [c['title'] for c in chapters]:
        raise ValueError('Incomplete chapters')
    return build_documents(info['name'], chapters, agenda)


def checksums(folder):
    return {name:digest(folder / name) for name in
            ('document.json','data.json','structure.json','chunks.json','chapters.json')}


def verify(folder):
    require_vision(load(folder / 'document.json'))
    meta = load(folder / 'index.json')
    if checksums(folder) != meta['files'] or digest(folder / 'index.faiss') != meta['sha256']:
        raise ValueError('Index or source data changed. Rebuild in a fresh library.')
    return meta


def build(folder, provider):
    info = profile(folder, provider)
    if (folder / 'index.json').exists():
        return dict(folder=str(folder), reused=True, records=verify(folder)['records'])
    docs = records(folder, info)
    # Same document order and IndexFlatL2 as the full reader. Avoid pickle.
    db = FAISS.from_documents(docs, ReaderEmbeddings(info))
    binary = faiss.serialize_index(db.index).tobytes()
    save(folder / 'index.faiss', binary)
    save(folder / 'index.json', dict(files=checksums(folder), records=db.index.ntotal,
         dimension=db.index.d, sha256=hashlib.sha256(binary).hexdigest()))
    return dict(folder=str(folder), reused=False, records=db.index.ntotal)


class VectorDBClient:
    def __init__(self, folder, provider):
        info = profile(folder, provider)
        meta = verify(folder)
        docs = records(folder, info)
        index = faiss.read_index(str(folder / 'index.faiss'))
        if (index.ntotal != len(docs) or index.ntotal != meta['records']
                or index.d != meta['dimension']):
            raise ValueError('Inconsistent FAISS index')
        ids = {i:str(i) for i in range(len(docs))}
        self.embedding_model = ReaderEmbeddings(info)
        self.embedding_model.dimension = index.d
        self.vector_db = FAISS(self.embedding_model, index,
                               InMemoryDocstore(dict(zip(ids.values(), docs))), ids)
        self.docs = docs
        self.seen = {}
        self.turn = 0

    def set_current_turn(self, turn):
        self.turn = turn
        self.seen = {text:t for text,t in self.seen.items() if turn-t < 5}

    def search_with_metadata_filter(self, query, k, field_name, field_value,
                                    enable_dedup=False, conversation_turn=None, fetch_k=None):
        if conversation_turn is not None:
            self.set_current_turn(conversation_turn)
        if field_name == 'type' and field_value == 'structure':
            return [(self.docs[-1], 0.0)]
        if not query.strip():
            raise ValueError('Empty query')
        def combined_filter(meta):
            return (meta.get(field_name) == field_value and
                    (not enable_dedup or meta.get('refactor') not in self.seen))
        if fetch_k is None:
            fetch_k = max(k * (8 if enable_dedup else 4), 100)
        try:
            hits = self.vector_db.similarity_search_with_score(
                query, k=k, filter=combined_filter, fetch_k=fetch_k)
        except AssertionError as exc:
            raise ValueError('Embedding dimension changed. Restore the original model.') from exc
        if enable_dedup:
            for doc, _ in hits:
                self.seen[doc.metadata['refactor']] = self.turn
        return hits

    def search_by_title(self, title, doc_type='title', k=1, fetch_k=None,
                        enable_dedup=True, conversation_turn=None):
        return self.search_with_metadata_filter(title, k, 'type', doc_type, enable_dedup,
                                                conversation_turn, fetch_k)


def query(folder, provider, phrase, kind='context', k=3):
    db = VectorDBClient(folder, provider)
    hits = db.search_with_metadata_filter(phrase, k, 'type', kind, enable_dedup=True)
    items = []
    for doc, score in hits:
        meta = doc.metadata
        items.append(dict(title=meta.get('title', doc.page_content), pages=meta['pages'],
                          content=meta['refactor'], raw_data=meta['raw_data'], distance=float(score)))
    return dict(file=load(folder / 'document.json')['name'], items=items)


def options(p):
    p.add_argument('action', choices=['build','search','title','structure','list','page'])
    p.add_argument('folder', type=Path)
    p.add_argument('phrase', nargs='?', default='')
    p.add_argument('-k', type=int, default=None)
    config(p)


def run(args):
    path = args.folder
    if args.action == 'list':
        results = []
        for p in sorted(path.glob('*/index.json')):
            if p.parent.is_symlink():
                continue
            info = load(p.parent / 'document.json')
            if info.get('version') == 3 and info.get('mode') == 'vision':
                results.append(dict(folder=str(p.parent.resolve()), name=info['name']))
        return results
    if args.action == 'build':
        return build(path, args.provider)
    if args.action in ('structure','page'):
        verify(path)
        if args.action == 'structure':
            return load(path/'structure.json')
        page = int(args.phrase)
        rows = load(path/'data.json')
        if not 1 <= page <= len(rows):
            raise ValueError('Page out of bounds')
        return rows[page-1]
    if args.k is not None and not 1 <= args.k <= 100:
        raise ValueError('Use k between 1 and 100')
    by_title = args.action == 'title'
    return query(path, args.provider, args.phrase, 'title' if by_title else 'context',
                 args.k or (1 if by_title else 3))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    options(parser)
    output(run(parser.parse_args()))
