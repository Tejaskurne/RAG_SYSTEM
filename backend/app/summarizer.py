import logging
import time

from app.db import SessionLocal, init_db
from app.services.pipeline import claim_job
from app.services.summarize import (
    SUMMARY_MAX_ATTEMPTS,
    backfill_summaries,
    process_summary_job,
)

log = logging.getLogger("summarizer")
POLL_SECONDS = 2
ERROR_BACKOFF = 5


def main() -> None:
    while True:
        try:
            init_db()
            break
        except Exception:  # noqa: BLE001 - DB may not be ready yet
            log.exception("could not initialise the schema; retrying")
            time.sleep(ERROR_BACKOFF)

    try:
        with SessionLocal() as db:
            backfill_summaries(db)
    except Exception:  # noqa: BLE001 - summaries are optional
        log.exception("could not backfill summaries")

    while True:
        try:
            with SessionLocal() as db:
                job = claim_job(
                    db, kind="summary", max_attempts=SUMMARY_MAX_ATTEMPTS
                )
        except Exception:  # noqa: BLE001 - the worker must never die
            log.exception("could not claim a summary job; retrying")
            time.sleep(ERROR_BACKOFF)
            continue

        if job is None:
            time.sleep(POLL_SECONDS)
            continue

        try:
            process_summary_job(job.id)
        except Exception:  # noqa: BLE001 - keep the worker alive
            log.exception("summary job %s crashed", job.id)
            time.sleep(ERROR_BACKOFF)


if __name__ == "__main__":
    main()
