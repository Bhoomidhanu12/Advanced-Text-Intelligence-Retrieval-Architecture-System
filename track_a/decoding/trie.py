"""Token-level prefix trie for constrained leaf-title decoding (Track A).

A post-hoc string match or a prompt saying "choose an existing section" is
NOT a substitute for this mechanism.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass
class TrieNode:
    children: dict[int, "TrieNode"] = field(default_factory=dict)
    is_end: bool = False
    leaf_ids: list[str] = field(default_factory=list)


class LeafTitleTrie:
    """Trie over token-id sequences of valid leaf completion strings."""

    def __init__(self) -> None:
        self.root = TrieNode()
        self._sequences: dict[str, list[int]] = {}

    def add(self, leaf_id: str, token_ids: list[int]) -> None:
        if not token_ids:
            raise ValueError(f"Empty token sequence for leaf_id={leaf_id}")
        node = self.root
        for tid in token_ids:
            if tid not in node.children:
                node.children[tid] = TrieNode()
            node = node.children[tid]
        node.is_end = True
        if leaf_id not in node.leaf_ids:
            node.leaf_ids.append(leaf_id)
        self._sequences[leaf_id] = list(token_ids)

    def allowed_next(self, prefix: list[int]) -> set[int]:
        node = self.root
        for tid in prefix:
            if tid not in node.children:
                return set()
            node = node.children[tid]
        return set(node.children.keys())

    def is_complete(self, prefix: list[int]) -> bool:
        node = self.root
        for tid in prefix:
            if tid not in node.children:
                return False
            node = node.children[tid]
        return node.is_end

    def resolve_leaf_ids(self, prefix: list[int]) -> list[str]:
        node = self.root
        for tid in prefix:
            if tid not in node.children:
                return []
            node = node.children[tid]
        return list(node.leaf_ids) if node.is_end else []

    def reject_invalid_prefix(self, prefix: list[int]) -> bool:
        """True if prefix is not a path in the trie."""
        node = self.root
        for tid in prefix:
            if tid not in node.children:
                return True
            node = node.children[tid]
        return False


def build_leaf_trie(
    leaf_id_to_tokens: dict[str, list[int]],
) -> LeafTitleTrie:
    trie = LeafTitleTrie()
    for leaf_id, toks in leaf_id_to_tokens.items():
        trie.add(leaf_id, toks)
    return trie


def whitespace_tokenize(text: str) -> list[str]:
    """Deterministic fixture tokenizer (CI). Not the Mistral tokenizer."""
    # Keep punctuation attached for stability on titles
    return text.split() if text.strip() else []


def fixture_token_ids(text: str, vocab: dict[str, int] | None = None) -> list[int]:
    # Must not use `vocab or {}` — empty dict is falsy and would drop shared state
    if vocab is None:
        vocab = {}
    ids: list[int] = []
    for tok in whitespace_tokenize(text):
        if tok not in vocab:
            vocab[tok] = len(vocab) + 1
        ids.append(vocab[tok])
    # Append synthetic EOS id 0 as end marker for constrained decoding tests
    ids.append(0)
    return ids


def constrained_beam_search_fixture(
    trie: LeafTitleTrie,
    *,
    max_steps: int = 64,
    top_k: int = 3,
) -> list[list[int]]:
    """Enumerate complete paths (breadth-limited) for fixture decoding tests."""
    completed: list[list[int]] = []
    # BFS of valid prefixes
    frontier: list[list[int]] = [[]]
    steps = 0
    while frontier and steps < max_steps and len(completed) < top_k * 5:
        steps += 1
        nxt: list[list[int]] = []
        for pref in frontier:
            if trie.is_complete(pref) and pref:
                completed.append(pref)
                continue
            for tid in sorted(trie.allowed_next(pref)):
                nxt.append(pref + [tid])
        frontier = nxt
        if not frontier:
            break
    # Prefer shorter complete sequences; return top_k
    completed.sort(key=lambda s: (len(s), s))
    return completed[:top_k]
