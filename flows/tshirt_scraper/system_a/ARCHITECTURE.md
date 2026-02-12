# System A - Architecture Summary

## 🏗️ Systems Design Principles

Following Linus Torvalds' philosophy:
- **"We don't break userspace"** → Stable interfaces, versioned APIs
- **"Show me the code"** → Complete implementation, no pseudocode
- **"Design for 10 years"** → Backwards compatibility, migration paths

---

## 🎯 Design Decisions & Rationale

### 1. **PostgreSQL Advisory Locks (vs Redis/ZooKeeper)**
**Decision**: Use PostgreSQL `pg_try_advisory_lock` for distributed coordination

**Rationale**:
- Already using PostgreSQL for data storage
- No additional infrastructure dependency
- Lock automatically released on connection close (crash-safe)
- Simple, battle-tested, reliable

**Trade-off**: Single database dependency (but already required)

### 2. **Circuit Breaker Pattern**
**Decision**: 3-state circuit breaker (CLOSED → OPEN → HALF_OPEN)

**Rationale**:
- Prevent cascading failures
- CAPTCHA detection → instant OPEN (avoid IP bans)
- Auto-recovery after timeout (self-healing)
- Explicit state tracking for monitoring

**Parameters**:
- Failure threshold: 3 (configurable)
- Recovery timeout: 5 minutes (configurable)
- CAPTCHA: instant open (not configurable)

### 3. **OpenClaw Browser Automation (vs Scrapy/BeautifulSoup)**
**Decision**: Use OpenClaw PyInvoke API for Chrome automation

**Rationale**:
- Amazon requires JavaScript execution (dynamic content)
- Need real browser for CAPTCHA avoidance
- CDP (Chrome DevTools Protocol) provides full control
- Existing infrastructure integration

**Trade-off**: Slower than HTTP-only scraping, but necessary

### 4. **Interruptible Sleep (30s chunks)**
**Decision**: Break long sleeps into 30-second chunks

**Rationale**:
- Graceful shutdown capability
- Respond to signals/interrupts faster
- Better for containerized environments
- No performance impact (async sleep)

### 5. **Batch Sizes (10 products/cycle)**
**Decision**: Conservative batch sizes for initial release

**Rationale**:
- Avoid CAPTCHA through rate limiting
- Easy to scale up after observing behavior
- Better error isolation (smaller batches)
- Horizontal scaling not needed (distributed lock)

**Future**: Increase after stability proven

### 6. **Trademark API (Marker API)**
**Decision**: Use markerapi.com free tier (1000/month)

**Rationale**:
- Free tier sufficient for testing
- Simple REST API, no SDK needed
- Active US trademarks only (relevant for merch)
- Graceful degradation if not configured

**Limitation**: 1000 checks/month (monitor usage)

### 7. **Google Trends (trendspyg)**
**Decision**: Use trendspyg library + seasonal + evergreen keywords

**Rationale**:
- Multiple discovery sources (redundancy)
- Trends provide real-time market signals
- Seasonal keywords capture holiday demand
- Evergreen keywords ensure consistent baseline

**Fallback**: System works without trends (uses other sources)

### 8. **Niche Scoring Algorithm**
**Decision**: Multi-factor score (BSR + Competition + Price + Trademark)

**Rationale**:
- Low BSR = high sales (proven demand)
- Low competition = easier entry (less saturation)
- $15-25 price = optimal profit margin
- Trademark risk = legal liability (penalty)

**Formula**:
```
Score = BSR_Score(0-40) + Competition_Score(0-30) + 
        Price_Score(0-20) + Merch_Presence(0-10) - 
        Trademark_Penalty(50)
```

---

## 🔄 Data Flow

```
1. KEYWORD DISCOVERY
   Google Trends → [trending terms]
   Seasonal Generator → [holiday keywords]
   Evergreen List → [perennial topics]
   ↓
   keywords table (priority ranked)

2. SCRAPING
   Amazon Search API → [product listings]
   Sidebar Filters → [theme/pattern/occasion]
   ↓
   products table (basic data)

3. ENRICHMENT
   Product Pages → [BSR, seller, brand, date]
   Merch Detection → [3 methods]
   ↓
   products table (enriched)

4. TRADEMARK CHECK
   Marker API → [active US trademarks]
   ↓
   products table (trademark_status)

5. NICHE SCORING
   Aggregate by keyword → [metrics]
   Score algorithm → [opportunity score]
   ↓
   niches table (ranked opportunities)

6. REPORTING
   Top 20 niches → [recommendations]
   Price analysis → [optimal ranges]
   ↓
   Prefect logs + potential export
```

