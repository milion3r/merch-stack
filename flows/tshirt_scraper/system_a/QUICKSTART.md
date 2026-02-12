# System A - Quick Start Guide

## 🚀 5-Minute Setup

### 1. Install Dependencies
```bash
cd /opt/prefect/flows/tshirt_scraper/system_a
pip install -r requirements.txt
```

### 2. Configure Environment
```bash
# Required: Database credentials (defaults should work in Docker)
export POSTGRES_HOST=postgres
export POSTGRES_DB=tshirt_db
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=postgres

# Required: OpenClaw API
export PYINVOKE_API_URL=http://pyinvoke-api:5000
export INVOKE_API_TOKEN=local-dev-token

# Optional: Trademark checking (1000 free/month)
export MARKER_API_USERNAME=your_username
export MARKER_API_PASSWORD=your_password
```

### 3. Validate Setup
```bash
python validate.py
```

Expected output:
```
╔══════════════════════════════════════════════════════════╗
║               SYSTEM A VALIDATION                        ║
╚══════════════════════════════════════════════════════════╝

✓ All files parse correctly
✓ All imports successful
✓ Database connected
✓ Schema initialized
✅ ALL VALIDATIONS PASSED
```

### 4. Run Single Test Cycle
```bash
# Set to single-run mode
export ENABLE_24X7=false

# Run flow
python -m flows.master_orchestrator
```

### 5. Deploy to Prefect (24/7 Mode)
```bash
# Deploy with hourly schedule
python deploy.py

# Or deploy single-run version for testing
python deploy.py single
```

### 6. Trigger from Prefect UI
1. Open http://localhost:4200
2. Go to Deployments
3. Find "System A: Master Orchestrator / system-a-24x7-production"
4. Click "Run" → "Quick Run"

---

## 📊 Monitor Progress

### View Logs
```bash
# In Prefect UI
http://localhost:4200/flows

# Or CLI
prefect flow-run logs <run-id>
```

### Check Database
```bash
psql -h localhost -U postgres -d tshirt_db

# View products
SELECT COUNT(*), is_merch_by_amazon FROM products GROUP BY is_merch_by_amazon;

# Top niches
SELECT keyword, opportunity_score, avg_bsr, competition_count 
FROM niches 
ORDER BY opportunity_score DESC 
LIMIT 10;
```

### Health Check
```python
from tshirt_scraper.system_a.tasks.self_healing import health_check
import asyncio

status = asyncio.run(health_check.get_status())
print(status)
```

---

## 🛠️ Troubleshooting

### "Circuit breaker is OPEN"
**Cause**: Too many failures or CAPTCHA detected  
**Solution**: Wait 5 minutes for recovery, or reset manually:
```python
from tshirt_scraper.system_a.tasks.self_healing import scraper_circuit
scraper_circuit.reset()
```

### "Failed to acquire lock"
**Cause**: Another instance is already running  
**Solution**: Wait for other instance to finish, or check for stuck locks:
```sql
SELECT * FROM pg_locks WHERE locktype = 'advisory';
```

### "No keywords found"
**Cause**: trendspyg failed or no internet connectivity  
**Solution**: System falls back to seasonal + evergreen keywords automatically

### "CAPTCHA detected"
**Cause**: Amazon rate limiting  
**Solution**: 
1. Increase delays: `SCRAPER_DELAY_MIN=5.0` `SCRAPER_DELAY_MAX=10.0`
2. Wait for circuit breaker recovery (5 min)
3. Consider using residential proxies (not implemented)

---

## 📈 Performance Tuning

### Faster Scraping (Risky)
```bash
export SCRAPER_DELAY_MIN=1.0
export SCRAPER_DELAY_MAX=3.0
export SCRAPER_MAX_PAGES=30
```

### Safer Scraping (Avoid CAPTCHA)
```bash
export SCRAPER_DELAY_MIN=5.0
export SCRAPER_DELAY_MAX=10.0
export SCRAPER_MAX_PAGES=10
export CIRCUIT_BREAKER_RECOVERY=600  # 10 minutes
```

### Larger Batches (More throughput)
```bash
# Edit config.py or add env vars
export SCRAPER_KEYWORDS_BATCH=20
export SCRAPER_ENRICH_BATCH=20
```

---

## 🎯 First Results Timeline

| Time | Expected Results |
|------|------------------|
| **5 min** | Database initialized, first keywords discovered |
| **15 min** | First products scraped (50-100) |
| **30 min** | Products enriched with BSR/seller data |
| **1 hour** | First niches scored, report generated |
| **24 hours** | 1000+ products, 50+ niches, trademark checks complete |

---

## 📚 Next Steps

1. ✅ Validate setup with `python validate.py`
2. ✅ Run single test cycle
3. ✅ Check database for results
4. ✅ Review first report
5. ✅ Deploy to Prefect for 24/7 operation
6. ✅ Monitor circuit breaker and error rates
7. ✅ Tune delays based on CAPTCHA frequency
8. ✅ Set up trademark API for better risk assessment

---

## 🆘 Support

**Check system health:**
```python
python -c "from tshirt_scraper.system_a.tasks.self_healing import health_check; import asyncio; print(asyncio.run(health_check.get_status()))"
```

**Reset circuit breaker:**
```python
python -c "from tshirt_scraper.system_a.tasks.self_healing import scraper_circuit; scraper_circuit.reset(); print('Circuit reset')"
```

**View recent products:**
```sql
SELECT asin, title, bsr, price, is_merch_by_amazon 
FROM products 
ORDER BY discovered_at DESC 
LIMIT 10;
```

**Top opportunities:**
```sql
SELECT keyword, opportunity_score, avg_bsr, competition_count, trademark_risk
FROM niches
WHERE opportunity_score > 50 AND NOT trademark_risk
ORDER BY opportunity_score DESC
LIMIT 10;
```

---

**System A is ready to compete. Let's find those profitable niches! 🎯**
