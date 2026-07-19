# YouTube → Pinterest Publishing Pipeline

An automation pipeline that turns a YouTube channel's video catalog into a queued, AI-written Pinterest posting workflow — with a human still in the loop for the final publish click.

## What it does

1. **Pulls the full video catalog** from a YouTube channel via the YouTube Data API (not just recent uploads — the whole history), including view counts and duration, and classifies each video as a Short or a long-form video.
2. **Builds a prioritized posting queue**, interleaving top-performing long videos and Shorts by view count, while skipping anything already posted (tracked in a local progress file).
3. **Downloads and reprocesses each thumbnail** to Pinterest's preferred 2:3 aspect ratio (center-cropping intelligently based on the source image's orientation, rather than naively squashing it).
4. **Generates a localized Pinterest title + description** for each video using the Claude API — not a template fill-in, but a real per-video generation call, producing a title and a description with relevant hashtags.
5. **Drives an already-authenticated Chrome session via Selenium** (connected through the DevTools debugging port, so it reuses your existing logged-in browser instead of spinning up a fresh automated one that Pinterest would immediately flag) to fill in Pinterest's pin-creation form: image, title, description, destination link.
6. **Stops and waits for a human** to actually click "Publish" in the browser before moving to the next video — the script fills the form, but doesn't take the final publishing action itself.

## Why it's built this way

Pinterest's public API has no concept of a "draft" pin — anything created through the API goes live immediately. Full browser automation of the pin-creation UI, paused right before the publish click, was the practical way to get AI-assisted, queued posting while keeping an actual human decision as the last step of every single post.

## Tech stack

- Python
- Selenium (attached to an existing Chrome DevTools session, not a fresh automated browser)
- YouTube Data API v3
- Anthropic Claude API (per-video title/description generation)
- Pillow (thumbnail cropping/resizing)

## Setup

```bash
pip install requests anthropic selenium webdriver-manager pillow

export YOUTUBE_API_KEY="..."
export YOUTUBE_CHANNEL_ID="UC..."
export ANTHROPIC_API_KEY="sk-ant-..."
```

Launch Chrome with remote debugging enabled first:

```
chrome.exe --remote-debugging-port=9111 --user-data-dir="C:\chrome_debug" --no-sandbox
```

Then run:

```bash
python3 main.py
```

The script builds the queue on first run, then works through it one video at a time — filling in each Pinterest pin and waiting for a real "Enter" confirmation in the terminal after you've published it in the browser, so nothing gets marked as posted unless it actually was.
