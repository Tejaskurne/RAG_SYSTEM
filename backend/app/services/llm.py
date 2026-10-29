from openai import OpenAI

from app.config import settings

BASE_URL = "https://openrouter.ai/api/v1"


def generate(messages: list[dict]) -> str:
    client = OpenAI(
        base_url=BASE_URL, api_key=settings.openrouter_api_key, timeout=60
    )
    response = client.chat.completions.create(
        model=settings.llm_model, messages=messages, temperature=0
    )
    return response.choices[0].message.content or ""
