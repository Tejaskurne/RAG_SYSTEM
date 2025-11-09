import os
import streamlit as st
from dotenv import load_dotenv
from app.ingestion import load_and_process_files, chunk_documents, embed_and_upload_to_qdrant
from app.retrieval import RAGPipeline

# Load environment variables
load_dotenv()
rag = RAGPipeline()

# ---------------- UI CONFIG ----------------
st.set_page_config(
    page_title="RAG Chatbot — Qdrant + Groq",
    page_icon="🧠",
    layout="wide"
)

# Custom CSS for ChatGPT-like UI
st.markdown("""
<style>
    .stApp {
        background-color: #0E1117;
        color: #FAFAFA;
        font-family: 'Inter', sans-serif;
    }
    .chat-message {
        padding: 0.75rem 1rem;
        margin-bottom: 0.5rem;
        border-radius: 1rem;
        line-height: 1.5;
        max-width: 80%;
        word-wrap: break-word;
    }
    .user-message {
        background-color: #1E1E2E;
        color: #FAFAFA;
        align-self: flex-end;
        text-align: right;
        margin-left: auto;
    }
    .assistant-message {
        background-color: #2B2B3C;
        color: #E3E3E3;
        align-self: flex-start;
    }
    .chat-container {
        display: flex;
        flex-direction: column;
        gap: 10px;
        max-height: 70vh;
        overflow-y: auto;
        padding: 1rem;
        border-radius: 1rem;
        background-color: #12141C;
        margin-bottom: 1rem;
    }
    .send-button button {
        background-color: #2C7BE5;
        color: white;
        border-radius: 0.5rem;
    }
    .send-button button:hover {
        background-color: #1A5AC6;
    }
</style>
""", unsafe_allow_html=True)

# ---------------- STATE INIT ----------------
if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []
if "show_history" not in st.session_state:
    st.session_state["show_history"] = False

# ---------------- SIDEBAR ----------------
with st.sidebar:
    st.title("📂 Document Ingestion")
    uploaded_files = st.file_uploader(
        "Upload PDFs or DOCXs", accept_multiple_files=True, type=["pdf", "docx"]
    )

    if st.button("Index Documents"):
        if uploaded_files:
            os.makedirs("temp", exist_ok=True)
            with st.spinner("Processing and uploading to Qdrant..."):
                paths = []
                for f in uploaded_files:
                    p = os.path.join("temp", f.name)
                    with open(p, "wb") as file:
                        file.write(f.getbuffer())
                    paths.append(p)

                docs = load_and_process_files(paths)
                chunks = chunk_documents(docs)
                embed_and_upload_to_qdrant(
                    chunks,
                    os.getenv("QDRANT_URL"),
                    os.getenv("QDRANT_API_KEY"),
                    os.getenv("COLLECTION_NAME"),
                )
            st.success(f"✅ Indexed {len(chunks)} chunks to Qdrant!")
        else:
            st.warning("Please upload at least one file.")

    st.markdown("---")
    if st.button("🧾 Show Chat History"):
        st.session_state["show_history"] = not st.session_state["show_history"]

    if st.button("🗑️ Clear Chat"):
        st.session_state["chat_history"] = []
        st.success("Chat history cleared!")

# ---------------- MAIN UI ----------------
st.title("🧠 RAG Chatbot (Qdrant + Groq)")

chat_placeholder = st.container()
user_query = st.chat_input("Type your message and press Enter...")

# Handle new message
if user_query:
    st.session_state["chat_history"].append({"role": "user", "content": user_query})

    with st.spinner("Thinking..."):
        response = rag.answer(user_query, st.session_state["chat_history"])
        assistant_reply = response["answer"]
        sources = response["sources"]

    # Store assistant message in chat history
    st.session_state["chat_history"].append({"role": "assistant", "content": assistant_reply})

    # Display last user and assistant messages only (no rebuild)
    with chat_placeholder:
        user_msg = f"<div class='chat-message user-message'>🧍‍♂️ {user_query}</div>"
        asst_msg = f"<div class='chat-message assistant-message'>🤖 {assistant_reply}</div>"
        st.markdown(f"<div class='chat-container'>{user_msg}{asst_msg}</div>", unsafe_allow_html=True)

        # Show sources below response
        if sources:
            with st.expander("📚 Sources (click to view)"):
                for src in sources:
                    st.markdown(f"- {src}")

# Show chat history only if toggled on
if st.session_state["show_history"]:
    st.markdown("---")
    st.subheader("🧾 Previous Chat History")
    for msg in st.session_state["chat_history"]:
        role = "🧍 You:" if msg["role"] == "user" else "🤖 Assistant:"
        st.markdown(f"**{role}** {msg['content']}")
