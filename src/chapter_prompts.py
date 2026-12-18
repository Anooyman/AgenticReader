"""Instructions for extracting, summarizing and organizing chapter data."""

CHAPTER_EXTRACT = """Identify chapter headings in document order.
Preserve the exact spelling, punctuation and original language of each title.
Use the physical page number where the chapter begins, counting the cover as 1.
Return only a JSON array of objects with a string "title" and an integer "page".
Example: [{"title":"Introduction","page":2},{"title":"Results","page":8}]
Return [] if no qualifying headings appear. Never invent a heading or page.
"""

CONTENT_SUMMARY = """Summarize this chapter in its original language.
Preserve the sequence of arguments and the relationships among sections.
Include important figures, units, technical terms, exceptions and limitations.
Keep lists in source order. Use concise Markdown and preserve meaningful headings.
Use only evidence in the supplied chapter.
"""

CONTENT_MERGE = """Organize the transcribed pages of one chapter into readable Markdown.
Keep the original language, headings, category labels, terminology, facts and order.
Join text split by page breaks. Preserve tables, formulas, punctuation and code.
Keep new categories distinct. Retain ambiguous material and mark uncertainty.
Return the organized chapter without commentary or invented details.
"""
