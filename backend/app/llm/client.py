"""One place to create the chat model (Gemini via LangChain). Swap provider here only."""
from functools import lru_cache
from pathlib import Path

from app import config

PROMPT_DIR = Path(__file__).parent / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.txt").read_text(encoding="utf-8")


@lru_cache
def get_llm():
    """Chat model at temperature 0, or None if no API key (pipeline then uses fallbacks)."""
    if not config.GEMINI_API_KEY:
        return None
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(
        model=config.LLM_MODEL,
        google_api_key=config.GEMINI_API_KEY,
        temperature=0,
        max_retries=2,
        timeout=60,
    )


def structured(schema):
    """Model whose output is parsed and validated into `schema` (a Pydantic class)."""
    llm = get_llm()
    return None if llm is None else llm.with_structured_output(schema)