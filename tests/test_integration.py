"""
Integration tests: high-volume multi-guild message simulation.

Scenario: NUM_GUILDS servers each with NUM_CHANNELS channels and NUM_USERS members.
Messages are generated per guild, shuffled to interleave across guilds, then
delivered concurrently through on_message. The listener counts only by guild+user
(channels are transparent to it), so channel IDs are included in messages for
realism but not asserted on.
"""

import random
import threading
from collections import defaultdict
from unittest.mock import MagicMock, PropertyMock

import pytest

from discord_message_counter.message_listener import DiscordClient

NUM_GUILDS = 4
NUM_CHANNELS = 5  # > 3
NUM_USERS = 55  # > 50
MESSAGES_PER_GUILD = 500


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def guild_id(i: int) -> str:
    return str(10_000 + i)


def user_id(i: int) -> str:
    return str(20_000 + i)


def make_message(g_id: str, u_id: str, ch_id: int) -> MagicMock:
    msg = MagicMock()
    msg.guild = MagicMock(id=int(g_id))
    msg.author = MagicMock(id=int(u_id))
    msg.channel = MagicMock(id=ch_id)
    return msg


def build_scenario(seed: int):
    """
    Returns (guild_ids, user_ids, messages, expected_user_counts, expected_totals).
    Messages are shuffled so deliveries interleave across guilds.
    """
    rng = random.Random(seed)

    guild_ids = [guild_id(i) for i in range(NUM_GUILDS)]
    user_ids = [user_id(i) for i in range(NUM_USERS)]
    channel_ids = list(range(30_000, 30_000 + NUM_CHANNELS))

    expected_user_counts: dict[str, dict[str, int]] = {
        g: defaultdict(int) for g in guild_ids
    }
    expected_totals: dict[str, int] = {g: 0 for g in guild_ids}

    messages = []
    for g in guild_ids:
        for _ in range(MESSAGES_PER_GUILD):
            u = rng.choice(user_ids)
            ch = rng.choice(channel_ids)
            messages.append(make_message(g, u, ch))
            expected_user_counts[g][u] += 1
            expected_totals[g] += 1

    rng.shuffle(messages)
    return guild_ids, user_ids, messages, expected_user_counts, expected_totals


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def client(mocker):
    bot_user = MagicMock()
    mocker.patch.object(
        DiscordClient, "user", new_callable=PropertyMock, return_value=bot_user
    )
    mocker.patch("discord.Client.__init__", return_value=None)
    c = DiscordClient.__new__(DiscordClient)
    c.bucket = MagicMock()
    c._guild_user_counts = defaultdict(lambda: defaultdict(int))
    c._guild_total_counts = defaultdict(int)
    c._dirty_guilds = set()
    c._bot_user = bot_user  # type: ignore
    return c


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_per_user_counts_accurate_after_high_volume(client):
    guild_ids, user_ids, messages, expected_user_counts, _ = build_scenario(42)

    for msg in messages:
        await client.on_message(msg)

    for g in guild_ids:
        for u in user_ids:
            assert client._guild_user_counts[g][u] == expected_user_counts[g][u], (
                f"User {u} count wrong in guild {g}: "
                f"got {client._guild_user_counts[g][u]}, "
                f"expected {expected_user_counts[g][u]}"
            )


@pytest.mark.asyncio
async def test_total_counts_accurate_after_high_volume(client):
    guild_ids, _, messages, _, expected_totals = build_scenario(42)

    for msg in messages:
        await client.on_message(msg)

    for g in guild_ids:
        assert client._guild_total_counts[g] == expected_totals[g], (
            f"Total count wrong for guild {g}: "
            f"got {client._guild_total_counts[g]}, expected {expected_totals[g]}"
        )


@pytest.mark.asyncio
async def test_guild_counts_are_isolated(client):
    """Messages to one guild must never affect another guild's counters."""
    guild_ids, _, messages, expected_user_counts, expected_totals = build_scenario(7)

    for msg in messages:
        await client.on_message(msg)

    # Each guild's total must equal exactly its own message count
    total_across_guilds = sum(client._guild_total_counts[g] for g in guild_ids)
    assert total_across_guilds == NUM_GUILDS * MESSAGES_PER_GUILD

    for g in guild_ids:
        assert client._guild_total_counts[g] == expected_totals[g]


@pytest.mark.asyncio
async def test_all_guilds_dirty_after_messages(client):
    guild_ids, _, messages, _, _ = build_scenario(1)

    for msg in messages:
        await client.on_message(msg)

    assert client._dirty_guilds == set(guild_ids)


@pytest.mark.asyncio
async def test_sync_writes_accurate_data_for_every_guild(client, mocker):
    guild_ids, user_ids, messages, expected_user_counts, expected_totals = (
        build_scenario(99)
    )

    for msg in messages:
        await client.on_message(msg)

    # Capture what _write_blob is called with; use a lock since run_in_executor
    # calls _write_blob from a thread pool worker.
    written: dict[str, dict] = {}
    lock = threading.Lock()

    def capture_write(g_id: str, data: dict):
        with lock:
            written[g_id] = data

    mocker.patch.object(client, "_write_blob", side_effect=capture_write)
    await client._sync_counts()

    assert set(written.keys()) == set(
        guild_ids
    ), f"Missing GCS writes for guilds: {set(guild_ids) - set(written.keys())}"

    for g in guild_ids:
        assert (
            written[g]["total"] == expected_totals[g]
        ), f"Synced total wrong for guild {g}"
        for u, expected_count in expected_user_counts[g].items():
            assert (
                written[g]["users"].get(u, 0) == expected_count
            ), f"Synced user {u} count wrong in guild {g}"


@pytest.mark.asyncio
async def test_dirty_guilds_cleared_after_successful_sync(client, mocker):
    guild_ids, _, messages, _, _ = build_scenario(5)

    for msg in messages:
        await client.on_message(msg)

    mocker.patch.object(client, "_write_blob")
    await client._sync_counts()

    assert client._dirty_guilds == set()


@pytest.mark.asyncio
async def test_partial_sync_failure_keeps_failing_guild_dirty(client, mocker):
    guild_ids, _, messages, _, _ = build_scenario(13)

    for msg in messages:
        await client.on_message(msg)

    failing_guild = guild_ids[0]
    successful_guilds = guild_ids[1:]

    def selective_fail(g_id: str, data: dict):
        if g_id == failing_guild:
            raise Exception("simulated GCS failure")

    mocker.patch.object(client, "_write_blob", side_effect=selective_fail)
    await client._sync_counts()

    assert failing_guild in client._dirty_guilds
    for g in successful_guilds:
        assert g not in client._dirty_guilds


@pytest.mark.asyncio
async def test_second_sync_retries_previously_failed_guild(client, mocker):
    guild_ids, _, messages, _, expected_totals = build_scenario(17)

    for msg in messages:
        await client.on_message(msg)

    failing_guild = guild_ids[0]
    call_counts: dict[str, int] = defaultdict(int)

    def fail_first_call(g_id: str, data: dict):
        call_counts[g_id] += 1
        if g_id == failing_guild and call_counts[g_id] == 1:
            raise Exception("transient GCS failure")

    mocker.patch.object(client, "_write_blob", side_effect=fail_first_call)
    await client._sync_counts()  # first attempt — failing_guild stays dirty
    await client._sync_counts()  # retry — should succeed this time

    assert client._dirty_guilds == set()
    assert call_counts[failing_guild] == 2
