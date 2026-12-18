"""Index or query one PDF with AgenticReader. No web server or chat store."""
import argparse
import asyncio
from src import parse, chapters, store, runtime


class ReaderLLM:
    def __init__(self, info):
        from src.agents.common.prompts import COMMON_PROMPTS
        from src.agents.retrieval.prompts import RETRIEVAL_PROMPTS
        self.prompts = {**COMMON_PROMPTS, **RETRIEVAL_PROMPTS}
        self.api = runtime.client(info['provider'])
        self.model = info['model']
        self.failure = None

    def call_llm_chain(self, role, input_prompt, session_id, system_format_dict=None, **kwargs):
        system = self.prompts[role]
        for key, value in (system_format_dict or {}).items():
            system = system.replace('{' + key + '}', str(value))
        try:
            return runtime.complete(self.api, self.model, system, input_prompt)
        except Exception as error:
            self.failure = error
            raise

    async def async_call_llm_chain(self, *args, **kwargs):
        return await asyncio.to_thread(self.call_llm_chain, *args, **kwargs)


async def ask(folder, provider, question):
    from src.agents.retrieval.agent import RetrievalAgent
    info = runtime.profile(folder, provider)
    db = store.VectorDBClient(folder, provider)
    llm = ReaderLLM(info)
    agent = RetrievalAgent(info['name'], llm, db)
    result = await agent.retrieve(question)
    if db.embedding_model.failure:
        raise db.embedding_model.failure
    if llm.failure:
        raise llm.failure
    if result.get('error') or not result['final_summary']:
        raise ValueError(result.get('error') or 'No answer generated')
    return dict(file=info['name'], answer=result['final_summary'], pages=result['selected_pages'])


def main():
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    if len(sys.argv) > 1 and sys.argv[1] == 'index':
        parse.options(parser)
        args = parser.parse_args(sys.argv[2:])
        path = parse.extract(args)
        chapters.chapters(path, args.provider)
        runtime.output(store.build(path, args.provider))
    elif len(sys.argv) > 1 and sys.argv[1] == 'ask':
        parser.add_argument('folder', type=runtime.Path)
        parser.add_argument('question')
        runtime.config(parser)
        args = parser.parse_args(sys.argv[2:])
        runtime.output(asyncio.run(ask(args.folder, args.provider, args.question)))
    else:
        parser.epilog = "Also available: index PDF [options] and ask FOLDER QUESTION"
        store.options(parser)
        runtime.output(store.run(parser.parse_args()))


if __name__ == '__main__':
    main()
