"""
FastAPI service for HTML parsing with chunking support.

Endpoints:
- POST /parse - Parse HTML file or text
- GET /health - Health check
"""

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any
import asyncio
import logging
from pathlib import Path
import tempfile
import os
from dotenv import load_dotenv

from parser_service import ParserService

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize FastAPI
app = FastAPI(
    title="Parser Service API",
    description="HTML parsing with AI chunking and Supabase storage",
    version="2.0.0"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize parser service
parser_service = ParserService(
    supabase_url=os.getenv("SUPABASE_URL", "https://mlqltnfqzjovjwpvjpbi.supabase.co"),
    supabase_key=os.getenv("SUPABASE_ANON_KEY"),
    openai_api_key=os.getenv("OPENAI_API_KEY"),
    openai_model=os.getenv("OPENAI_MODEL", "qwen/qwen3-coder:free"),
    max_chunk_size=int(os.getenv("MAX_CHUNK_SIZE", 500000)),
    parallel_chunks=int(os.getenv("PARALLEL_CHUNKS", 3))
)


class ParseRequest(BaseModel):
    """Parse request model."""
    html: Optional[str] = None
    html_url: Optional[str] = None
    prompt: str
    table_name: str
    metadata: Optional[Dict[str, Any]] = None


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "parser-service",
        "version": "2.0.0"
    }


@app.post("/parse")
async def parse_html(
    file: Optional[UploadFile] = File(None),
    html: Optional[str] = Form(None),
    prompt: str = Form(...),
    table_name: str = Form(...),
    url: Optional[str] = Form(None)
):
    """
    Parse HTML file or text with AI.
    
    Supports:
    - File upload (multipart/form-data)
    - Raw HTML text (form field)
    - Files up to 300MB
    - Automatic chunking
    - Pattern detection (Amazon, etc.)
    
    Returns:
    - Extracted items count
    - Chunking stats
    - Supabase save results
    """
    try:
        # Get HTML content
        if file:
            content = await file.read()
            html_content = content.decode('utf-8')
            source_name = file.filename
        elif html:
            html_content = html
            source_name = url or "inline_html"
        else:
            raise HTTPException(400, "Either 'file' or 'html' must be provided")
        
        logger.info(f"📄 Received HTML: {len(html_content):,} bytes from {source_name}")
        
        # Save to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False) as tmp:
            tmp.write(html_content)
            tmp_path = Path(tmp.name)
        
        try:
            # Parse with service
            result = await parser_service.parse_file_simple(
                html_file=tmp_path,
                prompt=prompt,
                table_name=table_name,
                url=url or source_name
            )
            
            return {
                "success": True,
                "result": result
            }
            
        finally:
            # Cleanup temp file
            tmp_path.unlink(missing_ok=True)
    
    except Exception as e:
        logger.error(f"Parse error: {e}", exc_info=True)
        raise HTTPException(500, f"Parse failed: {str(e)}")


@app.post("/parse-json")
async def parse_html_json(request: ParseRequest):
    """
    Parse HTML (JSON endpoint).
    
    Alternative endpoint accepting JSON payload.
    """
    try:
        if not request.html:
            raise HTTPException(400, "HTML content required")
        
        # Save to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False) as tmp:
            tmp.write(request.html)
            tmp_path = Path(tmp.name)
        
        try:
            result = await parser_service.parse_file_simple(
                html_file=tmp_path,
                prompt=request.prompt,
                table_name=request.table_name,
                url=request.html_url
            )
            
            return {
                "success": True,
                "result": result
            }
            
        finally:
            tmp_path.unlink(missing_ok=True)
    
    except Exception as e:
        logger.error(f"Parse error: {e}", exc_info=True)
        raise HTTPException(500, f"Parse failed: {str(e)}")


@app.get("/stats")
async def get_stats():
    """Get parser service statistics."""
    return {
        "max_chunk_size": parser_service.chunker.max_chunk_size,
        "overlap_size": parser_service.chunker.overlap_size,
        "parallel_chunks": parser_service.parallel_chunks,
        "llm_model": parser_service.parser.config.model
    }


if __name__ == "__main__":
    import uvicorn
    
    port = int(os.getenv("PARSER_PORT", 8030))
    
    logger.info(f"🚀 Starting Parser Service on port {port}")
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info"
    )
