"""MessageDeserializer over several topics: the message's topic picks the handler."""

from unittest.mock import MagicMock

import pytest

# The generated module builds its classes at import time and ships no .pyi,
# so a static checker cannot see them.
from google.protobuf.wrappers_pb2 import StringValue  # ty: ignore[missing-module-member]

import resistant_kafka_avataa.message_desirializers as deserializers_module
from resistant_kafka_avataa.common_exceptions import (
    ConfigurationError,
    MessageDeserializationError,
)
from resistant_kafka_avataa.message_desirializers import MessageDeserializer


KEY = "StringValue"


def make_message(topic: str, text: str = "payload") -> MagicMock:
    """Build a Kafka message mock from the given topic with a protobuf value."""
    message = MagicMock()
    message.topic.return_value = topic
    message.value.return_value = StringValue(value=text).SerializeToString()
    return message


@pytest.fixture
def recording_deserializer(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the default deserializer class; return the instance it builds."""
    instance = MagicMock()
    monkeypatch.setattr(
        deserializers_module,
        "DefaultMessageDeserializer",
        MagicMock(return_value=instance),
    )
    return instance


def test_message_from_a_second_topic_is_deserialized() -> None:
    """A message from any listed topic is parsed by the registered type."""
    # Arrange
    deserializer = MessageDeserializer(topics=["site-a", "site-b"])
    deserializer.register_protobuf_deserializer(StringValue)

    # Act
    result = deserializer.deserialize(make_message("site-b", "hi"), key=KEY)

    # Assert
    assert result.value == "hi"


def test_context_carries_the_topic_of_the_message(
    recording_deserializer: MagicMock,
) -> None:
    """Schema Registry is asked about the message's topic, not the first one."""
    # Arrange
    deserializer = MessageDeserializer(topics=["site-a", "site-b"])
    deserializer.register_protobuf_deserializer(StringValue)

    # Act
    deserializer.deserialize(make_message("site-b"), key=KEY)

    # Assert
    context = recording_deserializer.call_args.args[1]
    assert context.topic == "site-b"


def test_message_from_an_unlisted_topic_raises() -> None:
    """A topic nobody registered for is our error, naming that topic."""
    # Arrange
    deserializer = MessageDeserializer(topics=["site-a", "site-b"])
    deserializer.register_protobuf_deserializer(StringValue)

    # Act
    with pytest.raises(MessageDeserializationError) as raised:
        deserializer.deserialize(make_message("site-c"), key=KEY)

    # Assert
    assert "site-c" in str(raised.value)


def test_single_topic_does_not_ask_the_message_for_its_topic(
    recording_deserializer: MagicMock,
) -> None:
    """With one topic the old behaviour holds: services' mocks lack topic()."""
    # Arrange
    deserializer = MessageDeserializer(topics=["site-a"])
    deserializer.register_protobuf_deserializer(StringValue)
    message = make_message("not-configured")

    # Act
    deserializer.deserialize(message, key=KEY)

    # Assert
    message.topic.assert_not_called()
    assert recording_deserializer.call_args.args[1].topic == "site-a"


def test_deprecated_single_topic_argument_still_works_and_warns() -> None:
    """topic= is read as [topic], with a warning pointing at the caller."""
    # Arrange / Act
    with pytest.warns(DeprecationWarning, match="topics") as caught:
        deserializer = MessageDeserializer(topic="site-a")

    # Assert
    assert deserializer.topics == ("site-a",)
    assert deserializer.topic == "site-a"
    assert caught[0].filename == __file__


@pytest.mark.parametrize(
    "arguments",
    [
        {"topics": []},
        {"topics": ["site-a", ""]},
        {"topics": "site-a"},
        {},
        {"topics": ["site-a"], "topic": "site-a"},
    ],
    ids=["empty-list", "empty-name", "string", "neither", "both"],
)
def test_unusable_topic_arguments_raise_configuration_error(
    arguments: dict,
) -> None:
    """Bad topic arguments fail at construction, as our own exception."""
    # Arrange / Act / Assert
    with pytest.raises(ConfigurationError):
        MessageDeserializer(**arguments)
