"""
Search API

Minimalistic Agentic RAG Q&A service using IBM Watsonx and LangGraph.
"""

import os
from pathlib import Path
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from dotenv import load_dotenv
import ibm_db_dbi

# LangGraph imports
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_ibm import ChatWatsonx
from langchain_community.embeddings import LlamaCppEmbeddings
from langchain_db2.db2vs import DB2VS
from langchain.tools import tool

# Load .env from parent directory
parent_dir = Path(__file__).parent.parent
load_dotenv(parent_dir / ".env")

# Global variables
llm = None

# How many times a rejected retrieval may rewrite the question and try again
MAX_REWRITES = 2
NO_ANSWER = "The ingested documents do not answer this question."

# ============================================================================
# DATA MODELS
# ============================================================================

class SearchRequest(BaseModel):
    """Request model for search API"""
    query: str = Field(..., description="User's search query", min_length=1)
    table_name: str = Field(default="AI_KNOWLEDGE", description="Vector database table to search")

class SearchResponse(BaseModel):
    """Response model for search API"""
    success: bool
    answer: str

class SearchState(MessagesState):
    """Graph state: the conversation, plus how often the question was rewritten"""
    rewrites: int

class GradeDocuments(BaseModel):
    """Grade documents using a binary score for relevance check."""
    binary_score: str = Field(description="Relevance score: 'yes' if relevant, or 'no' if not relevant")

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_db_connection():
    """Connect to IBM DB2 database"""
    conn_str = f"DATABASE={os.getenv('DB_NAME')};hostname={os.getenv('DB_HOST')};port={os.getenv('DB_PORT')};protocol={os.getenv('DB_PROTOCOL')};uid={os.getenv('DB_USER')};pwd={os.getenv('DB_PASSWORD')}"
    try:
        return ibm_db_dbi.connect(conn_str, '', '')
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection failed: {str(e)}")

def get_embeddings():
    """Load Granite embedding model"""
    parent_dir = Path(__file__).parent.parent
    model_path = parent_dir / "models" / "granite-embedding-30m-english-Q6_K.gguf"
    
    if model_path.exists():
        return LlamaCppEmbeddings(model_path=str(model_path))
    
    raise FileNotFoundError("Embedding model not found in ../models/ directory")

def make_retriever_tool(table_name: str):
    """Build the retrieval tool for one vector table"""

    @tool
    def retriever_tool(query: str) -> str:
        """Retrieve relevant documents from vector database"""
        connection = get_db_connection()
        try:
            vectorstore = DB2VS(
                client=connection,
                table_name=table_name,
                embedding_function=get_embeddings()
            )
            docs = vectorstore.similarity_search(query, k=3)
        finally:
            connection.close()

        if not docs:
            return "No relevant documents found."

        return "\n\n".join([f"Document {i+1}:\n{doc.page_content}" for i, doc in enumerate(docs)])

    return retriever_tool

# ============================================================================
# WORKFLOW NODES
# ============================================================================

def grade_documents(state: SearchState) -> Literal["generate_answer", "rewrite_question", "give_up"]:
    """Grade document relevance"""
    question = state["messages"][0].content
    context = state["messages"][-1].content
    
    prompt = f"Grade relevance of document to question. Document: {context}\nQuestion: {question}\nRelevant? Answer 'yes' or 'no'."
    
    response = llm.with_structured_output(GradeDocuments).invoke([{"role": "user", "content": prompt}])
    
    if response.binary_score == "yes":
        return "generate_answer"
    return "rewrite_question" if state["rewrites"] < MAX_REWRITES else "give_up"

def rewrite_question(state: SearchState):
    """Rewrite the question for better retrieval"""
    question = state["messages"][0].content
    prompt = f"Rewrite this question for better search results: {question}"
    
    response = llm.invoke([{"role": "user", "content": prompt}])
    return {"messages": [{"role": "user", "content": response.content}], "rewrites": state["rewrites"] + 1}

def generate_answer(state: SearchState):
    """Generate final answer"""
    question = state["messages"][0].content
    context = state["messages"][-1].content
    prompt = f"Answer this question using the context. Keep it concise.\nQuestion: {question}\nContext: {context}"
    
    response = llm.invoke([{"role": "user", "content": prompt}])
    return {"messages": [response]}