---

## 📊 Database Schema Design

### Key Design Decisions:

**1. ASIN as Primary Key**
- ASINs are globally unique (Amazon standard)
- Natural key (no synthetic ID needed)
- Direct product page URL construction

**2. JSONB for Keywords Array**
- Flexible schema (keywords can grow)
- PostgreSQL JSONB indexing for queries
- Avoid separate junction table (simpler)

**3. Discovery Source Enum**
- Track where products came from
- Enables source quality analysis
- Filter by discovery method

**4. Separate Niches Table**
- Pre-computed scores (fast queries)
- Historical tracking of niche evolution
- Independent of product lifecycle

**5. Scrape Sessions (Future)**
- Track orchestration cycles
- Monitor system health over time
- Debugging failed runs

---

## 🛡️ Fault Tolerance Strategy

### Level 1: Task Retries
```python
@task(retries=3, retry_delay_seconds=60)
```
- Simple transient failures
- Network blips, timeouts

### Level 2: Circuit Breaker
```python
@with_circuit_breaker(scraper_circuit)
```
- Systematic failures
- CAPTCHA detection
- Rate limiting

### Level 3: Distributed Lock
```python
with DistributedLock(LOCK_ID):
```
- Multi-instance conflicts
- Database-level coordination
- Crash recovery

### Level 4: Interruptible Sleep
```python
await interruptible_sleep(3600)
```
- Graceful shutdown
- Container orchestration
- Signal handling

---

## 🔧 Maintenance & Evolution

### Interface Stability Guarantees:

**STABLE (no breaking changes)**:
- Config keys (environment variables)
- Database schema (additive only)
- API endpoints (versioned)
- Data models (additive fields OK)

**EVOLVING (may change)**:
- Scraping strategies (Amazon changes)
- Scoring weights (tuning needed)
- Batch sizes (performance optimization)

**DEPRECATED (will remove)**:
- None currently

### Migration Strategy:

1. **Schema changes**: Use `ALTER TABLE ADD COLUMN` (non-breaking)
2. **Config changes**: Add new keys, keep old keys working
3. **API changes**: Version endpoints (`/v2/...`)
4. **Model changes**: Add fields with defaults

### Monitoring Checklist:

- [ ] Circuit breaker state (should be CLOSED)
- [ ] Error rate (should be < 10%)
- [ ] Products scraped per hour (target: 60-100)
- [ ] CAPTCHA frequency (adjust delays if high)
- [ ] Database growth (cleanup old data if needed)
- [ ] Trademark API quota (1000/month limit)

---

## 🚀 Scale Characteristics

### Current Limits:
- **Throughput**: ~100 products/hour (with enrichment)
- **Concurrency**: 1 instance (distributed lock)
- **Database**: 10 connections (pool)
- **Storage**: ~1KB per product

### Vertical Scaling Path:
1. Increase batch sizes (10 → 50)
2. Reduce delays (careful with CAPTCHA)
3. Increase database pool (10 → 50)
4. Add product page caching

### Horizontal Scaling Path (Future):
- Remove distributed lock
- Shard by keyword range
- Multiple OpenClaw instances
- Separate enrichment workers

---

## 🎯 Success Metrics

**System Health**:
- Uptime: > 99%
- Circuit breaker: CLOSED > 95% of time
- Error rate: < 5%

**Data Quality**:
- Products with BSR: > 70%
- Products enriched: > 90%
- Trademark checks: > 50%

**Business Value**:
- High-scoring niches (>70): > 10
- No-trademark niches: > 5
- Low-competition niches (<20): > 10

---

## 🔮 Future Enhancements

**Phase 2 (After Stability)**:
- [ ] Price history tracking
- [ ] Sales velocity estimation
- [ ] Competitor analysis
- [ ] Image quality scoring
- [ ] Review sentiment analysis

**Phase 3 (Advanced)**:
- [ ] Machine learning scoring model
- [ ] Automatic design generation
- [ ] Trend prediction
- [ ] Multi-marketplace support (UK, DE, CA)

**Phase 4 (Enterprise)**:
- [ ] Real-time monitoring dashboard
- [ ] Alert system (Slack/email)
- [ ] API for external tools
- [ ] Historical data warehouse

---

**Built to last. Designed to scale. Ready to compete.**
