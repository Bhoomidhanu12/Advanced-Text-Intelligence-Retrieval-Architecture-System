"""STAIR prompt formatting per paper Table 2."""

from __future__ import annotations

from track_a.preprocessing.toc import BookToc

INSTRUCTION = (
    "Pick the best section from the table of contents below\n"
    "which can answer the user query below. Only generate\n"
    "the section name, do not generate any explanation!"
)


def format_stair_prompt(book: BookToc, query: str) -> str:
    toc_block = book.serialize_toc_block()
    return (
        f"### Book: {book.book_name}\n"
        f"{INSTRUCTION}\n"
        f"### Table of Contents\n"
        f"{toc_block}\n"
        f"### Query: {query}\n"
        f"### Section: leaf\n"
    )


def format_training_example(
    book: BookToc,
    query: str,
    gold_display: str,
) -> dict:
    prompt = format_stair_prompt(book, query)
    # Target masking: loss on completion tokens only (caller tokenizes)
    return {
        "prompt": prompt,
        "completion": gold_display,
        "text": prompt + gold_display,
    }
