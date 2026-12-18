"""Intercept the SDK at HTTP transport level. No network or real provider keys."""
import base64
import json
import httpx
import pymupdf


def respond(request):
    assert request.url.host == '127.0.0.1'
    payload = json.loads(request.content)
    if request.url.path.endswith('/embeddings'):
        rows = []
        for i, text in enumerate(payload['input']):
            # A deterministic model double. FAISS itself is real.
            text = text.lower()
            vector = [float(any(t in text for t in terms)) for terms in
                      [('river','water','stream'),('forest','tree','woods'),('cloud','rain','sky')]]
            rows.append(dict(index=i, embedding=vector + [0.1], object='embedding'))
        return httpx.Response(200, json={'object':'list','data':rows,'model':payload['model']})
    question = payload['messages'][-1]['content']
    if isinstance(question, list):
        raw = base64.b64decode(question[-1]['image_url']['url'].split(',')[1])
        assert pymupdf.Pixmap(raw).width > 0
        if 'six digits' in question[0]['text']:
            assert '123456' not in question[0]['text']
            result = '123456'
        else:
            # Match actual rendered PNG bytes, independent of worker order.
            result = 'Drawing'
            with pymupdf.open() as doc:
                for text in ('Fresh water', 'Pine trees', 'Rain clouds'):
                    page = doc.new_page()
                    page.insert_text((42,80), text)
                    if raw == page.get_pixmap(matrix=pymupdf.Matrix(3,3)).tobytes('png'):
                        result = text
                        break
    elif 'Extract only an explicit table of contents' in question:
        result = '[]'
    elif 'Find headings in this batch' in question:
        result = '[{"title":"River","page":1},{"title":"Forest","page":2},{"title":"Cloud","page":3}]'
    elif question.startswith('Summarize the chapter titled '):
        result = question.splitlines()[0].removeprefix('Summarize the chapter titled ')
    elif question.startswith('Organize the following chapter pages.'):
        result = question.split('Content: ')[-1]
    elif 'action_input' in question and '请选择下一步工具' in question:
        result = '{"action":"search_by_context","action_input":"woods"}'
    elif 'is_complete' in question:
        result = '{"is_complete":true,"reason":"Found"}'
    elif 'Pine trees' in question:
        result = 'Pine trees [p. 2]'
    else:
        result = 'woods'
    return httpx.Response(200,json={'model':payload['model'],'object':'chat.completion','id':'test',
        'created':1,'choices':[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=result))]})


if __name__ == '__main__':
    import sys
    import runpy
    from unittest.mock import patch
    sys.argv.pop(0)
    with patch('secrets.randbelow', return_value=23456), patch.object(httpx.HTTPTransport, 'handle_request', lambda self, request: respond(request)):
        runpy.run_path(sys.argv[0],run_name='__main__')
