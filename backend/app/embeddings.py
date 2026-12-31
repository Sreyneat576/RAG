"""Turns a question into a vector (1,024 numbers) with BGE-M3."""

import ollama
from pgvector import Vector

from . import config


def embed(text: str) -> Vector:
    return Vector(ollama.embed(model=config.EMBEDDING_MODEL, input=text, keep_alive=-1).embeddings[0])
