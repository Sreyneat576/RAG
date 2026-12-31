"""Fixed replies to greetings and questions about the assistant. No search and no model, so they are instant."""

import re
from collections.abc import Callable

MAX_NAMES = 10

ABOUT_ME = (
    "I'm your document assistant. Ask me about the documents that were added here, and I'll show you where I found the answer. "
    "You can also ask me general questions, for example to explain an idea or make a plan. I'll tell you when an answer is not from your documents."
)
# {documents} becomes the list of files that are in the app now.
WHAT_TO_ASK = (
    "You can ask me two kinds of questions:\n\n"
    "**1. About your documents.** I answer from these files and show you the source:\n{documents}\n"
    "For example, ask about a rule, a fee, a date or a form in one of them.\n\n"
    "**2. General questions.** I can explain an idea, make a simple plan, or help you write an email. "
    "For example: \"What is inflation?\" or \"Make a plan to learn Excel\".\n\n"
    "Tip: I don't remember earlier questions, so please write the full question each time."
)
START = r"(hello |hi |hey |ok |okay |so |and |please )*"
REPLIES = [
    # What can I ask you? / What question that I can ask you? / Give me some example questions
    (START + r"(what|which)( (kinds?|types?|sorts?) of)?( (questions?|things?|topics?))?( (that|which))? "
     r"((can|could|should|may|do) i|i (can|could|should|may)) ask( to)?( you)?( (about|here|for|now))*", WHAT_TO_ASK),
    (START + r"((can|could) you )?(give|show|tell|suggest)( me)?( (some|a few|an|the))? (examples?|sample)( of)?( questions?)?( (to|i can) ask( you)?)?", WHAT_TO_ASK),
    (START + r"what (can|could|do) you (do|answer|know|help)( (for )?me)?( with| about)?", WHAT_TO_ASK),
    (START + r"(how (can|could|do) you help( me)?|(can|could) you help me|help( me)?|how (do|can) (i|you) (use|work)( (this|you|it))?|how does (this|it) work)", WHAT_TO_ASK),
    # Which documents do you have?
    (START + r"(what|which) (documents?|files?) ((do|can) (you|i|we) (have|use|search|read|ask about)|are (there|here|available|added))( (here|now))?", WHAT_TO_ASK),
    (START + r"(list|show)( me)?( all)?( (the|your|my))? (documents|files)", WHAT_TO_ASK),
    (r"(hello|hi|hey|hiya|good (morning|afternoon|evening|day))( there| everyone| team)?|សួស្តី|សួស្ដី|ជំរាបសួរ|안녕|안녕하세요",
     "Hello! Nice to see you. What can I help you with today?"),
    (r"(hello |hi |hey )?how are you( doing)?( today)?", "I'm doing well, thank you! What would you like to know?"),
    (r"(hello |hi |hey )?(who|what) (are|r) (you|u)|what is your name|whats your name|introduce yourself|tell me about yourself", ABOUT_ME),
    (r"(ok |okay )?(thanks|thank you|thank u|thx|អរគុណ|감사합니다)( so much| very much| a lot)?", "You're welcome! Ask me any time."),
    (r"(good ?bye|bye|bye bye|see you|good night)( later| tomorrow)?", "Goodbye! Have a nice day."),
]


def reply(text: str, file_names: Callable[[], list[str]]) -> str | None:
    """Only when the whole message is small talk. "Hello, what is the late fee?" is a normal question."""
    words = " ".join(re.sub(r"['’]", "", re.sub(r"[.,!?~។]", " ", text.lower())).split())
    answer = next((answer for pattern, answer in REPLIES if re.fullmatch(pattern, words)), None)
    if answer and "{documents}" in answer:
        names = file_names()
        lines = [f"- {name}" for name in names[:MAX_NAMES]]
        if len(names) > MAX_NAMES:
            lines.append(f"- and {len(names) - MAX_NAMES} more, see the Documents page")
        answer = answer.replace("{documents}", "\n".join(lines) or "(No documents yet. Add one on the Documents page.)")
    return answer
