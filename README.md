# Discord Message Counter

A Discord bot that counts messages per user in each guild it is a member of and stores the counts in Google Cloud Storage.

## Features

- Counts messages per user in each guild the bot is a member of
- Maintains per-guild total message counts
- Stores message counts in Google Cloud Storage
- Loads counts from GCS on startup
- Periodically syncs updated counts back to GCS
- Ignores messages from the bot itself and direct messages

## Requirements

- [uv](https://docs.astral.sh/uv)
- [gcloud CLI](https://docs.cloud.google.com/sdk/docs/install-sdk)
- A Google Cloud project with a storage bucket to store message counts

## Setup

1. Clone this repository: `git clone https://github.com/julianstephens/discord-message-counter.git`
2. Navigate into the project directory: `cd discord-message-counter`
3. Install the required dependencies with [uv](https://docs.astral.sh/uv/getting-started/installation/): `uv sync && source venv/bin/activate`
4. Set up your Google Cloud service account credentials with the [gcloud CLI](https://docs.cloud.google.com/sdk/docs/install-sdk).
5. Create a `.env` file or set environment variables for your Discord bot token and the GCS bucket name where message counts will be stored:

   ```
   DISCORD_TOKEN=your_discord_bot_token
   GCS_BUCKET_NAME=your_bucket_name
   ```

6. Install the bot in your Discord server by creating a bot application in the [Discord Developer Portal](https://discord.com/developers/applications), generating an OAuth2 invite URL with the `bot` scope and appropriate permissions, and visiting the URL to add the bot to your server.

7. Run the bot: `dmc`
