import warnings
from typing import List, Union

from pydantic import BaseModel

from resistant_kafka_avataa.common_exceptions import ConfigurationError
from resistant_kafka_avataa.common_schemas import (
    KafkaSecurityConfig,
    RedisStoreConfig,
)


class ConsumerConfig(BaseModel):
    """
    Configuration settings for a Kafka consumer.

    :param topics_to_subscribe: Kafka topics that the processor will consume messages from.
                                Pass ``[topic]`` for a single topic.
    :param topic_to_subscribe: Deprecated since 0.9.8b19, removed in 0.10.0:
                               use ``topics_to_subscribe=[topic]``. Set exactly one of the two.
    :param processor_name: Name of the processor, used mainly for logging purposes.
    :param bootstrap_servers: Kafka server addresses for connecting to the Kafka cluster.
    :param group_id: Consumer group ID, which identifies the consumer as subscribed to a specific topic.
                      Acceptable values: ['latest', 'earliest'].
    :param auto_offset_reset: Policy to set the consumer's position when the group is first created or
                               no previous offset is found. Can be set to 'latest' or 'earliest'.
    :param enable_auto_commit: If True, the Kafka consumer automatically commits message offsets at regular intervals
                               (e.g., every 5 seconds). If False, the offset is only committed after successful
                               message processing.
    """

    # Both topic fields are optional only for the deprecation period: "exactly
    # one of the two" is checked by resolve_topics, not by a validator, which
    # would fall outside what pydantic v1 and v2 have in common.
    topics_to_subscribe: Union[List[str], None] = None
    topic_to_subscribe: Union[str, None] = None
    processor_name: str
    bootstrap_servers: str
    group_id: str
    auto_offset_reset: str = "latest"
    enable_auto_commit: bool = True
    security_config: Union[KafkaSecurityConfig, None] = None
    redis_store_config: Union[RedisStoreConfig, None] = None


def resolve_topics(
    topics: List[str] | None,
    topic: str | None,
    owner: str,
    old_name: str,
    new_name: str,
) -> tuple[str, ...]:
    """
    Turns the topic arguments of a consumer or a deserializer into one tuple.

    Duplicates are dropped and the order is kept. The single-topic argument is
    the pre-0.9.8b19 spelling: it still works, with a ``DeprecationWarning``,
    until 0.10.0.

    :param topics: The list of topics, the current spelling.
    :param topic: The single topic, the deprecated spelling.
    :param owner: Who received the arguments, named in the error text.
    :param old_name: Name of the deprecated argument, for the messages.
    :param new_name: Name of the current argument, for the messages.

    :returns: The topics to subscribe to, in the given order, without duplicates.

    :raises ConfigurationError: if both or neither argument is set, or if the
                                list is empty or holds an empty name.
    """
    if topics is not None and topic is not None:
        raise ConfigurationError(
            f"{owner}: set {new_name} only, not together with {old_name}"
        )

    if topic is not None:
        warnings.warn(
            f"{old_name} is deprecated and is removed in 0.10.0: "
            f"use {new_name}=[topic]",
            DeprecationWarning,
            stacklevel=3,
        )
        topics = [topic]

    # A string is iterable too: without this check "ab" would become the
    # topics "a" and "b".
    if isinstance(topics, str):
        raise ConfigurationError(
            f"{owner}: {new_name} must be a list of topics, not a string"
        )

    if not topics:
        raise ConfigurationError(f"{owner}: {new_name} must name a topic")

    if not all(isinstance(name, str) and name for name in topics):
        raise ConfigurationError(
            f"{owner}: every entry of {new_name} must be a non-empty topic name"
        )

    return tuple(dict.fromkeys(topics))
