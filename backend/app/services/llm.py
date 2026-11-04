from openai import OpenAI

from app.config import settings

BASE_URL = "https://openrouter.ai/api/v1"

# One client keeps the TLS connection warm across questions.
client = OpenAI(
    base_url=BASE_URL, api_key=settings.openrouter_api_key, timeout=60
)


def generate(messages: list[dict]) -> str:
    response = client.chat.completions.create(
        model=settings.llm_model, messages=messages, temperature=0
    )
    return response.choices[0].message.content or ""
