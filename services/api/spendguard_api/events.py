"""Publish events to Redpanda (Kafka protocol).

The API does not write transactions to Postgres directly. It publishes them to
a topic, and the consumer writes them. That decouples the API from the
database: if Postgres is slow or down, events wait safely in the topic.
"""

from __future__ import annotations

import json
import logging

from confluent_kafka import KafkaException, Producer

log = logging.getLogger(__name__)


class PublishError(RuntimeError):
    pass


class EventPublisher:
    def __init__(self, brokers: str, client_id: str = "spendguard-api") -> None:
        self.producer = Producer(
            {
                "bootstrap.servers": brokers,
                "client.id": client_id,
                # Wait until every in-sync replica has the event. No silent loss.
                "acks": "all",
                # The broker drops duplicates caused by producer retries.
                "enable.idempotence": True,
                "linger.ms": 5,
            }
        )

    def publish(
        self, topic: str, key: str, value: dict, headers: dict | None = None, timeout: float = 10
    ) -> None:
        """Send one event and wait for the broker to confirm it.

        Waiting (flush) costs a few milliseconds per request, but it means a
        202 response really does mean the event is stored in the stream.
        """
        errors: list[str] = []

        def on_delivery(err, msg):
            if err is not None:
                errors.append(str(err))

        try:
            self.producer.produce(
                topic,
                key=key.encode(),
                value=json.dumps(value).encode(),
                headers=headers,
                on_delivery=on_delivery,
            )
            remaining = self.producer.flush(timeout)
        except (KafkaException, BufferError) as exc:
            raise PublishError(str(exc)) from exc
        if remaining or errors:
            raise PublishError(errors[0] if errors else "timed out waiting for broker")
