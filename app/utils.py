import tiktoken
from typing import List, Dict

def get_token_encoder(model_name: str = "gpt-3.5-turbo"):
    try:
        return tiktoken.encoding_for_model(model_name)
    except Exception:
        return tiktoken.get_encoding("cl100k_base")

encoder = get_token_encoder()

def count_tokens(text: str) -> int:
    return len(encoder.encode(text))

def prune_chat_history_by_tokens(chat_history: List[Dict], max_total_tokens: int = 2000) -> List[Dict]:
    """Trim chat history to stay within token limit."""
    if not chat_history:
        return []
    token_counts = [count_tokens(turn["content"]) for turn in chat_history]
    pruned, total = [], 0
    for turn, count in zip(reversed(chat_history), reversed(token_counts)):
        if total + count > max_total_tokens:
            break
        pruned.append(turn)
        total += count
    pruned.reverse()
    return pruned
