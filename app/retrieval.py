import os
import textwrap
from typing import List, Dict, Tuple
from qdrant_client import QdrantClient
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from app.utils import prune_chat_history_by_tokens
import streamlit as st

SYSTEM_PROMPT = textwrap.dedent("""
You are a helpful assistant. Use only the provided documents and chat context.
If the answer isn't in the data, say "I don't know based on the provided documents."
""").strip()


class RAGPipeline:
    def __init__(self):
        self.qdrant = QdrantClient(url=os.getenv("QDRANT_URL"), api_key=os.getenv("QDRANT_API_KEY"))
        self.embed_model = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
        self.llm = ChatGroq(model="openai/gpt-oss-20b", temperature=0, api_key=os.getenv("GROQ_API_KEY"))
        self.collection = st.session_state.get("active_collection", os.getenv("COLLECTION_NAME", "rag_documents"))

    def retrieve(self, query: str, k: int = 5) -> Tuple[List[Dict], float]:
        qvec = self.embed_model.embed_query(query)
        results = self.qdrant.search(collection_name=self.collection, query_vector=qvec, limit=k)
        chunks, scores = [], []
        for r in results:
            payload = r.payload or {}
            chunks.append({
                "text": payload.get("text", ""),
                "source": payload.get("source", "unknown"),
                "score": float(r.score)
            })
            scores.append(float(r.score))
        conf = sum(scores) / len(scores) if scores else 0.0
        return chunks, conf

    def build_prompt(self, user_query: str, chat_history: List[Dict], chunks: List[Dict]) -> List:
        pruned = prune_chat_history_by_tokens(chat_history, 2000)
        history_text = "\n".join([f"{t['role'].capitalize()}: {t['content']}" for t in pruned])
        retrieved_text = "\n\n".join([f"[{c['source']}] {c['text']}" for c in chunks])
        system = SystemMessage(content=SYSTEM_PROMPT)
        human = HumanMessage(content=f"Conversation:\n{history_text}\n\nDocuments:\n{retrieved_text}\n\nUser Question:\n{user_query}")
        return [system, human]

    def answer(self, query: str, chat_history: List[Dict]) -> Dict:
        retrieved, confidence = self.retrieve(query)
        messages = self.build_prompt(query, chat_history, retrieved)
        response = self.llm.invoke(messages)
        answer = response.content if isinstance(response, AIMessage) else str(response)
        sources = list({c["source"] for c in retrieved})
        return {"answer": answer, "sources": sources, "confidence": confidence}
