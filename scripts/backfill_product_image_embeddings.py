import argparse
import os

from backend.app.database import get_session_factory
from backend.discovery.similar_products.image_embeddings import ClipImageEncoder
from backend.discovery.similar_products.image_jobs import backfill_image_jobs


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare primary-image embedding work for the existing catalog")
    parser.add_argument("--download-model", action="store_true", help="Download and verify the pinned CLIP model")
    parser.add_argument("--retry-failed", action="store_true", help="Requeue failed jobs for unchanged images")
    args = parser.parse_args()
    if not (database_url := os.environ.get("DATABASE_URL")):
        parser.error("Set DATABASE_URL before queuing image embeddings.")
    if args.download_model:
        ClipImageEncoder(download=True)
        print("Pinned CLIP model is ready.")
    count = backfill_image_jobs(get_session_factory(database_url), retry_failed=args.retry_failed)
    print(f"Queued {count:,} new or changed image jobs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
