#!/usr/bin/env python3
"""Snowball keyword discovery → keyword_queue.json

Runs on the Pi via OpenClaw browser with AMZSniper Free + DS Quick View.
Strategy: start from single generic words → collect Amazon suggestions →
pick best 2-word suggestions → expand those → pick 3-4 word → expand → 5+ word.
Each round grows the keyword tree organically from Amazon's own autocomplete.

Round 1: "shirt"           → ["funny shirt", "dog shirt", "nurse shirt", ...]
Round 2: "funny shirt"     → ["funny shirt for men", "funny shirt women", ...]
Round 3: "funny shirt for men" → ["funny shirt for men birthday", ...]

AMZSniper Analyse enriches with Vol/Comp/SPM/Reviews/AvgPrice for scoring.

Usage (on Pi):
    python3 keyword_discover.py [--rounds 4] [--max-expand 5]

The Prefect worker reads /opt/prefect/data/keyword_queue/queue.json
"""
import argparse
import json
import os
import random
import subprocess
import shlex
import sys
import time
from datetime import datetime, timezone

QUEUE_FILE = os.environ.get(
    "KEYWORD_QUEUE_FILE",
    "/home/pi/keyword_queue.json",
)

BROWSER_TIMEOUT = "30000"

# 2-word seeds — t-shirt/apparel focused for Merch by Amazon
# Using "shirt"/"tshirt" prefix forces Amazon autocomplete into apparel results
ROOT_SEEDS = [
    # Direct apparel queries
    "funny shirt", "funny tshirt", "funny hoodie",
    "vintage shirt", "retro shirt", "sarcastic shirt",
    "cute shirt", "cool shirt", "custom shirt",
    # Family niche shirts
    "mom shirt", "dad shirt", "grandma shirt", "grandpa shirt",
    "uncle shirt", "aunt shirt", "sister shirt", "brother shirt",
    # Profession niche shirts
    "nurse shirt", "teacher shirt", "programmer shirt",
    "engineer shirt", "mechanic shirt", "firefighter shirt",
    "electrician shirt", "trucker shirt", "chef shirt",
    # Hobby/lifestyle shirts
    "camping shirt", "fishing shirt", "hiking shirt",
    "gym shirt", "yoga shirt", "gaming shirt",
    "hunting shirt", "gardening shirt", "running shirt",
    # Animal niche shirts
    "dog shirt", "cat shirt", "horse shirt", "chicken shirt",
    # Occasion shirts
    "birthday shirt", "christmas shirt", "halloween shirt",
    "retirement shirt", "graduation shirt",
    # Style shirts
    "sassy shirt", "nerdy shirt", "patriotic shirt", "christian shirt",
    # Hoodie variants
    "funny hoodie", "dad hoodie", "nurse hoodie", "camping hoodie",
]

# Scoring thresholds
MAX_COMPETITION = 3000
MIN_QUEUE_WORDS = 3  # only queue keywords with 3+ words (long-tail)


def oc(cmd, timeout=30):
    """Run an openclaw CLI command."""
    p = subprocess.run(
        cmd, shell=True, timeout=timeout,
        text=True, capture_output=True,
    )
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def oc_json(cmd, timeout=30):
    rc, out, err = oc(cmd, timeout=timeout)
    if rc != 0:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def get_tab():
    """Get or create an Amazon tab, return targetId."""
    data = oc_json(
        "openclaw browser --timeout {} tabs --json".format(BROWSER_TIMEOUT)
    )
    if not data:
        return None
    tabs = data.get("tabs", [])
    for t in tabs:
        if "amazon.com" in (t.get("url") or ""):
            return t["targetId"]
    data = oc_json(
        "openclaw browser --timeout {} --json open https://www.amazon.com/".format(BROWSER_TIMEOUT)
    )
    if data:
        return data.get("targetId") or (data.get("tab") or {}).get("targetId")
    if tabs:
        return tabs[0]["targetId"]
    return None


def close_extra_tabs(keep_tid=None):
    """Close all tabs except the one we're using. Prevents memory leak."""
    data = oc_json(
        "openclaw browser --timeout {} tabs --json".format(BROWSER_TIMEOUT),
        timeout=15,
    )
    if not data:
        return
    tabs = data.get("tabs", [])
    for t in tabs:
        tid = t.get("targetId")
        if tid and tid != keep_tid:
            oc("openclaw browser --timeout {} close {}".format(BROWSER_TIMEOUT, tid),
               timeout=10)
    if len(tabs) > 1:
        print("  [cleanup] closed {} extra tabs".format(len(tabs) - 1))


