# Template Engine

A Discord bot that builds whole servers from templates, and the website that goes with it. People pick a design on the
website (or run a command), and the bot creates the categories, channels and roles in their server. Around that sit points and a
shop, TE Premium, tickets with web transcripts, workspaces for teams, moderation tools, and an Owner Panel to run it all.

The bot's public name (currently 𝘁𝗼𝗯𝗶) is a setting in the Owner Panel, so the text in the code says "Template Engine" and "TE".

## The three parts

| Part | What it is | Where it runs | Entry point |
|---|---|---|---|
| **Bot** | discord.py bot with slash commands, buttons and background tasks | Render (web service) | `python main.py` |
| **Website** | Flask app: the generator, shop, Owner Panel, Staff panel, workspaces, transcripts | Vercel | `keep_alive.py` (see `vercel.json`) |
| **Points API** | Tiny Express app that answers a member's points | optional | `npm start` (`server.js`) |

The bot and the website never talk to each other directly. They share one MongoDB database. The website writes a job
(for example "post this panel"), and the bot picks it up within seconds. When `BOT_URL` and `WAKE_SECRET` are set, the website also
knocks on the bot's door so the job starts at once (see `wake.py`).

## What is where

```
main.py            starts the bot and a small health server (also the wake-up door)
keep_alive.py      the website: every page and every /api/ route
cogs/features.py   most bot features: templates, tickets, points, shop, message log, owner jobs, schedulers
cogs/commands.py   slash commands
cogs/guard.py      media-only channels and smart slowmode
cogs/antiraid.py   raid protection for one server
cogs/partner.py    workspaces (the bot side)
cogs/staffmod.py   moderation done from the website's Staff panel
partners.py        workspaces: the rules and the database (no Discord in it)
bandwidth.py       measures the bot's outgoing traffic and slows background work before Render's limit
errorreport.py     the one error card every failed command, button and form shows
loopwatch.py       restarts a background task that crashed
healthlog.py       keeps the last error lines for the Bot health tab
wake.py            the signed knock from the website to the bot
brand.py           the bot's name as a setting (𝘁𝗼𝗯𝗶) applied to text
designs/, templates/   the website's look and pages
tests/             every test, with one command to run them
```

## Setting it up

You need Python 3.11 or newer (Render runs the bot on 3.11, the tests ran on 3.12 and 3.13), a MongoDB database and a Discord application with a bot.

```
pip install -r requirements.txt
```

Settings are environment variables. The ones you must set:

| Variable | What it is |
|---|---|
| `DISCORD_BOT_TOKEN` (or `BOT_TOKEN`) | The bot's token |
| `MONGO_URI` | MongoDB connection string, shared by the bot and the website |
| `SESSION_SECRET` | A long random text that signs the website's logins. Set it on the website's host. Without it the website makes a key from `DISCORD_CLIENT_SECRET`, so logins survive restarts |
| `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_REDIRECT_URI` | The Discord application used for "Log in with Discord" on the website |

Set these on the bot's host and on the website's host as shown:

