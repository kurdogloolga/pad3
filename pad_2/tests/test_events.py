import json
import logging
from types import SimpleNamespace

import pika.exceptions
import pytest

import shared.events as events


LOGGER = logging.getLogger("test-events")


class FakeChannel:
    """Mimics pika: with confirms enabled, publish returns None and raises on failure."""

    def __init__(self, *, publish_error=None):
        self.publish_error = publish_error
        self.exchange = None
        self.confirmed = False
        self.message = None

    def exchange_declare(self, **kwargs):
        self.exchange = kwargs

    def confirm_delivery(self):
        self.confirmed = True

    def basic_publish(self, **kwargs):
        self.message = kwargs
        if self.publish_error:
            raise self.publish_error


class FakeConnection:
    def __init__(self, channel):
        self.test_channel = channel
        self.closed = False

    @property
    def is_open(self):
        return not self.closed

    def channel(self):
        return self.test_channel

    def close(self):
        self.closed = True


def test_publish_event_uses_durable_exchange_and_confirm(monkeypatch):
    channel = FakeChannel()
    connection = FakeConnection(channel)
    monkeypatch.setattr(events, "_connection", lambda: connection)
    event = {"event_id": "event-1", "event_type": events.ROUTING_KEY}

    events.publish_event(event)

    assert channel.exchange == {
        "exchange": events.EXCHANGE,
        "exchange_type": "topic",
        "durable": True,
    }
    assert channel.confirmed
    assert channel.message["routing_key"] == events.ROUTING_KEY
    assert channel.message["properties"].delivery_mode == 2
    assert channel.message["properties"].message_id == "event-1"
    assert channel.message["mandatory"] is True
    assert connection.closed


@pytest.mark.parametrize("failure", [pika.exceptions.NackError([]), pika.exceptions.UnroutableError([])])
def test_publish_event_fails_when_broker_rejects_or_cannot_route(monkeypatch, failure):
    connection = FakeConnection(FakeChannel(publish_error=failure))
    monkeypatch.setattr(events, "_connection", lambda: connection)

    with pytest.raises(RuntimeError, match="did not confirm"):
        events.publish_event({"event_id": "event-2"})

    assert connection.closed


class FakeConsumerChannel(FakeChannel):
    def __init__(self):
        super().__init__()
        self.acknowledged = []
        self.rejected = []
        self.callback = None

    def queue_declare(self, **_):
        pass

    def queue_bind(self, **_):
        pass

    def basic_qos(self, **_):
        pass

    def basic_consume(self, *, on_message_callback, **_):
        self.callback = on_message_callback

    def start_consuming(self):
        self.callback(
            self,
            SimpleNamespace(delivery_tag=13),
            None,
            json.dumps({"event_id": "event-3"}).encode(),
        )

    def basic_ack(self, *, delivery_tag):
        self.acknowledged.append(delivery_tag)

    def basic_nack(self, *, delivery_tag, requeue):
        self.rejected.append((delivery_tag, requeue))


def test_consumer_acknowledges_after_processing_and_closes(monkeypatch):
    channel = FakeConsumerChannel()
    connection = FakeConnection(channel)
    monkeypatch.setattr(events, "_connection", lambda: connection)
    processed = []

    events.consume_events(processed.append, LOGGER)

    assert processed == [{"event_id": "event-3"}]
    assert channel.acknowledged == [13]
    assert connection.closed


def test_consumer_requeues_processing_failures(monkeypatch):
    channel = FakeConsumerChannel()
    connection = FakeConnection(channel)
    monkeypatch.setattr(events, "_connection", lambda: connection)

    with pytest.raises(RuntimeError, match="notification storage failed"):
        events.consume_events(
            lambda _: (_ for _ in ()).throw(RuntimeError("notification storage failed")), LOGGER
        )

    assert channel.rejected == [(13, True)]
    assert connection.closed
