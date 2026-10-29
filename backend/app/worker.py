import logging
import time

from app.db import SessionLocal
from app.services.pipeline import claim_job, process_job

log = logging.getLogger("worker")
POLL_SECONDS = 2


def main() -> None:
    while True:
        with SessionLocal() as db:
            job = claim_job(db)
        if job is None:
            time.sleep(POLL_SECONDS)
            continue
        try:
            process_job(job.id)
        except Exception:  # noqa: BLE001 - keep the worker alive
            log.exception("job %s crashed", job.id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
