# AgenticReader PDF

[中文说明](README.zh-CN.md)

Read one PDF at a time with a vision model, build a persistent FAISS index and ask questions with page references. This branch keeps the PDF workflow from AgenticReader without the web UI, background jobs or long-term chat memory. Maintain it separately from main.

## Requirements

Use Python 3.11 or 3.12 in an isolated environment. Prepare an image-capable model, a text model and an embedding model. The default provider is a local Ollama instance. Substitute your own installed model names below. The reader does not download models.

A **vision model is required** for indexing. The reader first asks it to read six digits from a generated test image. If that check fails, processing stops before any PDF page is sent. Every page, including pages with selectable text, is rendered to PNG and transcribed to Markdown in the original language. Check the saved images for complex tables and formulas.

## Local use

```sh
python -m pip install -r requirements-agent.txt
python reader.py index "report.pdf" --library .agenticreader --vision qwen2.5vl:7b --model qwen3:8b --embed nomic-embed-text
python reader.py list .agenticreader
```

Replace FOLDER with the path returned by index or list. Page 1 is the cover.

```sh
python reader.py structure FOLDER
python reader.py search FOLDER "weekday wait times" -k 3
python reader.py title FOLDER "Scope and limitations"
python reader.py page FOLDER 3
python reader.py ask FOLDER "How much did the wait change? Which locations were included?"
```

For optional OpenAI processing, configure OPENAI_API_KEY locally. Supply `--provider openai` and all three model names when indexing. Use the same provider for search, title and ask. This sends page images, text and queries to an external service and may incur fees.

## Your library

Use a private persistent folder. The reader creates one subfolder per PDF content hash and processing configuration. It contains rendered images, page transcriptions, the outline, chapter data, summaries, a native index.faiss file and JSON metadata. These files are readable by anyone with file access. Never publish them. Open only trusted indexes you generated yourself.

Rerun the same command to resume. Avoid concurrent builds of the same document. Rebuild older indexes from the source PDF. If the underlying weights change under the same model name, choose a new library. Search reuses the original embedding model. Saved pages and the outline can be opened without a model call.

## Reading workflow

The reader checks the first ten pages for a table of contents, then processes batches of twenty pages if necessary. It preserves chapter boundaries and overlapping pages, generates summaries and reorganizes the original content. The FAISS store keeps context, title and structure records. Local ask uses the original LangGraph retrieval loop. In the Agensi ZIP, the host agent coordinates the same parsing, grouping and search scripts and writes the final answer.

## Test and package

```sh
python -m unittest discover -s tests -v
python package.py agenticreader-pdf.zip
```

The tests use real PDF and FAISS libraries with simulated provider responses. The builder writes a new archive and refuses to overwrite an existing one. Only the skill instructions, four standalone scripts, dependency list and license are shipped.