# JavaScript: type keyword → collect plain suggestion texts (step 1, compact)
TYPE_AND_COLLECT_JS = r"""async () => {
  const kw = __KW__;
  const s = ms => new Promise(r => setTimeout(r, ms));
  const box = document.querySelector('#twotabsearchtextbox');
  if (!box) return {ok:false};
  box.focus(); box.value = '';
  box.dispatchEvent(new Event('input',{bubbles:true}));
  await s(200);
  box.value = kw;
  box.dispatchEvent(new Event('input',{bubbles:true}));
  box.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'t'}));
  await s(4000);
  const ns = document.querySelectorAll('.s-suggestion.ultra-ase-processed');
  const kws = Array.from(ns).slice(0,20).map(n => {
    const el = n.querySelector('.ultra-ase-keyword-text');
    return el ? el.textContent.trim() : '';
  }).filter(x => x);
  const pn = document.querySelectorAll('.s-suggestion:not(.ultra-ase-processed)');
  const pl = Array.from(pn).slice(0,10).map(n => n.textContent.trim()).filter(x => x);
  return {ok:true, kws:kws, plain:pl};
}"""

# JavaScript: click Analyse → wait → collect enriched data (step 2, compact)
ANALYSE_JS = r"""async () => {
  const s = ms => new Promise(r => setTimeout(r, ms));
  const g = el => el ? (el.textContent||'').replace(/\s+/g,' ').trim() : '';
  const btn = document.querySelector('#ultra-ase-analyse-btn');
  if (!btn || btn.disabled) return {ok:false};
  btn.click();
  for (let i=0;i<40;i++){
    await s(1000);
    const cs = document.querySelectorAll('.u-comp');
    let d=0; for(const c of cs){const t=g(c);if(t&&!t.includes('...')&&!t.includes('\u231B'))d++;}
    if(d>=Math.min(cs.length,5))break;
  }
  const ns = document.querySelectorAll('.s-suggestion.ultra-ase-processed');
  return {ok:true, data: Array.from(ns).slice(0,20).map(n => {
    const pN = s2 => {if(!s2)return null;const m=s2.match(/([\d,]+)/);return m?parseInt(m[1].replace(/,/g,''),10):null;};
    const pP = s2 => {if(!s2)return null;const m=s2.match(/([\d.]+)/);return m?parseFloat(m[1]):null;};
    return {
      keyword: g(n.querySelector('.ultra-ase-keyword-text')),
      competition: pN(g(n.querySelector('.u-comp'))),
      total_spm: pN(g(n.querySelector('.u-spm'))),
      total_reviews: pN(g(n.querySelector('.u-rev'))),
      avg_price: pP(g(n.querySelector('.u-price'))),
      comp_raw: g(n.querySelector('.u-comp')),
      spm_raw: g(n.querySelector('.u-spm')),
      rev_raw: g(n.querySelector('.u-rev')),
      price_raw: g(n.querySelector('.u-price'))
    };
  }).filter(r => r.keyword)};
}"""


def discover_keyword(tid, keyword, analyse=False):
    """Type keyword, collect suggestions. If analyse=True, also click Analyse."""
    # Step 1: type and collect
    js = TYPE_AND_COLLECT_JS.replace("__KW__", json.dumps(keyword))
    fn_one = " ".join(l.strip() for l in js.splitlines() if l.strip())
    cmd = "openclaw browser --timeout {} --json evaluate --target-id {} --fn {}".format(
        BROWSER_TIMEOUT, tid, shlex.quote(fn_one),
    )
    data = oc_json(cmd, timeout=60)
    if not data or not data.get("result", {}).get("ok"):
        return [], []

    plain_kws = data["result"].get("kws", [])
    plain_extra = data["result"].get("plain", [])

    if not analyse:
        return [], plain_kws + plain_extra

    # Step 2: click Analyse and collect enriched data
    fn2 = " ".join(l.strip() for l in ANALYSE_JS.splitlines() if l.strip())
    cmd2 = "openclaw browser --timeout {} --json evaluate --target-id {} --fn {}".format(
        BROWSER_TIMEOUT, tid, shlex.quote(fn2),
    )
    data2 = oc_json(cmd2, timeout=120)
    if not data2 or not data2.get("result", {}).get("ok"):
        return [], plain_kws + plain_extra

    analysed = data2["result"].get("data", [])
    return analysed, plain_extra


