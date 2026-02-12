"""
LLM Parser using OpenRouter/DeepSeek for HTML parsing.
"""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import logging
import json
import os
from openai import AsyncOpenAI

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class ParserConfig:
    """Configuration for LLM parser."""
    model: str = "meta-llama/llama-3.2-3b-instruct:free"
    temperature: float = 0.1
    max_tokens: int = 8000
    max_retries: int = 3


class LLMParser:
    """
    LLM-based HTML parser using structured extraction.
    """
    
    def __init__(self, api_key: str, config: ParserConfig = None):
        self.config = config or ParserConfig()
        
        # Initialize OpenAI client for OpenRouter
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1"
        )
        
        # Headers for OpenRouter
        self.headers = {
            "HTTP-Referer": "https://scrapecraft.app",
            "X-Title": "ScrapeCraft Parser"
        }
        
        logger.info(f"✅ LLM Parser initialized: {self.config.model}")
    
    async def parse(self, html: str, schema: Dict) -> List[Dict]:
        """
        Parse HTML using LLM with structured schema.
        
        Args:
            html: HTML content to parse
            schema: JSON schema describing what to extract
            
        Returns:
            List of extracted items matching schema
        """
        # Prepare prompt
        prompt = self._build_prompt(html, schema)
        
        # Call LLM with retry
        for attempt in range(self.config.max_retries):
            try:
                response = await self.client.chat.completions.create(
                    model=self.config.model,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are an expert HTML parser. Extract structured data from HTML exactly as specified in the schema. Return ONLY valid JSON array, no explanations."
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    extra_headers=self.headers,
                    temperature=self.config.temperature,
                    max_tokens=self.config.max_tokens
                )
                
                # Parse response
                content = response.choices[0].message.content.strip()
                
                # Remove markdown code blocks if present
                if content.startswith("```"):
                    content = content.split("```")[1]
                    if content.startswith("json"):
                        content = content[4:]
                    content = content.strip()
                
                # Parse JSON
                items = json.loads(content)
                
                if not isinstance(items, list):
                    items = [items]
                
                logger.info(f"✅ Extracted {len(items)} items")
                return items
                
            except json.JSONDecodeError as e:
                logger.warning(f"Attempt {attempt + 1}/{self.config.max_retries}: JSON parse error: {e}")
                if attempt == self.config.max_retries - 1:
                    logger.error(f"Failed to parse after {self.config.max_retries} attempts")
                    return []
                
            except Exception as e:
                logger.error(f"Parse error: {e}")
                if attempt == self.config.max_retries - 1:
                    raise
        
        return []
    
    def _build_prompt(self, html: str, schema: Dict) -> str:
        """Build extraction prompt from HTML and schema."""
        
        # Extract schema description
        schema_desc = json.dumps(schema, indent=2)
        
        # Truncate HTML if too long (keep first 50K chars for context)
        if len(html) > 50000:
            html_preview = html[:50000] + "\n... (truncated)"
        else:
            html_preview = html
        
        prompt = f"""Extract all items from this HTML according to the schema.

SCHEMA (extract these fields for each item):
{schema_desc}

HTML:
{html_preview}

IMPORTANT:
- Extract ALL items found in the HTML
- Return valid JSON array: [{{"field1": "value1", ...}}, ...]
- If a field is not found, use null
- Do not include explanations, only JSON array
- Preserve exact values (don't modify prices, ratings, etc.)

Output JSON array:"""
        
        return prompt
    
    async def prompt_to_schema(self, prompt: str) -> Dict:
        """
        Convert natural language prompt to JSON schema.
        
        Args:
            prompt: Natural language description
                   Example: "Extract products with title, price, rating, image URL"
        
        Returns:
            JSON schema dictionary
        """
        system_prompt = """You are a schema designer. Convert natural language extraction requests to JSON schemas.

Example input: "Extract products with title, price, rating"
Example output:
{
  "title": "string - product title",
  "price": "string - price with currency",
  "rating": "number - rating out of 5"
}

Return ONLY the JSON schema, no explanations."""
        
        response = await self.client.chat.completions.create(
            model=self.config.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Create schema for: {prompt}"}
            ],
            extra_headers=self.headers,
            temperature=0.1,
            max_tokens=1000
        )
        
        content = response.choices[0].message.content.strip()
        
        # Remove markdown if present
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
            content = content.strip()
        
        schema = json.loads(content)
        logger.info(f"✅ Generated schema: {list(schema.keys())}")
        
        return schema


# Quick test
if __name__ == "__main__":
    import asyncio
    
    async def test():
        parser = LLMParser(
            api_key=os.getenv("OPENAI_API_KEY", "sk-or-v1-..."),
            config=ParserConfig()
        )
        
        # Test schema generation
        schema = await parser.prompt_to_schema("Extract products with title, price, and rating")
        print(f"Schema: {json.dumps(schema, indent=2)}")
        
        # Test parsing
        html = """
        <div class="product">
            <h2>Test Product</h2>
            <span class="price">$19.99</span>
            <div class="rating">4.5</div>
        </div>
        """
        
        items = await parser.parse(html, schema)
        print(f"Items: {json.dumps(items, indent=2)}")
    
    asyncio.run(test())
