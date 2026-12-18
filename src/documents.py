"""Original IndexingNodes.build_index document layout."""
from langchain_core.documents import Document


def build_documents(doc_name, chapters, agenda_dict):
    chapter_summaries = {c["title"]: c["summary"] for c in chapters}
    chapter_refactors = {c["title"]: c["refactor"] for c in chapters}
    raw_data_dict = {c["title"]: c["data"] for c in chapters}
    vector_db_docs = []


    # Build two searchable records for each chapter.
    for title, summary in chapter_summaries.items():
        refactor_content = chapter_refactors.get(title, "")
        raw_data = raw_data_dict.get(title, {})
        pages = agenda_dict.get(title, [])

        # Document 1: type="context" - embed the summary
        vector_db_docs.append(
            Document(
                page_content=summary,
                metadata={
                    "type": "context",
                    "title": title,
                    "pages": pages,
                    "raw_data": raw_data,
                    "refactor": refactor_content,
                }
            )
        )

        # Document 2: type="title" - embed the title
        vector_db_docs.append(
            Document(
                page_content=title,
                metadata={
                    "type": "title",
                    "pages": pages,
                    "summary": summary,
                    "raw_data": raw_data,
                    "refactor": refactor_content,
                }
            )
        )

    # Document 3: type="structure" - store the full outline
    structure_doc = Document(
        page_content="Document Structure",
        metadata={
            "type": "structure",
            "agenda_dict": agenda_dict,
            "doc_name": doc_name,
            "total_chapters": len(agenda_dict)
        }
    )
    vector_db_docs.append(structure_doc)


    return vector_db_docs