def score_keyword(item):
    """Score a keyword based on AMZSniper data. Higher = better opportunity.

    Scoring logic:
    - Low competition (<1000) = +30pts, medium (<2000) = +15pts
    - Has sales (SPM > 0) = +20pts
    - Good avg price (>$15) = +15pts, (>$20) = +25pts
    - Few reviews (competition is beatable) = +10pts
    - N/A data = neutral (don't penalize, we'll verify during scraping)
    """
    score = 50  # base score

    comp = item.get("competition")
    if comp is not None:
        if comp > MAX_COMPETITION:
            return -1  # too saturated, skip entirely
        if comp < 500:
            score += 35
        elif comp < 1000:
            score += 25
        elif comp < 2000:
            score += 15

    spm = item.get("total_spm")
    if spm is not None and spm > 0:
        score += 20
        if spm > 1000:
            score += 10

    price = item.get("avg_price")
    if price is not None:
        if price >= 20:
            score += 25
        elif price >= 15:
            score += 15
        elif price < 10:
            score -= 10  # too cheap, low margin

    rev = item.get("total_reviews")
    if rev is not None:
        if rev < 500:
            score += 15  # less entrenched competition
        elif rev > 5000:
            score -= 5   # very established niche

    return score


def load_queue():
    if os.path.exists(QUEUE_FILE):
        try:
            with open(QUEUE_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {"pending": [], "processing": [], "done": [],
            "discovered": [], "last_updated": None, "source": None}


def save_queue(q):
    q["last_updated"] = datetime.now(timezone.utc).isoformat()
    q["source"] = "openclaw_snowball_discover"
    tmp = QUEUE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(q, f, indent=2)
    os.replace(tmp, QUEUE_FILE)


def navigate_to_amazon(tid):
    """Navigate to Amazon search page, handle bot-check 'Continue shopping'."""
    for attempt in range(3):
        oc("openclaw browser --timeout {} navigate --target-id {} "
           "https://www.amazon.com/s?k=shirt".format(BROWSER_TIMEOUT, tid),
           timeout=60)
        time.sleep(3)

        # Check if bot-check page — click "Continue shopping" if present
        click_js = (
            'async () => { '
            'const btn = document.querySelector("input[type=submit]") '
            '|| Array.from(document.querySelectorAll("a,button"))'
            '.find(e => e.textContent.includes("Continue")); '
            'if(btn){btn.click(); await new Promise(r=>setTimeout(r,5000)); '
            'return {clicked:true};} return {clicked:false}; }'
        )
        try:
            data = oc_json(
                "openclaw browser --timeout {} --json evaluate --target-id {} --fn {}".format(
                    BROWSER_TIMEOUT, tid, shlex.quote(click_js)),
                timeout=60)
        except Exception:
            data = None
        if data and data.get("result", {}).get("clicked"):
            print("    [i] Passed bot-check (Continue shopping)")
            time.sleep(5)

        # Now wait for search box
        rc2, _, _ = oc(
            'openclaw browser --timeout {} wait --target-id {} '
            '--timeout-ms 30000 "#twotabsearchtextbox"'.format(BROWSER_TIMEOUT, tid),
            timeout=40)
        if rc2 == 0:
            return True
        print("    [!] Amazon load attempt {} failed, retrying...".format(attempt + 1))
        time.sleep(5)
    return False


def snowball_round(tid, seeds, seen, analyse=False):
    """Run one round: type each seed → collect suggestions.
    
    Returns list of (keyword_text, word_count, score_data_or_None).
    analyse=True uses AMZSniper Analyse (slower but gives Comp/SPM/Price).
    """
    results = []
    for seed in seeds:
        if seed in seen:
            continue
        seen.add(seed)
        print("  [>] {}".format(seed))
        analysed, plain = discover_keyword(tid, seed, analyse=analyse)

        for item in analysed:
            kw = item.get("keyword", "").strip().lower()
            if not kw or kw in seen or kw == seed:
                continue
            wc = len(kw.split())
            sc = score_keyword(item) if analyse else None
            results.append((kw, wc, item if analyse else None))
            seen.add(kw)

        for kw_raw in plain:
            kw = kw_raw.strip().lower()
            if not kw or kw in seen or kw == seed:
                continue
            wc = len(kw.split())
            results.append((kw, wc, None))
            seen.add(kw)

        time.sleep(2)  # pacing between queries
    return results


def main():
    parser = argparse.ArgumentParser(description="Snowball keyword discovery")
    parser.add_argument("--rounds", type=int, default=4,
                        help="Number of expansion rounds (default 4)")
    parser.add_argument("--max-expand", type=int, default=5,
                        help="Max keywords to expand per round (default 5)")
    parser.add_argument("--min-score", type=int, default=55,
                        help="Minimum score to queue (default 55)")
    parser.add_argument("--num-roots", type=int, default=8,
                        help="How many root seeds to use per run (default 8)")
    parser.add_argument("--continuous", action="store_true",
                        help="Loop forever, picking new roots each cycle")
    args = parser.parse_args()

    tid = get_tab()
    if not tid:
        print("ERROR: cannot get browser tab", file=sys.stderr)
        sys.exit(1)

    if not navigate_to_amazon(tid):
        print("ERROR: cannot load Amazon", file=sys.stderr)
        sys.exit(1)

    cycle = 0
    while True:
        cycle += 1
        print("\n" + "=" * 60)
        print("[CYCLE {}] {}".format(cycle, datetime.now().strftime("%H:%M:%S")))

        queue = load_queue()
        already_queued = set(
            queue.get("pending", []) + queue.get("processing", []) +
            queue.get("done", []) + queue.get("discovered", [])
        )
        seen = set(already_queued)  # don't re-type already known keywords
        new_queued = 0
        all_discovered = []

        # Pick random root seeds for this cycle
        roots = random.sample(ROOT_SEEDS, min(args.num_roots, len(ROOT_SEEDS)))
        print("[R1] Root seeds: {}".format(", ".join(roots)))

        # --- Round 1: 2-word seeds → get 3+ word suggestions ---
        r1 = snowball_round(tid, roots, seen, analyse=False)
        print("[R1] Got {} suggestions".format(len(r1)))

        # --- Round 2: take R1 results (3-4 word) → expand to find sub-niches ---
        # e.g. "hunting shirts for men" → "duck hunting shirts for men"
        r2_candidates = [kw for kw, wc, _ in r1 if 3 <= wc <= 5]
        random.shuffle(r2_candidates)
        expand_r2 = r2_candidates[:args.max_expand]
        print("[R2] Expanding {} keywords from R1".format(len(expand_r2)))
        r2 = snowball_round(tid, expand_r2, seen, analyse=False)
        print("[R2] Got {} suggestions".format(len(r2)))

        # --- Round 3: take R2 results → go even deeper into sub-sub-niches ---
        r3_candidates = [kw for kw, wc, _ in r2 if 3 <= wc <= 6]
        random.shuffle(r3_candidates)
        expand_r3 = r3_candidates[:args.max_expand]
        print("[R3] Expanding {} keywords from R2".format(len(expand_r3)))
        r3 = snowball_round(tid, expand_r3, seen, analyse=False)
        print("[R3] Got {} suggestions".format(len(r3)))

        # --- Round 4 (optional): deepest tail ---
        if args.rounds >= 4:
            r4_candidates = [kw for kw, wc, _ in r3 if wc >= 4]
            random.shuffle(r4_candidates)
            expand_r4 = r4_candidates[:args.max_expand]
            if expand_r4:
                print("[R4] Expanding {} keywords from R3".format(len(expand_r4)))
                r4 = snowball_round(tid, expand_r4, seen, analyse=False)
                print("[R4] Got {} suggestions".format(len(r4)))
                r3.extend(r4)

        # --- Queue all long-tail keywords (3+ words) ---
        for kw, wc, item in r1 + r2 + r3:
            if wc < MIN_QUEUE_WORDS:
                continue  # too generic, skip
            if kw in already_queued:
                continue
            queue["pending"].append(kw)
            already_queued.add(kw)
            new_queued += 1
            all_discovered.append(kw)
            print("  + {} ({}-word)".format(kw, wc))

        # Track all discovered keywords
        queue.setdefault("discovered", [])
        queue["discovered"].extend(all_discovered)
        save_queue(queue)

        total_pending = len(queue.get("pending", []))
        total_discovered = len(queue.get("discovered", []))
        print("\n[CYCLE {} DONE] +{} queued | {} total pending | {} total discovered".format(
            cycle, new_queued, total_pending, total_discovered))

        if not args.continuous:
            break

        # Cleanup extra tabs to prevent memory leak
        close_extra_tabs(keep_tid=tid)

        # Pause between cycles
        pause = random.randint(30, 90)
        print("[SLEEP] {}s before next cycle...".format(pause))
        time.sleep(pause)

    print("\n[FINISHED] Queue file: {}".format(QUEUE_FILE))


if __name__ == "__main__":
    main()
