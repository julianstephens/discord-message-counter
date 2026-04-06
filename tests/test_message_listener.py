import json
from collections import defaultdict
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest

from discord_message_counter.message_listener import DiscordClient

GUILD_ID = "999"
OTHER_GUILD_ID = "888"


@pytest.fixture
def bucket():
    return MagicMock()


@pytest.fixture
def client(bucket, mocker):
    bot_user = MagicMock()
    mocker.patch.object(
        DiscordClient, "user", new_callable=PropertyMock, return_value=bot_user
    )
    with patch("discord.Client.__init__", return_value=None):
        c = DiscordClient.__new__(DiscordClient)
        c.bucket = bucket
        c._guild_user_counts = defaultdict(lambda: defaultdict(int))
        c._guild_total_counts = defaultdict(int)
        c._dirty_guilds = set()
        c._bot_user = bot_user  # type: ignore
        return c


def make_message(author_id: int, guild_id: str | None = GUILD_ID):
    msg = MagicMock()
    msg.author = MagicMock(id=author_id)
    if guild_id is None:
        msg.guild = None
    else:
        msg.guild = MagicMock(id=int(guild_id))
    return msg


# ---------------------------------------------------------------------------
# on_message
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_message_increments_user_count(client):
    await client.on_message(make_message(111))
    assert client._guild_user_counts[GUILD_ID]["111"] == 1


@pytest.mark.asyncio
async def test_on_message_increments_total_count(client):
    await client.on_message(make_message(111))
    assert client._guild_total_counts[GUILD_ID] == 1


@pytest.mark.asyncio
async def test_on_message_multiple_users(client):
    await client.on_message(make_message(111))
    await client.on_message(make_message(222))
    await client.on_message(make_message(111))

    assert client._guild_user_counts[GUILD_ID]["111"] == 2
    assert client._guild_user_counts[GUILD_ID]["222"] == 1
    assert client._guild_total_counts[GUILD_ID] == 3


@pytest.mark.asyncio
async def test_on_message_multiple_guilds_are_isolated(client):
    await client.on_message(make_message(111, guild_id=GUILD_ID))
    await client.on_message(make_message(111, guild_id=OTHER_GUILD_ID))

    assert client._guild_total_counts[GUILD_ID] == 1
    assert client._guild_total_counts[OTHER_GUILD_ID] == 1
    assert client._guild_user_counts[GUILD_ID]["111"] == 1
    assert client._guild_user_counts[OTHER_GUILD_ID]["111"] == 1


@pytest.mark.asyncio
async def test_on_message_adds_guild_to_dirty_set(client):
    await client.on_message(make_message(111))
    assert GUILD_ID in client._dirty_guilds


@pytest.mark.asyncio
async def test_on_message_ignores_dm(client):
    await client.on_message(make_message(111, guild_id=None))
    assert client._guild_total_counts == {}
    assert GUILD_ID not in client._dirty_guilds


@pytest.mark.asyncio
async def test_on_message_ignores_own_messages(client):
    msg = MagicMock()
    msg.guild = MagicMock(id=int(GUILD_ID))
    msg.author = client._bot_user
    await client.on_message(msg)
    assert client._guild_total_counts[GUILD_ID] == 0
    assert GUILD_ID not in client._dirty_guilds


# ---------------------------------------------------------------------------
# _blob_name
# ---------------------------------------------------------------------------


def test_blob_name(client):
    assert client._blob_name("12345") == "12345/message_counts.json"


# ---------------------------------------------------------------------------
# _read_blob / _write_blob
# ---------------------------------------------------------------------------


def test_read_blob(client, bucket):
    data = {"total": 5, "users": {"123": 3, "456": 2}}
    blob_mock = MagicMock()
    blob_mock.download_as_text.return_value = json.dumps(data)
    bucket.blob.return_value = blob_mock

    result = client._read_blob(GUILD_ID)

    bucket.blob.assert_called_once_with(f"{GUILD_ID}/message_counts.json")
    assert result == data


