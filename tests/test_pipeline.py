import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import pymupdf
import httpx
import faiss

import package
import reader
from src import parse, chapters, store, sections
from provider_fixture import respond


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / 'shared name.pdf'
        self.library = self.root / 'library'
        with pymupdf.open() as doc:
            for text in ('Fresh water', 'Pine trees', 'Rain clouds'):
                doc.new_page().insert_text((42,80),text)
            doc.save(self.pdf)
        transport = patch.object(httpx.HTTPTransport, 'handle_request',
                                 lambda obj, request: respond(request))
        nonce = patch('secrets.randbelow', return_value=23456)
        nonce.start()
        self.addCleanup(nonce.stop)
        transport.start()
        self.addCleanup(transport.stop)

    def extract(self):
        parser = parse.argparse.ArgumentParser()
        parse.options(parser)
        return parse.extract(parser.parse_args([str(self.pdf),'--library',str(self.library)]))

    def index(self):
        folder = self.extract()
        self.assertEqual(chapters.chapters(folder,'ollama'),3)
        self.assertEqual(store.build(folder,'ollama')['records'],7)
        return folder

    def test_original_agent(self):
        folder = self.index()
        answer = asyncio.run(reader.ask(folder,'ollama','What type of trees?'))
        self.assertIn(2, answer['pages'])
        self.assertIn('Pine', answer['answer'])

    def test_reuse_integrity_and_collision(self):
        folder = self.index()
        with patch.object(httpx.HTTPTransport, 'handle_request', side_effect=AssertionError):
            self.assertEqual(self.index(),folder)
        with pymupdf.open() as doc:
            doc.new_page().insert_text((30,70),'different content')
            doc.save(self.pdf)
        self.assertNotEqual(self.extract(),folder)
        with self.assertRaises(ValueError):
            store.query(folder,'openai','forest')
        (folder/'index.faiss').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            store.query(folder,'ollama','woods')

    def test_provider_failure_and_resume(self):
        folder = self.extract()
        with patch.object(chapters, 'complete', side_effect=RuntimeError('offline')):
            with self.assertRaises(RuntimeError):
                chapters.chapters(folder, 'ollama')
        self.assertFalse((folder/'index.json').exists())
        self.assertEqual(self.index(), folder)
        with patch.object(store.ReaderEmbeddings, 'embed_documents', return_value=[[1.0, 0.0]]):
            with self.assertRaisesRegex(ValueError,'dimension'):
                store.query(folder, 'ollama', 'forest')

    def test_grouping(self):
        items = [dict(title=t,page=p) for t,p in [('Cover',1),('Ａ',2),('a',2),('B',2),('C',5)]]
        _, agenda = sections.group_data_by_sections_with_titles(items,[dict(page=i,data=str(i)) for i in range(1,7)])
        self.assertEqual([i['pages'] for i in agenda],[[1,2],[2],[2,3,4,5],[5,6]])
        self.assertEqual(list(map(len,chapters.split_pdf_raw_data(list(range(41))))),[20,20,1])

    def test_vision_and_missing_text(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((30,70),'native')
            doc.new_page().draw_rect((40,40,100,100))
            doc.save(self.pdf)
        folder = self.extract()
        rows = store.load(folder / 'data.json')
        self.assertEqual([r['source'] for r in rows],['vision','vision'])
        self.assertEqual(rows[0]['data'], 'Drawing')
        self.assertEqual(len(list((folder/'images').glob('*.png'))),2)

    def test_reject_text_model_before_pdf(self):
        for response in (dict(return_value='Cannot view images'), dict(side_effect=ValueError('unsupported'))):
            with patch.object(parse, 'complete', **response) as call:
                with self.assertRaisesRegex(ValueError, 'Vision check failed'):
                    self.extract()
                self.assertEqual(call.call_count, 1)
                self.assertFalse(self.library.exists())

    def test_reject_legacy_index(self):
        folder = self.index()
        info = store.load(folder/'document.json')
        store.save(folder/'document.json', dict(info,version=2,mode='text'))
        with self.assertRaisesRegex(ValueError,'Reindex'):
            store.verify(folder)
        with self.assertRaisesRegex(ValueError,'Reindex'):
            store.build(folder,'ollama')

    def test_isolated_zip_restart(self):
        archive = self.root/'reader.zip'
        package.build(archive)
        def run(stage,*args):
            with tempfile.TemporaryDirectory() as scratch:
                script = Path(scratch)/'solo.py'
                with ZipFile(archive) as z:
                    script.write_bytes(z.read('scripts/'+stage+'.py'))
                proc = subprocess.run([sys.executable,'-I',Path(__file__).with_name('provider_fixture.py').resolve(),
                    script,*args],cwd=scratch,capture_output=True,timeout=90,text=True)
                self.assertEqual(proc.returncode,0,proc.stderr)
                return json.loads(proc.stdout)
        folder = Path(run('parse',self.pdf,'--library',self.library)['folder'])
        run('chapters',folder)
        self.assertFalse(run('store','build',folder)['reused'])
        self.assertEqual(faiss.read_index(str(folder/'index.faiss')).ntotal,7)
        self.pdf.rename(self.root/'moved.pdf')
        self.assertEqual(run('store','list',self.library)[0]['folder'],str(folder))
        result = run('store','search',folder,'woods','-k','1')
        self.assertEqual(result['items'][0]['title'],'Forest')
        self.assertEqual(result['items'][0]['raw_data']['2'],'Pine trees')
        self.assertEqual(run('store','title',folder,'River')['items'][0]['title'],'River')
        self.assertEqual(run('store','page',folder,'3')['data'],'Rain clouds')
        self.assertTrue(run('store','build',folder)['reused'])
