"""Summarise agent reflections JSONL logs via lightweight Torch clustering."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import torch


WORD_RE = re.compile(r"[A-Za-z0-9']+")


@dataclass
class ReflectionRecord:
    index: int
    raw: Dict[str, Any]
    text: str


@dataclass
class ClusterSummary:
    label: int
    size: int
    top_terms: List[Tuple[str, float]]
    entries: List[Dict[str, Any]]


def analyze_reflections(
    path: Path,
    *,
    clusters: int = 3,
    components: int = 5,
    max_vocab: int = 1000,
    top_terms: int = 8,
    top_entry_terms: int = 5,
    seed: int = 0,
) -> Dict[str, Any]:
    records = _load_records(path)
    if not records:
        raise ValueError(f"No reflections found in {path}")

    tokenised = [_tokenize(rec.text) for rec in records]
    vocab, vocab_lookup = _build_vocab(tokenised, max_vocab)
    if not vocab:
        raise ValueError("No vocabulary terms detected; reflections may be empty")

    tfidf_matrix, idf = _build_tfidf(tokenised, vocab_lookup)
    embeddings = _embed(tfidf_matrix, components)

    k = min(max(1, clusters), embeddings.shape[0])
    assignments, centroids = _kmeans(embeddings, k, seed=seed)

    cluster_infos: List[ClusterSummary] = []
    for cluster_id in range(k):
        mask = assignments == cluster_id
        member_indices = torch.nonzero(mask, as_tuple=False).flatten().tolist()
        if not member_indices:
            continue
        cluster_matrix = tfidf_matrix[member_indices]
        mean_vector = cluster_matrix.mean(dim=0)
        top_cluster_terms = _top_terms_from_vector(mean_vector, vocab, top_terms)

        entry_summaries: List[Dict[str, Any]] = []
        for idx in member_indices:
            record = records[idx]
            row_vector = tfidf_matrix[idx]
            entry_terms = _top_terms_from_vector(row_vector, vocab, top_entry_terms)
            entry_summaries.append(
                {
                    "index": record.index,
                    "timestamp": record.raw.get("timestamp"),
                    "agent": record.raw.get("agent"),
                    "summary": record.raw.get("summary"),
                    "top_terms": [term for term, _ in entry_terms],
                }
            )

        cluster_infos.append(
            ClusterSummary(
                label=cluster_id,
                size=len(member_indices),
                top_terms=top_cluster_terms,
                entries=entry_summaries,
            )
        )

    return {
        "path": str(path),
        "entries": len(records),
        "vocabulary": vocab,
        "clusters": [
            {
                "label": cluster.label,
                "size": cluster.size,
                "top_terms": cluster.top_terms,
                "entries": cluster.entries,
            }
            for cluster in cluster_infos
        ],
        "components": components,
    }


def _load_records(path: Path) -> List[ReflectionRecord]:
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    records: List[ReflectionRecord] = []
    with path.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            text_parts: List[str] = []
            for key in ("summary", "highlights", "challenges", "suggestions", "extra", "extra_notes"):
                value = payload.get(key)
                if isinstance(value, str):
                    text_parts.append(value)
                elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
                    text_parts.extend(str(item) for item in value)
            record_text = "\n".join(text_parts)
            records.append(ReflectionRecord(index=index, raw=payload, text=record_text))
    return records


def _tokenize(text: str) -> List[str]:
    return [match.group(0).lower() for match in WORD_RE.finditer(text)]


def _build_vocab(docs: List[List[str]], max_vocab: int) -> Tuple[List[str], Dict[str, int]]:
    from collections import Counter

    counter = Counter()
    for tokens in docs:
        counter.update(tokens)
    most_common = counter.most_common(max_vocab)
    vocab = [word for word, _ in most_common]
    lookup = {word: idx for idx, word in enumerate(vocab)}
    return vocab, lookup


def _build_tfidf(docs: List[List[str]], vocab_lookup: Dict[str, int]) -> Tuple[torch.Tensor, torch.Tensor]:
    n_docs = len(docs)
    vocab_size = len(vocab_lookup)
    matrix = torch.zeros((n_docs, vocab_size), dtype=torch.float32)
    doc_freq = torch.zeros(vocab_size, dtype=torch.float32)

    for row, tokens in enumerate(docs):
        if not tokens:
            continue
        counts: Dict[int, int] = {}
        for token in tokens:
            idx = vocab_lookup.get(token)
            if idx is None:
                continue
            counts[idx] = counts.get(idx, 0) + 1
        for idx, count in counts.items():
            matrix[row, idx] = float(count)
            doc_freq[idx] += 1.0

    tf = matrix / (matrix.sum(dim=1, keepdim=True) + 1e-9)
    idf = torch.log((n_docs + 1.0) / (doc_freq + 1.0)) + 1.0
    tfidf = tf * idf
    return tfidf, idf


def _embed(tfidf: torch.Tensor, components: int) -> torch.Tensor:
    rows, cols = tfidf.shape
    if rows == 0:
        raise ValueError("TF-IDF matrix is empty")
    k = min(rows, cols, max(1, components))
    if k == 1:
        return tfidf.clone()
    # Use randomized SVD for efficiency on larger matrices
    try:
        u, s, _ = torch.linalg.svd(tfidf, full_matrices=False)
    except RuntimeError:
        # Fallback to CPU double precision if convergence fails
        u, s, _ = torch.linalg.svd(tfidf.double(), full_matrices=False)
        u = u.float()
        s = s.float()
    u = u[:, :k]
    s = s[:k]
    return u * s


def _kmeans(data: torch.Tensor, clusters: int, *, max_iter: int = 100, seed: int = 0) -> Tuple[torch.Tensor, torch.Tensor]:
    n_samples = data.shape[0]
    if clusters >= n_samples:
        assignments = torch.arange(n_samples)
        centroids = data.clone()
        return assignments, centroids

    generator = torch.Generator().manual_seed(seed)
    perm = torch.randperm(n_samples, generator=generator)
    centroids = data[perm[:clusters]].clone()

    for _ in range(max_iter):
        distances = _pairwise_distances(data, centroids)
        assignments = distances.argmin(dim=1)
        new_centroids = torch.zeros_like(centroids)
        for idx in range(clusters):
            members = data[assignments == idx]
            if members.nelement() == 0:
                new_centroids[idx] = centroids[idx]
            else:
                new_centroids[idx] = members.mean(dim=0)
        if torch.allclose(new_centroids, centroids, atol=1e-5):
            centroids = new_centroids
            break
        centroids = new_centroids

    distances = _pairwise_distances(data, centroids)
    assignments = distances.argmin(dim=1)
    return assignments, centroids


def _pairwise_distances(data: torch.Tensor, centroids: torch.Tensor) -> torch.Tensor:
    # Using (a - b)^2 = a^2 + b^2 - 2ab
    data_sq = (data ** 2).sum(dim=1, keepdim=True)
    cent_sq = (centroids ** 2).sum(dim=1).unsqueeze(0)
    distances = data_sq + cent_sq - 2 * data @ centroids.t()
    return torch.clamp(distances, min=0.0)


def _top_terms_from_vector(vector: torch.Tensor, vocab: List[str], limit: int) -> List[Tuple[str, float]]:
    if vector.ndim != 1:
        vector = vector.squeeze(0)
    values, indices = torch.topk(vector, k=min(limit, vector.numel()))
    results: List[Tuple[str, float]] = []
    for score, idx in zip(values.tolist(), indices.tolist()):
        if score <= 0:
            continue
        results.append((vocab[idx], float(score)))
    return results


def render_report(summary: Dict[str, Any]) -> str:
    lines = [
        f"Reflections analyzed: {summary['entries']}",
        f"Vocabulary size: {len(summary['vocabulary'])}",
        "",
    ]
    for cluster in summary["clusters"]:
        label = cluster["label"]
        size = cluster["size"]
        lines.append(f"Cluster {label} | entries={size}")
        if cluster["top_terms"]:
            terms = ", ".join(f"{term} ({score:.3f})" for term, score in cluster["top_terms"][:8])
            lines.append(f"  top terms: {terms}")
        for entry in cluster["entries"]:
            meta = []
            if entry.get("timestamp"):
                meta.append(entry["timestamp"])
            if entry.get("agent"):
                meta.append(entry["agent"])
            header = " | ".join(meta) or f"entry #{entry['index']}"
            snippet = (entry.get("summary") or "").strip()
            if len(snippet) > 80:
                snippet = snippet[:77] + "..."
            lines.append(f"    - {header}: {snippet}")
            if entry["top_terms"]:
                lines.append(
                    "      terms: " + ", ".join(entry["top_terms"])
                )
        lines.append("")
    return "\n".join(lines).strip()


__all__ = ["analyze_reflections", "render_report"]