def test_write_blob(client, bucket):
    data = {"total": 7, "users": {"789": 7}}
    blob_mock = MagicMock()
    bucket.blob.return_value = blob_mock

    client._write_blob(GUILD_ID, data)

    bucket.blob.assert_called_once_with(f"{GUILD_ID}/message_counts.json")
    blob_mock.upload_from_string.assert_called_once_with(
        json.dumps(data), content_type="application/json"
    )


# ---------------------------------------------------------------------------
# _load_counts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_load_counts_populates_guild_slot(client):
    data = {"total": 10, "users": {"111": 6, "222": 4}}
    with patch.object(client, "_read_blob", return_value=data):
        await client._load_counts(GUILD_ID)

    assert client._guild_total_counts[GUILD_ID] == 10
    assert client._guild_user_counts[GUILD_ID]["111"] == 6
    assert client._guild_user_counts[GUILD_ID]["222"] == 4


@pytest.mark.asyncio
async def test_load_counts_does_not_affect_other_guilds(client):
    data = {"total": 5, "users": {"111": 5}}
    with patch.object(client, "_read_blob", return_value=data):
        await client._load_counts(GUILD_ID)

    assert client._guild_total_counts[OTHER_GUILD_ID] == 0


@pytest.mark.asyncio
async def test_load_counts_starts_fresh_on_error(client):
    with patch.object(client, "_read_blob", side_effect=Exception("not found")):
        await client._load_counts(GUILD_ID)

    assert client._guild_total_counts[GUILD_ID] == 0
    assert len(client._guild_user_counts[GUILD_ID]) == 0


# ---------------------------------------------------------------------------
# _sync_counts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sync_counts_writes_dirty_guild(client):
    client._dirty_guilds = {GUILD_ID}
    client._guild_total_counts[GUILD_ID] = 3
    client._guild_user_counts[GUILD_ID]["111"] = 3

    write_mock = MagicMock()
    with patch.object(client, "_write_blob", write_mock):
        await client._sync_counts()

    write_mock.assert_called_once_with(GUILD_ID, {"total": 3, "users": {"111": 3}})
    assert GUILD_ID not in client._dirty_guilds


@pytest.mark.asyncio
async def test_sync_counts_writes_all_dirty_guilds(client):
    client._dirty_guilds = {GUILD_ID, OTHER_GUILD_ID}
    client._guild_total_counts[GUILD_ID] = 1
    client._guild_total_counts[OTHER_GUILD_ID] = 2

    write_mock = MagicMock()
    with patch.object(client, "_write_blob", write_mock):
        await client._sync_counts()

    assert write_mock.call_count == 2
    assert client._dirty_guilds == set()


@pytest.mark.asyncio
async def test_sync_counts_skips_when_no_dirty_guilds(client):
    client._dirty_guilds = set()
    write_mock = MagicMock()
    with patch.object(client, "_write_blob", write_mock):
        await client._sync_counts()

    write_mock.assert_not_called()


@pytest.mark.asyncio
async def test_sync_counts_restores_dirty_guild_on_failure(client):
    client._dirty_guilds = {GUILD_ID}
    client._guild_total_counts[GUILD_ID] = 1

    with patch.object(client, "_write_blob", side_effect=Exception("gcs error")):
        await client._sync_counts()

    assert GUILD_ID in client._dirty_guilds


# ---------------------------------------------------------------------------
# on_close
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_close_syncs_counts(client):
    client._dirty_guilds = {GUILD_ID}

    sync_mock = AsyncMock()
    with patch.object(client, "_sync_counts", sync_mock):
        await client.on_close()

    sync_mock.assert_awaited_once()


# ---------------------------------------------------------------------------
# on_guild_join
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_guild_join_loads_counts(client):
    load_mock = AsyncMock()
    with patch.object(client, "_load_counts", load_mock):
        guild = MagicMock(id=int(GUILD_ID))
        await client.on_guild_join(guild)

    load_mock.assert_awaited_once_with(GUILD_ID)