def give_up(state: SearchState):
    """Stop after MAX_REWRITES instead of answering from irrelevant documents"""
    return {"messages": [{"role": "assistant", "content": NO_ANSWER}]}

def build_graph(table_name: str):
    """Build the workflow graph over one vector table"""
    retriever_tool = make_retriever_tool(table_name)

    def generate_query_or_respond(state: SearchState):
        """Decide whether to retrieve documents or respond directly"""
        response = llm.bind_tools([retriever_tool]).invoke(state["messages"])
        return {"messages": [response]}

    workflow = StateGraph(SearchState)

    workflow.add_node(generate_query_or_respond)
    workflow.add_node("retrieve", ToolNode([retriever_tool]))
    workflow.add_node(rewrite_question)
    workflow.add_node(generate_answer)
    workflow.add_node(give_up)

    workflow.add_edge(START, "generate_query_or_respond")
    workflow.add_conditional_edges("generate_query_or_respond", tools_condition, {"tools": "retrieve", END: END})
    workflow.add_conditional_edges("retrieve", grade_documents)
    workflow.add_edge("rewrite_question", "generate_query_or_respond")
    workflow.add_edge("generate_answer", END)
    workflow.add_edge("give_up", END)

    return workflow.compile()

def initialize_components():
    """Initialize LLM and graph"""
    global llm
    
    # Test Watsonx connection
    try:
        llm = ChatWatsonx(
            url="https://us-south.ml.cloud.ibm.com",
            apikey=os.getenv("WATSONX_APIKEY"),
            model_id="ibm/granite-4-h-small",
            project_id=os.getenv("WATSONX_PROJECT"),
            params={"temperature": 0}
        )
        
        # Test connection with a simple call
        test_response = llm.invoke([{"role": "user", "content": "Hello"}])
        
    except Exception as e:
        raise e

# ============================================================================
# FASTAPI APPLICATION
# ============================================================================

app = FastAPI(
    title="Search API",
    version="1.0.0",
    description="Minimalistic Agentic RAG Q&A service"
)

@app.on_event("startup")
async def startup_event():
    """Initialize components on startup"""
    initialize_components()

@app.post("/search", response_model=SearchResponse)
async def search(request: SearchRequest):
    """Perform intelligent search using Agentic RAG"""
    try:
        if llm is None:
            raise HTTPException(status_code=503, detail="Service not initialized")
        
        state = build_graph(request.table_name).invoke(
            {"messages": [{"role": "user", "content": request.query}], "rewrites": 0}
        )
        final_answer = state["messages"][-1].content

        if not final_answer:
            raise HTTPException(status_code=500, detail="No answer generated")
        
        return SearchResponse(success=True, answer=final_answer)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    status = {"service": "Search API"}
    
    # Check LLM
    try:
        if llm is not None:
            test_response = llm.invoke([{"role": "user", "content": "test"}])
            status["watsonx"] = "healthy"
        else:
            status["watsonx"] = "not_initialized"
    except Exception as e:
        status["watsonx"] = f"error: {str(e)}"
    
    # Check database
    try:
        conn = get_db_connection()
        conn.close()
        status["database"] = "healthy"
    except Exception as e:
        status["database"] = f"error: {str(e)}"
    
    # Check embeddings
    try:
        embeddings = get_embeddings()
        status["embeddings"] = "healthy"
    except Exception as e:
        status["embeddings"] = f"error: {str(e)}"
    
    # Overall status
    if all(not str(v).startswith(("error", "not_initialized")) for v in status.values() if v != "Search API"):
        status["status"] = "healthy"
    else:
        status["status"] = "unhealthy"
    
    return status

@app.get("/test-retrieval")
async def test_retrieval():
    """Test document retrieval without full workflow"""
    try:
        test_query = "test query"
        result = make_retriever_tool("AI_KNOWLEDGE").invoke({"query": test_query})
        return {"success": True, "retrieved_docs": result}
    except Exception as e:
        return {"success": False, "error": str(e)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8002)