import os
import streamlit as st
from dotenv import load_dotenv
from app.ingestion import load_and_process_files, chunk_documents, embed_and_upload_to_qdrant
from app.retrieval import RAGPipeline

load_dotenv()

st.set_page_config(page_title="RAG Chatbot", page_icon="🧠", layout="wide")

# Initialize session state
if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []
if "active_collection" not in st.session_state:
    st.session_state["active_collection"] = None

# ---------------- Custom UI ----------------
st.markdown("""
<style>
    .stApp { background-color: #0E1117; color: #FAFAFA; font-family: 'Inter', sans-serif; }
    .chat-container { display: flex; flex-direction: column; gap: 10px; max-height: 70vh;
                      overflow-y: auto; padding: 1rem; border-radius: 1rem;
                      background-color: #12141C; margin-bottom: 1rem; }
    .chat-message { padding: 0.75rem 1rem; border-radius: 1rem; line-height: 1.5; max-width: 80%; word-wrap: break-word; }
    .user-message { background-color: #1E1E2E; color: #FAFAFA; align-self: flex-end; text-align: right; margin-left: auto; }
    .assistant-message { background-color: #2B2B3C; color: #E3E3E3; align-self: flex-start; }
</style>
""", unsafe_allow_html=True)

# ---------------- Sidebar ----------------
with st.sidebar:
    st.title("📂 Document Uploader")
    uploaded_files = st.file_uploader("Upload PDFs or DOCXs", accept_multiple_files=True, type=["pdf", "docx"])

    if st.button("Submit document"):
        if uploaded_files:
            os.makedirs("temp", exist_ok=True)
            with st.spinner("Processing....."):
                paths = []
                for f in uploaded_files:
                    p = os.path.join("temp", f.name)
                    with open(p, "wb") as file:
                        file.write(f.getbuffer())
                    paths.append(p)

                docs = load_and_process_files(paths)
                chunks = chunk_documents(docs)

                new_collection = embed_and_upload_to_qdrant(
                    chunks,
                    os.getenv("QDRANT_URL"),
                    os.getenv("QDRANT_API_KEY"),
                    os.getenv("COLLECTION_NAME"),
                )
                st.session_state["active_collection"] = new_collection
                st.success(f"✅ Indexed {len(chunks)} chunks into collection: {new_collection}")
        else:
            st.warning("Please upload at least one file.")

    st.markdown("---")
    if st.button("🗑️ Clear Chat"):
        st.session_state["chat_history"] = []
        st.success("Chat cleared!")

# ---------------- Main Chat ----------------
st.title("🧠 RAG Chatbot")
chat_placeholder = st.container()
user_query = st.chat_input("Type your message and press Enter...")

if user_query:
    st.session_state["chat_history"].append({"role": "user", "content": user_query})
    rag = RAGPipeline()
    with st.spinner("Thinking..."):
        response = rag.answer(user_query, st.session_state["chat_history"])
        reply = response["answer"]
        sources = response["sources"]

    st.session_state["chat_history"].append({"role": "assistant", "content": reply})

    with chat_placeholder:
        user_msg = f"<div class='chat-message user-message'>🧍‍♂️ {user_query}</div>"
        asst_msg = f"<div class='chat-message assistant-message'>🤖 {reply}</div>"
        st.markdown(f"<div class='chat-container'>{user_msg}{asst_msg}</div>", unsafe_allow_html=True)

        if sources:
            with st.expander("📚 Sources (click to view)"):
                for src in sources:
                    st.markdown(f"- {src}")
