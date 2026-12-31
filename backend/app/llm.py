"""Asks the language model on Ollama. Answers come in small pieces, so the page can show them while they are written."""

import logging
import re
from collections.abc import Iterator

import ollama

from . import config, prompt
from .embeddings import embed

log = logging.getLogger("uvicorn.error")
CUT_NOTE = " … (the answer was cut because it reached the length limit)"
gpu_layers: int | None = config.LLM_GPU_LAYERS  # None: Ollama decides


def from_documents(question: str, passages: list[dict]) -> Iterator[str]:
    """Gives no text at all when the passages do not have the answer."""
    if not passages:
        return
    pieces = _unless_not_found(_chat(prompt.build(question, passages), config.LLM_MAX_ANSWER_TOKENS))
    if prompt.OTHER_ALPHABET.search(question):
        # In Khmer the model wrote only "No" about gifts, without a source, and that was wrong. So: no source, no answer.
        text = "".join(pieces)
        pieces = iter([text] if cited_numbers(text, len(passages)) else [])
    yield from pieces


def from_general_knowledge(question: str) -> Iterator[str]:
    """Gives no text at all when the model should not or cannot answer."""
    if _is_general(question):
        yield from _unless_not_found(_chat(prompt.build_general(question), config.GENERAL_ANSWER_TOKENS))


def _is_general(question: str) -> bool:
    """False for questions about the company: their answer must come from the documents. Takes less than a second."""
    if prompt.names_company(question):
        return False
    return "".join(_chat(prompt.build_topic(question), 4)).strip().upper().startswith("GENERAL")


def to_english(question: str) -> str | None:
    """The translation of a question in Khmer, Korean or another alphabet, for a better search. Takes less than a second."""
    if not prompt.OTHER_ALPHABET.search(question):
        return None
    return "".join(_chat(prompt.build_translation(question), 80)).strip().split("\n")[0] or None


def steps(question: str, passages: list[dict], general_first: bool) -> list[tuple[str, Iterator[str]]]:
    """The places to look for the answer, in order. The first one that gives text is used; the others never start."""
    order = [("documents", from_documents(question, passages)), ("general", from_general_knowledge(question))]
    return order[::-1] if general_first else order


def answer(question: str, passages: list[dict]) -> tuple[str, set[int]]:
    """The complete answer from the documents, and the numbers of the passages it cites. Used by the test script."""
    text = "".join(from_documents(question, passages)).strip() or prompt.NOT_FOUND
    return text, cited_numbers(text, len(passages))


def more_details(question: str, answer: str, passages: list[dict]) -> str:
    """One or two extra sentences for an answer from the documents, or no text. The answer itself never changes."""
    # Not from charts: their numbers have lost the link to the years, and the model joined them wrongly.
    cited = {n for n in cited_numbers(answer, len(passages)) if passages[n - 1]["heading"] != "Text in a picture"}
    if not cited or answer.endswith(CUT_NOTE):
        return ""
    text = "".join(_chat(prompt.build_details(question, answer, passages, cited), config.DETAILS_TOKENS))
    sentences = [" ".join(s.split()) for s in re.findall(r".+?(?:\[\d+(?:\s*,\s*\d+)*\][.។\s]*)+", text, re.DOTALL)]
    return " ".join([s for s in sentences if _is_safe_detail(s, answer, passages, cited)][:2])


def _is_safe_detail(sentence: str, answer: str, passages: list[dict], cited: set[int]) -> bool:
    """Every number must be in the cited passages, and the sentence must not only repeat the answer."""
    sources = cited_numbers(sentence, len(passages))
    words = re.sub(r"\[[\d\s,]+\]", "", sentence)
    source_text = " ".join(f"{passages[n - 1]['heading'] or ''} {passages[n - 1]['content']}" for n in sources)
    if _forbids_with_condition(words) or _loses_thousands(words, source_text) or _changes_its_line(words, source_text):
        return False
    long_words = set(re.findall(r"\w{4,}", words.lower()))
    repeated = long_words & set(re.findall(r"\w{4,}", answer.lower()))
    return bool(sources) and sources <= cited and _numbers(words) <= _numbers(source_text) and len(repeated) < 0.7 * len(long_words)


def _forbids_with_condition(sentence: str) -> bool:
    """Such as "do not call if ... has not asked". The small model often turns these around, and the main answer has the rule."""
    forbids = r"\b(?:must not|must (?:also )?avoid|should not|should (?:also )?avoid|may not|cannot|can not|do not|not (?:be )?(?:allowed|permitted)|prohibited|forbidden)\b"
    return bool(re.search(forbids, sentence, re.IGNORECASE) and re.search(r"\b(?:if|unless|except|until|without)\b", sentence, re.IGNORECASE))


