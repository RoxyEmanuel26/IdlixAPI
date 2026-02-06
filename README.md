# IdlixAPI - Movie Streaming Scraper

A high-performance, asynchronous REST API wrapper for IDLIX. Built with FastAPI and `curl_cffi` to provide fast, non-blocking access to movies, series, and streaming links.

## Features

- 🚀 **High Performance**: Fully asynchronous architecture using `curl_cffi` and `FastAPI`.
- 🔍 **Smart Scraping**: Auto-detects active IDLIX domains and handles redirects.
- 🎥 **Streaming Support**: Extracts M3U8 playlists and supports quality selection.
- ⏬ **Downloader**: Built-in video downloader with subtitle embedding support (requires FFmpeg).
- 🧩 **Robust**: Fallback mechanisms and browser impersonation to bypass protections.

## Quick Start

### Local Development

1.  **Clone the repository**
2.  **Install dependencies**:
    ```bash
    pip install -r requirements.txt
    ```
3.  **Setup Environment**:
    Copy `.env.example` to `.env` and set your API key (optional but recommended).
4.  **Run the server**:
    ```bash
    python -m uvicorn app.main:app --reload
    ```
5.  **Access API**:
    Open `http://localhost:8080/docs` to see the interactive documentation.

### Deployment (Docker)

The project includes a production-ready `Dockerfile`.

**Run with Docker Compose (Recommended):**
```yaml
version: '3.8'
services:
  api:
    build: .
    ports:
      - "8080:8080"
    environment:
      - APP_ENV=production
      - API_KEY=your_secret_key
```

## Hosting Guide

### 1. Render (Free Tier)
1. Push to GitHub.
2. Create **Web Service** on Render.
3. Connect repo and select **Docker** runtime.
4. Set Environment Variables (`APP_ENV=production`, `API_KEY=...`).
5. Deploy!

### 2. Railway
1. Create new project from GitHub repo.
2. Railway detects Dockerfile automatically.
3. Add variables in **Variables** tab.
4. Generate domain in **Settings**.

## Endpoints

- `GET /v1/featured` - Get featured movies
- `GET /v1/search?q=...` - Search for content
- `GET /v1/latest` - Get latest releases
- `POST /v1/video-info` - Get video details (ID, poster, etc.)
- `POST /v1/get-stream` - Get M3U8 streaming link
- `POST /v1/download` - Download video (Server-side)

## License
Private / Personal Use
