#!/bin/bash
# Test Parser Service

echo "🧪 Parser Service Test Suite"
echo "=============================="

cd "$(dirname "$0")"

# Activate venv
source venv/bin/activate

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

# Test 1: Chunker
echo ""
echo "📝 Test 1: HTML Chunker"
echo "----------------------"
python3 html_chunker.py ../archived-docs/agent-backups/Best\ Sellers.html > /tmp/chunker_test.log 2>&1
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✅ Chunker test passed${NC}"
    cat /tmp/chunker_test.log | grep "📊 Chunking Results" -A 5
else
    echo -e "${RED}❌ Chunker test failed${NC}"
    cat /tmp/chunker_test.log
    exit 1
fi

# Test 2: LLM Parser (simple test)
echo ""
echo "📝 Test 2: LLM Parser"
echo "---------------------"
cat > /tmp/test.html <<EOF
<div class="product">
    <h2>Test Product</h2>
    <span class="price">$19.99</span>
    <div class="rating">4.5</div>
</div>
EOF

python3 -c "
import asyncio
from llm_parser import LLMParser, ParserConfig
import os

async def test():
    parser = LLMParser(
        api_key=os.getenv('OPENAI_API_KEY'),
        config=ParserConfig()
    )
    
    schema = await parser.prompt_to_schema('Extract title, price, rating')
    print(f'Schema: {schema}')
    
    html = open('/tmp/test.html').read()
    items = await parser.parse(html, schema)
    print(f'Items: {items}')
    return len(items) > 0

result = asyncio.run(test())
exit(0 if result else 1)
" > /tmp/parser_test.log 2>&1

if [ $? -eq 0 ]; then
    echo -e "${GREEN}✅ LLM Parser test passed${NC}"
    cat /tmp/parser_test.log | grep -E "(Schema|Items)"
else
    echo -e "${RED}❌ LLM Parser test failed${NC}"
    cat /tmp/parser_test.log
    exit 1
fi

# Test 3: API Server
echo ""
echo "📝 Test 3: API Server"
echo "---------------------"
python3 api.py > /tmp/api_test.log 2>&1 &
API_PID=$!
sleep 3

# Test health endpoint
curl -s http://localhost:8030/health > /tmp/health.json
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✅ API health check passed${NC}"
    cat /tmp/health.json | python3 -m json.tool
else
    echo -e "${RED}❌ API health check failed${NC}"
    kill $API_PID 2>/dev/null
    exit 1
fi

# Test stats endpoint
curl -s http://localhost:8030/stats > /tmp/stats.json
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✅ API stats passed${NC}"
    cat /tmp/stats.json | python3 -m json.tool
else
    echo -e "${RED}❌ API stats failed${NC}"
fi

# Cleanup
kill $API_PID 2>/dev/null

echo ""
echo "=============================="
echo -e "${GREEN}✅ All tests passed!${NC}"
echo "=============================="
