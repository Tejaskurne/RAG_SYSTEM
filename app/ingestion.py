import os
import uuid
import datetime
import threading
import time
import streamlit as st
from langchain_community.document_loaders import PyMuPDFLoader, Docx2txtLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.embeddings import HuggingFaceEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct



# Auto-deletion logic (runs in background)

def schedule_collection_deletion(client, collection_name, delay_minutes=90):
    """Delete the given Qdrant collection after a delay (default: 1.5 hours)."""
    def delete_after_delay():
        time.sleep(delay_minutes * 60)
        try:
            client.delete_collection(collection_name=collection_name)
            print(f"🧹 Auto-deleted old collection: {collection_name}")
        except Exception as e:
            print(f"⚠️ Could not delete collection {collection_name}: {e}")

    threading.Thread(target=delete_after_delay, daemon=True).start()


# Document processing and ingestion

def load_and_process_files(file_paths):
    documents = []
    for file_path in file_paths:
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            loader = PyMuPDFLoader(file_path)
        elif ext == ".docx":
            loader = Docx2txtLoader(file_path)
        else:
            print(f"⚠️ Skipping unsupported file: {file_path}")
            continue
        docs = loader.load()
        for d in docs:
            d.metadata["source"] = os.path.basename(file_path)
        documents.extend(docs)
    return documents


def chunk_documents(documents, chunk_size=800, chunk_overlap=150):
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return splitter.split_documents(documents)


# Embed and upload 

def embed_and_upload_to_qdrant(docs, qdrant_url, qdrant_api_key, base_collection="rag_documents"):
    """Embed and upload documents, creating new collection if none active, otherwise appending."""
    embedding_model = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
    client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key)
    vector_size = len(embedding_model.embed_query("test"))

    # 🧠 Check for active collection (reuse or create)
    active_collection = st.session_state.get("active_collection")

    if active_collection and client.collection_exists(active_collection):
        collection_name = active_collection
        print(f"📎 Appending to existing collection: {collection_name}")
    else:
        # Create a new collection for this run
        collection_name = f"{base_collection}_{uuid.uuid4().hex[:8]}"
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )
        st.session_state["active_collection"] = collection_name
        print(f"🆕 Created new collection: {collection_name}")

        # Auto-schedule deletion of older collections (previous runs)
        collections = [c.name for c in client.get_collections().collections]
        for c in collections:
            if c.startswith(base_collection) and c != collection_name:
                schedule_collection_deletion(client, c, delay_minutes=90)

    # Embed and upload documents
    points = []
    for d in docs:
        vector = embedding_model.embed_query(d.page_content)
        payload = {
            "text": d.page_content,
            "source": d.metadata.get("source", "unknown"),
            "timestamp": str(datetime.datetime.now())
        }
        points.append(PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload))

    client.upsert(collection_name=collection_name, points=points)
    print(f"✅ Uploaded {len(points)} chunks to {collection_name}")

    return collection_name
