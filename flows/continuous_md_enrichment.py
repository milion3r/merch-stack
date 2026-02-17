#!/usr/bin/env python3
"""Continuous MD enrichment runner — runs flow in a loop.

Processes keyword research products through MerchDominator/Oxylabs enrichment.
"""
import signal
import sys
import time
import logging
import traceback

sys.path.insert(0, "/opt/prefect/flows")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("md_enrichment_runner")

PAUSE_BETWEEN_RUNS = 180  # 3 min between cycles (was 900)

shutdown_requested = False


def handle_shutdown(signum, frame):
    global shutdown_requested
    log.info(f"Signal {signum} received, finishing current cycle then stopping...")
    shutdown_requested = True


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def main():
    log.info("=" * 60)
    log.info("MD ENRICHMENT RUNNER STARTED (optimized v2)")
    log.info("=" * 60)

    cycle = 0

    while not shutdown_requested:
        cycle += 1
        log.info(f"=== CYCLE {cycle} starting ===")

        try:
            from scrapers.md_enrichment_flow import md_enrichment_flow
            result = md_enrichment_flow()

            log.info(
                f"CYCLE {cycle} done: enriched={result.get('total_enriched', 0)} "
                f"skipped={result.get('total_skipped', 0)} "
                f"ox_calls={result.get('total_oxylabs_calls', 0)}"
            )

        except KeyboardInterrupt:
            log.info("Interrupted.")
            break
        except Exception as e:
            log.error(f"CYCLE {cycle} FAILED: {e}")
            log.error(traceback.format_exc())
            time.sleep(120)
            continue

        if shutdown_requested:
            log.info("Shutdown requested, exiting after completed cycle.")
            break

        log.info(f"Sleeping {PAUSE_BETWEEN_RUNS}s until next cycle...")
        for _ in range(PAUSE_BETWEEN_RUNS):
            if shutdown_requested:
                break
            time.sleep(1)

    log.info("MD ENRICHMENT RUNNER FINISHED")


if __name__ == "__main__":
    main()
