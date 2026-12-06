"""Finding entities that are *like* the query when there is no exact match.

Two kinds of "like":
- fuzzy:    spelt almost the same ("Kuala Lumpr" -> "Kuala Lumpur"); catches typos
            and OCR mistakes. Uses edit-distance similarity (RapidFuzz).
- semantic: means something close ("Johor Bahru" -> "Kuala Lumpur"); uses
            sentence-embedding cosine similarity (Sentence-Transformers).
"""

from __future__ import annotations

import numpy as np

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class Embedder:
    """Turns text into unit-length vectors. The model loads on first use."""

    def __init__(self, model_name: str = MODEL_NAME):
        self.model_name = model_name
        self._model = None

    def encode(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        vectors = self._model.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True)
        return vectors.astype(np.float32)


def fuzzy_matches(query: str, candidates: list[str], min_score: float = 85, limit: int = 5):
    """Candidates spelt like the query, as (candidate, score 0-100), best first."""
    from rapidfuzz import fuzz, process

    found = process.extract(query, candidates, scorer=fuzz.ratio, score_cutoff=min_score, limit=limit)
    return [(candidate, score) for candidate, score, _ in found]


def semantic_matches(query_vec: np.ndarray, keys: list, matrix: np.ndarray,
                     top_k: int = 3, min_score: float = 0.3, margin: float = 0.15):
    """Keys whose vectors are closest to the query vector, as (key, cosine), best first.

    Keeps at most `top_k`, each at least `min_score` and within `margin` of the best,
    so one good match isn't padded out with unrelated ones.
    """
    if not keys:
        return []
    scores = matrix @ query_vec  # vectors are unit length, so dot product = cosine
    best = np.argsort(-scores)[:top_k]
    floor = max(min_score, float(scores[best[0]]) - margin)
    return [(keys[i], float(scores[i])) for i in best if scores[i] >= floor]
