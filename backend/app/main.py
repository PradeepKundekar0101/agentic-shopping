import base64
import os
from typing import Annotated

from dotenv import load_dotenv

load_dotenv()  # before app imports so SDKs see env vars

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from app import agent  # noqa: E402
from app.db import get_supabase  # noqa: E402
from app.streaming import sse_response  # noqa: E402

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}  # what Claude accepts
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # Claude API per-image limit
MAX_IMAGES = 4  # keeps the base64 request under the API's 32 MB limit

app = FastAPI(title="Vision Hack API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "supabase": get_supabase() is not None,
        "anthropic": bool(os.getenv("ANTHROPIC_API_KEY")),
        "langfuse": bool(os.getenv("LANGFUSE_PUBLIC_KEY")),
        "model": agent.MODEL,
    }


async def image_block(file: UploadFile) -> dict:
    if file.content_type not in IMAGE_TYPES:
        raise HTTPException(415, f"{file.filename}: use JPEG, PNG, WebP or GIF")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, f"{file.filename}: images must be 5 MB or smaller")
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": file.content_type,
            "data": base64.b64encode(data).decode(),
        },
    }


@app.post("/api/chat")
async def chat(
    message: Annotated[str, Form(min_length=1, max_length=10_000)],
    images: Annotated[list[UploadFile], File()] = [],
):
    """Streams the reply as Server-Sent Events (see app/streaming.py)."""
    if len(images) > MAX_IMAGES:
        raise HTTPException(413, f"Send at most {MAX_IMAGES} images")
    blocks = [await image_block(f) for f in images]
    content = [*blocks, {"type": "text", "text": message}] if blocks else message
    return sse_response(agent.stream(content))
