import os, uuid, datetime
from langchain_community.document_loaders import PyMuPDFLoader, Docx2txtLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.embeddings import HuggingFaceEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct

def load_and_process_files(file_paths):
    """Load text from PDF/DOCX files."""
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

def embed_and_upload_to_qdrant(docs, qdrant_url, qdrant_api_key, collection_name):
    """Embed and upload document chunks to Qdrant Cloud."""
    embedding_model = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
    client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key)
    vector_size = len(embedding_model.embed_query("test"))
    existing = [c.name for c in client.get_collections().collections]

    if collection_name not in existing:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )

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
    print(f"✅ Uploaded {len(points)} chunks to Qdrant collection '{collection_name}'")