def _changes_its_line(sentence: str, source_text: str) -> bool:
    """Compares the sentence with the closest line of the source. True when the sentence

    - lost a limit: "must set this interest rate", but the source says "not exceeding 18%"
    - starts with words from another line: "Internal Audit performs audit trails", but the core banking system does that
    """
    words = [w.lower() for w in re.findall(r"[^\W\d_]{4,}", sentence)]
    lines = [line for line in source_text.split("\n") if line.strip()]
    if not words or not lines or source_text.count("|") > 10:  # tables have no sentences
        return False
    closest = max(lines, key=lambda line: sum(w in line.lower() for w in set(words))).lower()
    limit = r"\b(?:not|no|never|exceed\w*|unless|except|only|up to|at least|less than|more than|minimum|maximum)\b"
    parts = re.split(r"(?<=[.;:])\s+", closest)
    part = max(parts, key=lambda p: sum(w in p for w in set(words)))
    if re.search(r"\b(?:must|shall|should|required?)\b", sentence, re.IGNORECASE) and re.search(limit, part) and not re.search(limit, sentence, re.IGNORECASE):
        return True
    start = words[0]
    return start not in closest and any(start in line.lower() for line in lines)


def _loses_thousands(sentence: str, source_text: str) -> bool:
    """True when the source gives amounts in KHR'000, but the sentence gives one without that unit: 1,000 times too small."""
    unit = r"(?:KHR|riels?)\s*['’‘`]\s*000"
    if not re.search(unit, source_text, re.IGNORECASE) or re.search(r"\bthousands?\b", sentence, re.IGNORECASE):
        return False
    rest = re.sub(unit, "", sentence, flags=re.IGNORECASE)
    if re.search(r"KHR|\briels?\b|៛", rest, re.IGNORECASE):
        return True
    # A large amount without any currency can also come from a KHR'000 column.
    return rest == sentence and bool(re.search(r"\d,\d{3}", rest)) and not re.search(r"USD|\$|dollar", rest, re.IGNORECASE)


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", text)}


def cited_numbers(text: str, passages: int) -> set[int]:
    groups = re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", text)
    return {n for group in groups for n in map(int, group.split(",")) if 1 <= n <= passages}


def is_ready() -> bool:
    loaded = {model.model for model in ollama.ps().models}
    return {_full_name(config.LLM_MODEL), _full_name(config.EMBEDDING_MODEL)} <= loaded


def warm_up() -> None:
    """Loads both models, so that nobody waits for it. Loading takes 10 to 30 seconds."""
    embed("ready")
    for _ in _chat([{"role": "system", "content": prompt.RULES}, {"role": "user", "content": "ready"}], 1):
        pass


def _full_name(model: str) -> str:
    return model if ":" in model else f"{model}:latest"


def _unless_not_found(pieces: Iterator[str]) -> Iterator[str]:
    """Holds the first words back until it is clear that the answer is not just "Not found"."""
    start = ""
    waiting = True
    for piece in pieces:
        if not waiting:
            yield piece
            continue
        start += piece
        letters = re.sub(r"[\W\d_]", "", start.lower())
        if not "notfound".startswith(letters):
            waiting = False
            yield start.lstrip()


def _chat(messages: list[dict], max_tokens: int) -> Iterator[str]:
    global gpu_layers
    try:
        yield from _stream(messages, max_tokens)
    except ollama.ResponseError as error:
        if gpu_layers is None:
            raise
        # Another program may be using the graphics card. Slower, but it works.
        log.warning("The model does not fit on the graphics card (%s). Ollama now decides how much to put there.", error)
        gpu_layers = None
        yield from _stream(messages, max_tokens)


def _stream(messages: list[dict], max_tokens: int) -> Iterator[str]:
    # The same options every time: other options would make Ollama load the model again.
    options = {"temperature": config.LLM_TEMPERATURE, "num_ctx": config.LLM_CONTEXT_TOKENS, "num_predict": max_tokens}
    if gpu_layers is not None:
        options["num_gpu"] = gpu_layers
    part = None
    for part in ollama.chat(
        model=config.LLM_MODEL,
        messages=messages,
        think=False if config.LLM_MODEL.startswith("qwen3.5") else None,
        options=options,
        keep_alive=-1,  # stays in memory
        stream=True,
    ):
        if part.message.content:
            yield part.message.content
    if part is None or max_tokens == 1:
        return
    log.info("model read %s tokens and wrote %s", part.prompt_eval_count, part.eval_count)
    if (part.prompt_eval_count or 0) + max_tokens >= config.LLM_CONTEXT_TOKENS:
        log.warning("The text sent to the model is close to its limit, so a part may have been cut")
    if part.done_reason == "length":
        yield CUT_NOTE
