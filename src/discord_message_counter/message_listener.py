import asyncio
import json
import logging
from collections import defaultdict

import discord
from google.cloud import storage


SYNC_INTERVAL_SECONDS = 60


class DiscordClient(discord.Client):
    def __init__(self, log_name: str, bucket: storage.Bucket, *args, **kwargs):
        self.log = logging.getLogger(log_name + ".DiscordClient")
        self.bucket = bucket
        self._guild_user_counts: dict[str, dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._guild_total_counts: dict[str, int] = defaultdict(int)
        self._dirty_guilds: set[str] = set()
        intents = discord.Intents.default()
        super().__init__(intents=intents, *args, **kwargs)

    async def on_ready(self):
        self.log.info(f"Logged in as {self.user}")
        for guild in self.guilds:
            await self._load_counts(str(guild.id))
        self.loop.create_task(self._periodic_sync())

    async def on_guild_join(self, guild: discord.Guild):
        self.log.info(f"Joined guild {guild.id}")
        await self._load_counts(str(guild.id))

    async def on_message(self, message):
        if message.guild is None:
            return
        if message.author == self.user:
            return
        guild_id = str(message.guild.id)
        user_id = str(message.author.id)
        self._guild_user_counts[guild_id][user_id] += 1
        self._guild_total_counts[guild_id] += 1
        self._dirty_guilds.add(guild_id)
        self.log.info(
            f"Message from {message.author} in guild {guild_id} "
            f"(guild total: {self._guild_total_counts[guild_id]})"
        )

    async def on_close(self):
        await self._sync_counts()

    def _blob_name(self, guild_id: str) -> str:
        return f"{guild_id}/message_counts.json"

    def _read_blob(self, guild_id: str) -> dict:
        blob = self.bucket.blob(self._blob_name(guild_id))
        return json.loads(blob.download_as_text())

    def _write_blob(self, guild_id: str, data: dict):
        blob = self.bucket.blob(self._blob_name(guild_id))
        blob.upload_from_string(json.dumps(data), content_type="application/json")

    async def _load_counts(self, guild_id: str):
        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(None, self._read_blob, guild_id)
            self._guild_user_counts[guild_id] = defaultdict(int, data.get("users", {}))
            self._guild_total_counts[guild_id] = data.get("total", 0)
            self.log.info(
                f"Loaded counts for guild {guild_id}: "
                f"{self._guild_total_counts[guild_id]} total messages"
            )
        except Exception as e:
            self.log.warning(
                f"Could not load counts for guild {guild_id}: {e}. Starting fresh."
            )

    async def _sync_counts(self):
        if not self._dirty_guilds:
            return
        guilds_to_sync = list(self._dirty_guilds)
        loop = asyncio.get_running_loop()
        for guild_id in guilds_to_sync:
            self._dirty_guilds.discard(guild_id)
            data = {
                "total": self._guild_total_counts[guild_id],
                "users": dict(self._guild_user_counts[guild_id]),
            }
            try:
                await loop.run_in_executor(None, self._write_blob, guild_id, data)
                self.log.info(
                    f"Synced counts for guild {guild_id}: "
                    f"{self._guild_total_counts[guild_id]} total messages"
                )
            except Exception as e:
                self._dirty_guilds.add(guild_id)  # retry on next interval
                self.log.error(f"Failed to sync counts for guild {guild_id}: {e}")

    async def _periodic_sync(self):
        while True:
            await asyncio.sleep(SYNC_INTERVAL_SECONDS)
            await self._sync_counts()
