"""Gemini API tasks — mirrors BananaFlow's geminiService.ts in Python.

Each function is a Prefect task that calls the Gemini API.
Uses google-genai SDK (same as BananaFlow frontend).
"""
import os
import time
import random
import base64
import logging
from typing import Optional
from prefect import task

logger = logging.getLogger("bananaflow.gemini")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

MAX_RETRIES = 3
INITIAL_DELAY_S = 2.0


def _get_client():
    from google import genai
    return genai.Client(api_key=GEMINI_API_KEY)


def _retry(fn, *args, **kwargs):
    """Retry wrapper with exponential backoff for rate-limit (429) errors."""
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            last_err = e
            msg = str(e).lower()
            if "429" in msg or "rate" in msg or "resource_exhausted" in msg:
                if attempt < MAX_RETRIES - 1:
                    wait = INITIAL_DELAY_S * (2 ** attempt) + random.random()
                    logger.warning(f"Rate limit, retry in {wait:.1f}s (attempt {attempt+1})")
                    time.sleep(wait)
                    continue
            raise
    raise last_err


@task(name="gemini-generate-text", retries=1, retry_delay_seconds=5)
def generate_text(prompt: str) -> str:
    """Generate text using Gemini 2.5 Flash."""
    if not prompt:
        return "Error: Prompt is empty."
    try:
        client = _get_client()
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        return response.text
    except Exception as e:
        logger.error(f"generateText error: {e}")
        return f"Error: {e}"


@task(name="gemini-generate-image", retries=1, retry_delay_seconds=10)
def generate_image(prompt: str) -> str:
    """Generate image using Imagen 4.0. Returns base64 data URL."""
    if not prompt:
        return "Error: Prompt is empty."
    try:
        client = _get_client()
        response = _retry(
            client.models.generate_images,
            model="imagen-4.0-generate-001",
            prompt=prompt,
            config={"number_of_images": 1, "output_mime_type": "image/jpeg"},
        )
        if response.generated_images and len(response.generated_images) > 0:
            img = response.generated_images[0].image
            b64 = base64.b64encode(img.image_bytes).decode() if hasattr(img, 'image_bytes') else img.image_bytes
            mime = getattr(img, 'mime_type', 'image/jpeg') or 'image/jpeg'
            return f"data:{mime};base64,{b64}"
        return "Error: No image generated."
    except Exception as e:
        logger.error(f"generateImage error: {e}")
        return f"Error: {e}"


@task(name="gemini-edit-image", retries=1, retry_delay_seconds=10)
def edit_image(base64_image: str, mime_type: str, prompt: str) -> dict:
    """Edit image using Gemini 2.5 Flash image-preview. Returns {image, text}."""
    if not base64_image or not prompt:
        return {"image": None, "text": "Error: Image or prompt missing."}
    try:
        from google.genai import types
        client = _get_client()
        image_part = types.Part.from_bytes(
            data=base64.b64decode(base64_image),
            mime_type=mime_type,
        )
        response = _retry(
            client.models.generate_content,
            model="gemini-2.5-flash-preview",
            contents=[image_part, prompt],
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
            ),
        )
        result_image = None
        result_text = None
        for part in response.candidates[0].content.parts:
            if hasattr(part, 'text') and part.text:
                result_text = part.text
            elif hasattr(part, 'inline_data') and part.inline_data:
                b64 = base64.b64encode(part.inline_data.data).decode()
                result_image = f"data:{mime_type};base64,{b64}"
        return {"image": result_image, "text": result_text}
    except Exception as e:
        logger.error(f"editImage error: {e}")
        return {"image": None, "text": f"Error: {e}"}


@task(name="gemini-execute-preset", retries=1, retry_delay_seconds=10)
def execute_preset(images: list[dict], prompt: str) -> dict:
    """Execute preset with multiple images. images=[{data: b64, mime_type: str}].
    Returns {image, text}."""
    if not images or not prompt:
        return {"image": None, "text": "Error: Images or prompt missing."}
    try:
        from google.genai import types
        client = _get_client()
        parts = []
        for img in images:
            parts.append(types.Part.from_bytes(
                data=base64.b64decode(img["data"]),
                mime_type=img["mime_type"],
            ))
        parts.append(prompt)

        response = _retry(
            client.models.generate_content,
            model="gemini-2.5-flash-preview",
            contents=parts,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
            ),
        )
        result_image = None
        result_text = None
        first_mime = images[0]["mime_type"] if images else "image/jpeg"
        for part in response.candidates[0].content.parts:
            if hasattr(part, 'text') and part.text:
                result_text = part.text
            elif hasattr(part, 'inline_data') and part.inline_data:
                b64 = base64.b64encode(part.inline_data.data).decode()
                result_image = f"data:{first_mime};base64,{b64}"
        return {"image": result_image, "text": result_text}
    except Exception as e:
        logger.error(f"executePreset error: {e}")
        return {"image": None, "text": f"Error: {e}"}
