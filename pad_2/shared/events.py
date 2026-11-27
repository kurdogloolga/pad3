import json
import logging
import os

import pika

EXCHANGE = "learn.events"
QUEUE = "notification.events"
DEAD_QUEUE = "notification.events.dead"
ROUTING_KEY = "enrollment.created"


class InvalidEventError(ValueError):
    """The event can never be processed, so redelivering it is pointless."""


def _connection() -> pika.BlockingConnection:
    credentials = pika.PlainCredentials(
        os.getenv("RABBITMQ_USER", "learn"),
        os.getenv("RABBITMQ_PASSWORD", "learn-local-password"),
    )
    parameters = pika.ConnectionParameters(
        host=os.getenv("RABBITMQ_HOST", "localhost"),
        credentials=credentials,
        heartbeat=30,
        blocked_connection_timeout=10,
    )
    return pika.BlockingConnection(parameters)


def publish_event(event: dict) -> None:
    connection = _connection()
    try:
        channel = connection.channel()
        channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
        channel.confirm_delivery()
        try:
            channel.basic_publish(
                exchange=EXCHANGE,
                routing_key=ROUTING_KEY,
                body=json.dumps(event).encode(),
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    content_type="application/json",
                    message_id=event["event_id"],
                ),
                mandatory=True,
            )
        except (pika.exceptions.UnroutableError, pika.exceptions.NackError) as error:
            raise RuntimeError("RabbitMQ did not confirm the event") from error
    finally:
        connection.close()


def consume_events(on_event, logger: logging.Logger) -> None:
    connection = _connection()
    try:
        channel = connection.channel()
        channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
        channel.queue_declare(queue=QUEUE, durable=True)
        channel.queue_declare(queue=DEAD_QUEUE, durable=True)
        channel.confirm_delivery()
        channel.queue_bind(queue=QUEUE, exchange=EXCHANGE, routing_key=ROUTING_KEY)
        channel.basic_qos(prefetch_count=10)

        def handle_message(ch, method, _properties, body):
            del _properties
            try:
                try:
                    event = json.loads(body)
                except ValueError as error:
                    raise InvalidEventError("Event is not valid JSON") from error
                on_event(event)
            except InvalidEventError:
                # Keep the broken event for inspection without blocking the ones behind it.
                logger.exception("Invalid event moved to the dead-letter queue")
                ch.basic_publish(
                    exchange="",
                    routing_key=DEAD_QUEUE,
                    body=body,
                    properties=pika.BasicProperties(delivery_mode=2),
                    mandatory=True,
                )
            except Exception:
                ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
                raise
            ch.basic_ack(delivery_tag=method.delivery_tag)

        channel.basic_consume(queue=QUEUE, on_message_callback=handle_message)
        channel.start_consuming()
    finally:
        if connection.is_open:
            connection.close()
