from collections import defaultdict
from typing import Any, Optional, Type

from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.protobuf import ProtobufDeserializer
from confluent_kafka.serialization import SerializationContext, MessageField
from google.protobuf import json_format

from resistant_kafka_avataa.common_exceptions import (
    MessageDeserializationError,
)
from resistant_kafka_avataa.consumer_schemas import resolve_topics
from resistant_kafka_avataa.logger import configure_logger

_SCHEMA_REGISTRY_VALUE_FLAG = 0
_SCHEMA_REGISTRY_SERVICE_VALUES = 7


class MessageDeserializer:
    """
    This class is used to deserialize messages from Kafka.
    """

    def __init__(
        self,
        topic: str | None = None,
        schema_registry_url: str | None = None,
        topics: list[str] | None = None,
    ):
        """
        :param topic: Deprecated since 0.9.8b19, removed in 0.10.0: use
                      ``topics=[topic]``. Kept first so that positional calls
                      keep working until then. Set exactly one of the two.
        :param schema_registry_url: Schema Registry address; without it messages
                                    are parsed by ``DefaultMessageDeserializer``.
        :param topics: Topics whose messages this object deserializes.

        :raises ConfigurationError: if no usable topic is given.
        """
        self.topics = resolve_topics(
            topics=topics,
            topic=topic,
            owner="MessageDeserializer",
            old_name="MessageDeserializer(topic=...)",
            new_name="topics",
        )
        # Kept for code that still reads the single topic; removed in 0.10.0.
        self.topic = self.topics[0]
        self.schema_registry_client = None
        self.deserializers: dict[
            str,
            dict[str, ProtobufDeserializer | DefaultMessageDeserializer],
        ] = defaultdict(dict)
        self.proto_deserializers: dict = dict()
        self.logger = configure_logger(__name__)

        if schema_registry_url:
            self.schema_registry_client = SchemaRegistryClient(
                {
                    "url": schema_registry_url,
                    "timeout": 5,
                }
            )

    def register_protobuf_deserializer(
        self,
        message_type: Type[Any],
    ) -> None:
        """
        According to the message type, register a deserializer for every topic by deserializer:
            - custom (by added files in "deserializers" attribute)
            - default (by adding "DefaultMessageDeserializer", which serializes messages as string)
        """
        if self.schema_registry_client:
            deserializer = ProtobufDeserializer(
                # confluent annotates this as a Message instance, but it takes
                # the generated class, as its own docstring says.
                message_type=message_type,  # ty: ignore[invalid-argument-type]
                schema_registry_client=self.schema_registry_client,
                conf={"use.deprecated.format": False},
            )

        else:
            deserializer = DefaultMessageDeserializer(
                message_type=message_type,
            )

        for topic in self.topics:
            self.deserializers[topic][message_type.__name__] = deserializer
        self.proto_deserializers[message_type.__name__] = message_type

        self.logger.info(
            "Registered new deserializer for topics %s and key %s",
            ", ".join(self.topics),
            message_type.__name__,
        )

    def deserialize(
        self,
        message: Any,
        key: str | None = None,
    ) -> Any:
        """
        Main function for deserialization messages from Kafka.
        Using this method, you get a message as an object, from proto format
        """
        if not key:
            key = (
                "List" + message.key().decode("utf-8").split(":")[0]
                if message.key()
                else "unknown"
            )

        # With one topic every message a consumer reads comes from it, so the
        # message is not asked: services' tests pass mocks without topic().
        topic = self.topic if len(self.topics) == 1 else message.topic()

        not_registered_topic = (
            topic not in self.deserializers
            or key not in self.deserializers[topic]
        )

        if not_registered_topic:
            raise MessageDeserializationError(
                f"No deserializer registered for topic {topic}"
            )

        deserializer = self.deserializers[topic][key]
        return deserializer(
            message.value(),
            SerializationContext(topic, MessageField.VALUE),
        )

    def deserialize_to_dict(self, message: Any):
        """
        This method returns a message as a dictionary, from proto format
        """
        key = (
            "List" + message.key().decode("utf-8").split(":")[0]
            if message.key()
            else "unknown"
        )

        deserializer = self.proto_deserializers[key]()
        message_value = message.value()
        if message_value[0] == _SCHEMA_REGISTRY_VALUE_FLAG:
            message_value = message_value[_SCHEMA_REGISTRY_SERVICE_VALUES:]

        deserializer.ParseFromString(message_value)
        return json_format.MessageToDict(
            deserializer,
            False,
            preserving_proto_field_name=True,
        )


class DefaultMessageDeserializer:
    """
    This class deserializes messages as string
    Also clear messages from kafka service information
    """

    def __init__(self, message_type: Any) -> None:
        self.message_type = message_type
        self.logger = configure_logger(__name__)

    def _remove_schema_registry_flags(self, message: bytes) -> bytes:
        """
        If a schema registry flag is set, remove kafka service info from a message
        """
        if message[0] == _SCHEMA_REGISTRY_VALUE_FLAG:
            return message[_SCHEMA_REGISTRY_SERVICE_VALUES:]

        return message

    def __call__(
        self, message: bytes, ctx: Optional[SerializationContext] = None
    ):
        """
        Looks like ProtobufDeserializer from confluent_kafka.schema_registry.protobuf.
        So we have to use by default "ctx" attribute
        """
        message = self._remove_schema_registry_flags(message=message)

        message_type = self.message_type()

        try:
            message_type.ParseFromString(message)
            return message_type

        except Exception as ex:
            # Not logged here: the failure is reported once by the processor
            # that handles it, and the cause travels with the exception.
            raise MessageDeserializationError(
                "Message could not be parsed"
            ) from ex
