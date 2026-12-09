"""What the public web demo needs from AWS: request counters and two secrets.

Counters live in DynamoDB so a limit holds across Lambda instances and cold starts.
`MemoryQuota` is the same contract for a local run. boto3 is the `aws` extra.
"""

import os
import time
from typing import Any


class MemoryQuota:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def take(self, key: str, limit: int) -> bool:
        """Count one use of `key`. False once `limit` uses have been counted."""
        used = self.counts.get(key, 0)
        if used >= limit:
            return False
        self.counts[key] = used + 1
        return True


class DynamoQuota:
    """One conditional update per use: atomic, and it fails closed on any other error."""

    def __init__(self, table: str, client: Any = None) -> None:
        if client is None:
            import boto3

            client = boto3.client("dynamodb")
        self.table, self.client = table, client

    def take(self, key: str, limit: int) -> bool:
        if limit <= 0:
            return False
        try:
            self.client.update_item(
                TableName=self.table,
                Key={"key": {"S": key}},
                UpdateExpression="ADD uses :one SET expires = if_not_exists(expires, :expires)",
                ConditionExpression="attribute_not_exists(uses) OR uses < :limit",
                ExpressionAttributeValues={
                    ":one": {"N": "1"},
                    ":limit": {"N": str(limit)},
                    # Keys carry their own hour or day; this only lets TTL clean them up.
                    ":expires": {"N": str(int(time.time()) + 3 * 86400)},
                },
            )
        except self.client.exceptions.ConditionalCheckFailedException:
            return False
        return True


def load_secrets(names: tuple[str, ...], client: Any = None) -> None:
    """For each NAME with a NAME_PARAM variable, read that SSM SecureString into NAME.
    A parameter that does not exist leaves NAME unset, so the feature it feeds stays off."""
    wanted = {n: p for n in names if (p := os.environ.get(f"{n}_PARAM")) and not os.environ.get(n)}
    if not wanted:
        return
    if client is None:
        import boto3

        client = boto3.client("ssm")
    for name, param in wanted.items():
        try:
            found = client.get_parameter(Name=param, WithDecryption=True)
        except client.exceptions.ParameterNotFound:
            continue
        os.environ[name] = found["Parameter"]["Value"]
