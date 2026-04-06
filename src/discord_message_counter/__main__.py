import logging
import os
import sys
from google.cloud import storage
from .message_listener import DiscordClient


logging.basicConfig(level=logging.INFO, stream=sys.stdout)
log = logging.getLogger(__name__)


def main():
    storage_client = storage.Client()

    bot_token = os.getenv("DISCORD_BOT_TOKEN")
    bucket_name = os.getenv("GCS_BUCKET_NAME")
    if not bot_token:
        log.error("DISCORD_BOT_TOKEN environment variable is not set.")
        raise ValueError
    if not bucket_name:
        log.error("GCS_BUCKET_NAME environment variable is not set.")
        raise ValueError

    bucket = storage_client.get_bucket(bucket_or_name=bucket_name)

    client = DiscordClient(log_name=log.name, bucket=bucket)
    client.run(bot_token)


if __name__ == "__main__":
    main()
