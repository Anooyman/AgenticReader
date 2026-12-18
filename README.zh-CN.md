# AgenticReader PDF · 本地 FAISS 版

从 AgenticReader `f085ef2` 抽出单 PDF 阅读流程。这个分支不启动 Web UI，不写入 AI Memory，不抓网页，不生成日报。每个 PDF 拥有自己的本地文档库。请单独维护发行分支，直接合并回 main 会删除主应用中的其他模块。

## 本地运行

使用 Python 3.11 或 3.12 的独立环境。先安装依赖并启动已有的本地 Ollama，确认视觉、文本和嵌入模型已经就绪。下方模型名为示例，请换成本机实际模型。脚本不下载模型。

```sh
python -m pip install -r requirements-agent.txt
python reader.py index "report.pdf" --library .agenticreader --vision qwen2.5vl:7b --model qwen3:8b --embed nomic-embed-text
python reader.py list .agenticreader
```

把下面的 FOLDER 换成 index 或 list 返回的完整路径。后续查询无需重新打开 PDF。这里的页码从封面第 1 页算起。

```sh
python reader.py structure FOLDER
python reader.py search FOLDER "等待时间变化" -k 3
python reader.py title FOLDER "Scope and limitations"
python reader.py page FOLDER 3
python reader.py ask FOLDER "等待时间缩短了多少？结果适用于哪些人？"
```

- **建库必须使用能识别图片的视觉模型**。解析前用随机六位数字图片校验 `--vision`，不通过则停止，不发送用户页面。即使 PDF 有可选文字，也会逐页渲染为 PNG，识图转成 Markdown 后再划分章节、生成摘要和构建 FAISS。没有纯文本或混合模式。首次使用需从原 PDF 重建旧版索引。
- `--model` 用于处理识别后的文字，`--embed` 用于向量化。已完成的本版文档库可直接检索。视觉校验不能保证复杂表格和公式的精度，请回看保存的页图。`--dpi 216` 可调整，最长边限制 4800 像素。`--jobs 1` 可降低视觉并发。
- 默认连接本机 Ollama 的 OpenAI 兼容端点。若明确允许发往 OpenAI，在本地环境设置 OPENAI_API_KEY，索引时传入 `--provider openai --vision gpt-4o-mini --model gpt-4o-mini --embed text-embedding-3-small`。检索和 ask 同样传 `--provider openai`。可能产生费用，页面、文本和问题可能发送给提供方。只支持这两种适配器。模型输出、上下文长度和视觉质量仍影响效果。
- 文档库不需要常驻服务。读取已存页、目录与列出文档不调用模型。语义或标题查询仍要用建库时的嵌入模型编码新问题。ask 还需要对话模型。

## 持久化和复用

默认目录为运行命令的当前目录下的 `.agenticreader/<PDF SHA256>-<配置摘要>/`。建议明确指定同一绝对路径。文档处理产生可读明文，请使用自己的私有目录，不要上传到平台或跟随 Git 发布。仅打开自己生成且可信的索引。

| 文件 | 用途 |
| --- | --- |
| document.json | 原文件名、内容摘要、模型和解析配置 |
| images/page_N.png、pages/N.json | 视觉页图和逐页断点 |
| data.json | 原始逐页解析结果 |
| structure.json、chunks.json | 章节到页码的映射及章节原文 |
| chapter_N.json、chapters.json | 章节进度、摘要、整理正文和原页数据 |
| index.faiss、index.json | 原生 FAISS 本地索引及摘要校验、记录数、维度 |

相同 PDF 和配置重跑会复用已有阶段。未完成的索引不会出现在 list 中。更改文件内容或模型名会分库。不要并发构建同一个文档。模型同名换权重、索引损坏或需要重新解析时请另选新的库目录。无需在库内复制原 PDF，但原始文件仍应由用户保管。本版使用 JSON 重建文档映射，不反序列化旧版 index.pkl，不直接加载完整版旧索引。旧文档首次使用需重新建库。

## 与原仓库的对应关系

| 原版模块 | 本版 |
| --- | --- |
| helpers.pdf_to_images、PageExtractor、IndexingRole.IMAGE_EXTRACT | src/parse.py、src/vision_prompt.py。复用视觉提示，改用限流、PNG 和逐页断点 |
| IndexingTools、IndexingNodes.chunk_text、ChapterProcessor | src/chapters.py、src/chapter_prompts.py。前 10 页找目录，未找到则按 20 页一批提取章节。保留摘要与重整双调用 |
| helpers.group_data_by_sections_with_titles | src/sections.py。保留标题规范化、去重、同页多标题和章节交界页重叠 |
| IndexingNodes.build_index、VectorDBClient | src/documents.py、src/store.py。保留 context、title、structure 三类 Document、FAISS.from_documents、类型过滤和去重。更换持久化封装 |
| RetrievalAgent | src/agents/retrieval/。保留原 LangGraph 查询改写、选工具、检索、累积、评估、回到原页生成回答的循环。由 reader.py 注入单文档库和模型，不跨进程保存对话 |

## Agensi 发行包

```sh
python -m unittest discover -s tests -v
python package.py agenticreader-pdf.zip
```

构建器拒绝覆盖已有文件。发布时把共享模块静态合并为可独立执行的 parse、chapters、store 三个脚本，再加入单页查看工具。Agensi 端由宿主 Agent 按 SKILL.md 调度这些步骤和组织答案。本地版另有完整 LangGraph 检索循环，可通过 reader.py ask 使用。ZIP 不含样本、模型、密钥或任何用户索引。测试使用模拟模型响应，PDF 和 FAISS 使用真实库。
