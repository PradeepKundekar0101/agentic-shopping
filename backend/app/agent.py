import os
from collections.abc import AsyncIterator

# Langfuse already records each call through LangChain; the Anthropic SDK's own
# OpenTelemetry span would show every call twice.
os.environ.setdefault("ANTHROPIC_OPEN_TELEMETRY", "false")

from langchain_anthropic import ChatAnthropic  # noqa: E402
from langfuse.langchain import CallbackHandler  # noqa: E402
from langgraph.graph import END, START, MessagesState, StateGraph  # noqa: E402

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")

llm = ChatAnthropic(
    model=MODEL,
    max_tokens=16000,
    # If Claude declines (refusal), the API retries on a fallback model in the same call.
    betas=["server-side-fallback-2026-07-01"],
    model_kwargs={"fallbacks": "default"},
)


def call_model(state: MessagesState):
    return {"messages": [llm.invoke(state["messages"])]}


builder = StateGraph(MessagesState)
builder.add_node("model", call_model)
builder.add_edge(START, "model")
builder.add_edge("model", END)
graph = builder.compile()


def callbacks() -> list:
    # Langfuse reads LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_BASE_URL from env.
    return [CallbackHandler()] if os.getenv("LANGFUSE_PUBLIC_KEY") else []


async def stream(content: str | list[dict]) -> AsyncIterator[str | dict]:
    """Stream the reply as text tokens. `content` is a string or Anthropic content blocks."""
    async for chunk, meta in graph.astream(
        {"messages": [("user", content)]},
        config={"callbacks": callbacks()},
        stream_mode="messages",
    ):
        if meta.get("langgraph_node") != "model":
            continue
        if chunk.text:
            yield chunk.text
        if chunk.response_metadata.get("stop_reason") == "refusal":
            yield {"type": "error", "message": "Claude declined this request."}
