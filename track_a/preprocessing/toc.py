"""ToC hierarchy, leaf identification, and gold validation (Track A)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TocNode:
    node_id: str
    title: str
    display: str  # serialized line as shown in prompt
    parent_id: str | None = None
    children: list[str] = field(default_factory=list)
    is_leaf: bool = False
    section_path: str = ""
    page_start: int | None = None
    page_end: int | None = None
    text: str = ""


@dataclass
class BookToc:
    book_id: str
    book_name: str
    nodes: dict[str, TocNode]

    def leaves(self) -> list[TocNode]:
        return [n for n in self.nodes.values() if n.is_leaf]

    def leaf_titles(self) -> list[str]:
        return [n.title for n in self.leaves()]

    def leaf_displays(self) -> list[str]:
        """Strings that constrained decoding should allow (completion targets)."""
        return [n.display for n in self.leaves()]

    def serialize_toc_block(self) -> str:
        """Deterministic hierarchical serialization for prompts."""
        roots = [n for n in self.nodes.values() if n.parent_id is None]
        lines: list[str] = []

        def walk(nid: str, depth: int) -> None:
            n = self.nodes[nid]
            indent = "  " * depth
            if n.is_leaf:
                lines.append(f"{indent}leaf {n.display}")
            else:
                lines.append(f"{indent}{n.display}")
            for cid in n.children:
                walk(cid, depth + 1)

        for r in roots:
            walk(r.node_id, 0)
        return "\n".join(lines)


def build_book_toc_from_fixture(data: dict) -> BookToc:
    nodes: dict[str, TocNode] = {}
    for raw in data["nodes"]:
        n = TocNode(
            node_id=raw["node_id"],
            title=raw["title"],
            display=raw.get("display") or raw["title"],
            parent_id=raw.get("parent_id"),
            children=list(raw.get("children") or []),
            is_leaf=bool(raw.get("is_leaf")),
            section_path=raw.get("section_path") or raw["title"],
            page_start=raw.get("page_start"),
            page_end=raw.get("page_end"),
            text=raw.get("text") or "",
        )
        nodes[n.node_id] = n
    # Derive is_leaf if missing
    for n in nodes.values():
        if not n.children:
            n.is_leaf = True
        else:
            n.is_leaf = False
    return BookToc(book_id=data["book_id"], book_name=data["book_name"], nodes=nodes)


def validate_gold_leaf(book: BookToc, gold_leaf_id: str | None, gold_title: str | None) -> list[str]:
    """Return list of validation errors (empty if OK). Never silently drops."""
    errors: list[str] = []
    if not gold_leaf_id and not gold_title:
        errors.append("missing gold leaf id and title")
        return errors
    if gold_leaf_id:
        if gold_leaf_id not in book.nodes:
            errors.append(f"gold_leaf_id not in ToC: {gold_leaf_id}")
        elif not book.nodes[gold_leaf_id].is_leaf:
            errors.append(f"gold_leaf_id is not a leaf: {gold_leaf_id}")
    if gold_title:
        leaf_titles = {n.title for n in book.leaves()}
        leaf_displays = {n.display for n in book.leaves()}
        if gold_title not in leaf_titles and gold_title not in leaf_displays:
            errors.append(f"gold_title not in leaf set: {gold_title}")
    return errors


def detect_split_leakage(train_ids: set[str], eval_ids: set[str]) -> list[str]:
    leak = sorted(train_ids & eval_ids)
    return [f"query id in train and eval: {qid}" for qid in leak]