| Variable | Where | What it is |
|---|---|---|
| `WAKE_SECRET` | bot and website | A shared password for the knock. Without it jobs still run, but up to 6 seconds later |
| `LOGO` | website | Link to the logo picture (a Discord attachment link). The site fetches it once, keeps its own copy and shows it in the top bar and as the tab icon, so the logo keeps working after Discord's link expires. Without it the text mark is shown |
| `BOT_URL` | website | The bot's public address, for example `https://your-bot.onrender.com` |
| `RENDER_EXTERNAL_URL` | bot | Render sets it. The bot opens its own `/health` every 10 minutes to stay awake |
| `OWNER_IDS` | bot and website | Extra owner Discord IDs, separated by commas. The built-in owner is in `cogs/features.py` |
| `WEBSITE_URL` | bot | The website's address, for links in messages |
| `GEMINI_API_KEY`, `GEMINI_MODELS` | bot | The AI that writes template designs. The models are optional |
| `BANDWIDTH_LIMIT_GB` | bot | Monthly outgoing limit to guard, 5 by default (Render's free plan) |
| `BANDWIDTH_ALREADY_USED_GB` | bot | Traffic already used this month when you first turn the guard on. It is read once |
| `BANDWIDTH_SAFETY` | bot | How much extra the guard counts as a margin, 1.10 (10%) by default |
| `PORT` | bot | Set by Render |

Channel and server IDs (`PREMIUM_DESIGN_CHANNEL_ID`, `NON_PREMIUM_DESIGN_CHANNEL_ID`, `WEBSITE_LOGIN_CHANNEL_ID`,
`SUBSCRIPTION_LOG_CHANNEL_ID`, `SHOP_LOG_CHANNEL_ID`, `PROMO_LOG_CHANNEL_ID`, `BROADCAST_CHANNEL_ID`, `BROADCAST_GUILD_ID`,
`BOOST_GUILD_ID`, `PREMIUM_ROLE_ID`, `PREMIUM_ROLE_GUILD_ID`, `PREMIUM_ROLE_NAME`) have defaults that point at the owner's own
servers. **If you run your own copy, set all of them.** The optional Roblox lookups use `ROBLOX_GROUP_ID`, `ROBLOX_UNIVERSE_ID`,
`ROBLOX_PLACE_ID`, `ROBLOX_OPEN_CLOUD_KEY` and `ROBLOX_COOKIE`. `DISCORD_SERVER_INVITE` is the support server link and
`DAILY_TIMEZONE` sets when the daily reward resets (Asia/Tokyo by default).

Never commit these values. Keep them in the host's settings.

### Running it on your computer

```
python main.py            # the bot, with its health server on PORT (10000 by default)
python keep_alive.py      # the website on port 5000
```

## The Render free plan and the bandwidth guard

Render's free plan allows 5 GB of outgoing traffic a month and suspends the service until the next month when it is used up.
Everything the bot sends counts: the database, Discord and the website's requests.

`bandwidth.py` reads the machine's own sent-bytes counter, keeps the monthly total in the database, and reacts:

| Share of the limit | What happens |
|---|---|
| 70% | The owner gets a DM. Nothing slows down |
| 85% | Background checks run 4 times slower, so website buttons can take up to half a minute |
| 95% | 12 times slower, and optional reading (the message log's start-up read) is skipped |

Commands, buttons and the security features (raid protection, media-only, smart slowmode) are never slowed down.
Everything goes back to normal on the 1st of the month. The Owner Panel's Bot health tab shows the measured total.
Render's own number can differ a little from the machine's counter, so the guard counts 10% extra as a margin (`BANDWIDTH_SAFETY`).

## Tests

```
pip install -r requirements-dev.txt
python3 tests/run_all.py              # everything
python3 tests/run_all.py --backend    # no browser needed, about a minute
python3 tests/run_all.py -k workspace # only tests with "workspace" in the name
```

`tests/backend` checks the logic with a fake database and fake Discord objects. `tests/browser` opens the website in
Chrome at phone, tablet and desktop sizes with mocked answers. Set `CHROME_PATH` to choose a browser, or run
`playwright install chromium`. None of the tests touch Discord, your real database or the internet.
Screenshots the browser tests take go to `tests/browser/_out/`, which git ignores.

## When something goes wrong

- **The bot is offline and Render says the bandwidth is used up.** Render suspends it until the month resets, unless a
  payment method is linked. After it is back, open the Owner Panel's Bot health tab to see what used the traffic.
- **A command says "Something went wrong" and gives a reference.** Search the log for that reference (`ref=...`). The line
  has the real error. The person is never shown the error text itself.
- **A background task stopped.** The watchdog restarts it within a minute and writes `[Watchdog]` to the log. A task that
  crashes 5 times in an hour is left stopped and reported. Restart the bot after fixing the cause.
- **Website buttons take several seconds.** Set `WAKE_SECRET` on both hosts and `BOT_URL` on the website.
