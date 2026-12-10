"""Move events from a dead-letter queue back to its work queue after the cause is fixed.

A worker sends an event to ``<queue>.dead`` after five failed attempts. Handlers are idempotent, so
replaying an event that was partly applied is safe. Each message is published with publisher confirms
and acknowledged on the dead-letter queue only after RabbitMQ confirmed the copy.

    uv run --locked --env-file .env python -m scripts.replay_dead_letters --queue search --dry-run
    uv run --locked --env-file .env python -m scripts.replay_dead_letters --queue search --limit 100
"""

import argparse
import json

from backend.messaging.consumer import ATTEMPT_HEADER
from backend.messaging.rabbitmq import (
    HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE, PRODUCT_PAGE_DEAD_LETTER_QUEUE, PRODUCT_PAGE_QUEUE,
    SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, connect,
)

QUEUES = {
    "search": (SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE),
    "homepage": (HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE),
    "product-page": (PRODUCT_PAGE_DEAD_LETTER_QUEUE, PRODUCT_PAGE_QUEUE),
}


def describe(body: bytes) -> str:
    try:
        event = json.loads(body)
        return f"{event.get('event_id')} {event.get('routing_key')}"
    except ValueError:
        return f"<{len(body)} bytes, not JSON>"


def replay(channel, publisher: ConfirmedPublisher | None, dead_letter_queue: str, work_queue: str, *,
           limit: int, dry_run: bool) -> int:
    moved = 0
    seen: list[int] = []
    while moved < limit:
        method, properties, body = channel.basic_get(queue=dead_letter_queue, auto_ack=False)
        if method is None:
            break
        if dry_run:
            print(f"would replay {describe(body)}")
            seen.append(method.delivery_tag)
            moved += 1
            continue
        headers = {**(properties.headers or {}), ATTEMPT_HEADER: 1}
        # Raises unless RabbitMQ confirms the copy; the original then stays in the dead-letter queue.
        publisher.publish("", work_queue, body, properties.message_id, headers=headers)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        print(f"replayed {describe(body)}")
        moved += 1
    for tag in seen:  # Dry run: put everything back untouched.
        channel.basic_nack(delivery_tag=tag, requeue=True)
    return moved


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay dead-lettered discovery events")
    parser.add_argument("--queue", choices=sorted(QUEUES), required=True, help="Which worker's events to replay")
    parser.add_argument("--limit", type=int, default=1000, help="Maximum events to move (default 1000)")
    parser.add_argument("--dry-run", action="store_true", help="List the events without moving them")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    dead_letter_queue, work_queue = QUEUES[args.queue]
    with connect() as connection:
        channel = connection.channel()
        channel.queue_declare(queue=dead_letter_queue, passive=True)
        channel.queue_declare(queue=work_queue, passive=True)
        publisher = None if args.dry_run else ConfirmedPublisher(channel)
        moved = replay(channel, publisher, dead_letter_queue, work_queue, limit=args.limit, dry_run=args.dry_run)
    verb = "Found" if args.dry_run else "Replayed"
    print(f"{verb} {moved} event(s) from {dead_letter_queue} to {work_queue}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
