"""Settings from the .env file. An empty value means: use the default here."""

import os


def _number(name: str, default: float) -> float:
    return float(os.environ.get(name) or default)


LLM_MODEL = os.environ.get("LLM_MODEL") or "qwen3.5:4b"
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL") or "bge-m3-cpu"
LLM_CONTEXT_TOKENS = int(_number("LLM_CONTEXT_TOKENS", 4096))
LLM_MAX_ANSWER_TOKENS = int(_number("LLM_MAX_ANSWER_TOKENS", 200))
LLM_TEMPERATURE = _number("LLM_TEMPERATURE", 0)
DETAILS_TOKENS = 110  # one or two extra sentences
GENERAL_ANSWER_TOKENS = 400  # the rules ask for 120 words at most. The rest is room, so that a plan is not cut
LLM_GPU_LAYERS = int(_number("LLM_GPU_LAYERS", 99))  # 99 means all: answers are about twice as fast

RESULTS_PER_SEARCH = int(_number("RESULTS_PER_SEARCH", 20))
PASSAGES_TO_MODEL = int(_number("PASSAGES_TO_MODEL", 5))
RELEVANCE_CUTOFF = _number("RELEVANCE_CUTOFF", 0.30)  # similarity from 0 to 1. Short questions about a form code score only 0.32 to 0.41
GENERAL_FIRST_BELOW = _number("GENERAL_FIRST_BELOW", 0.48)  # questions that the documents answer scored 0.52 or more

MAX_FILE_MB = int(_number("MAX_FILE_MB", 20))
MAX_STORAGE_MB = int(_number("MAX_STORAGE_MB", 2048))
STORAGE_WARNING_PERCENT = int(_number("STORAGE_WARNING_PERCENT", 80))

MAX_QUESTIONS_PER_CHAT = int(_number("MAX_QUESTIONS_PER_CHAT", 30))
MAX_SAVED_CHATS = int(_number("MAX_SAVED_CHATS", 50))

INGEST_URL = os.environ.get("INGEST_URL") or "http://ingest:8100"
