"""Motor de recuperación vectorial en memoria usando similitud coseno con NumPy."""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class RetrievedChunk:
    id: str
    source: str
    doc_title: str
    section: str
    text: str
    score: float


class VectorIndex:
    """Índice vectorial liviano en RAM con embeddings pre-normalizados (norma L2 = 1)."""

    def __init__(self, index_path: Path) -> None:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
        self.embedding_model: str = raw["embedding_model"]
        self.embedding_dim: int = int(raw["embedding_dim"])
        self._chunks: list[dict] = raw["chunks"]

        matrix = np.array([c["embedding"] for c in self._chunks], dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        self._norm_matrix = matrix / np.maximum(norms, 1e-10)

    @property
    def size(self) -> int:
        return len(self._chunks)

    def search(
        self,
        query_embedding: list[float],
        top_k: int = 4,
        min_score: float = 0.30,
    ) -> list[RetrievedChunk]:
        """Devuelve los top_k chunks más similares por producto punto (similitud coseno)."""
        q = np.array(query_embedding, dtype=np.float32)
        q_norm = q / max(float(np.linalg.norm(q)), 1e-10)
        scores = self._norm_matrix @ q_norm

        top_indices = np.argsort(scores)[::-1][:top_k]
        results: list[RetrievedChunk] = []
        for idx in top_indices:
            score = float(scores[idx])
            if score < min_score:
                continue
            chunk = self._chunks[int(idx)]
            results.append(
                RetrievedChunk(
                    id=chunk["id"],
                    source=chunk["source"],
                    doc_title=chunk["doc_title"],
                    section=chunk["section"],
                    text=chunk["text"],
                    score=round(score, 4),
                )
            )
        return results
