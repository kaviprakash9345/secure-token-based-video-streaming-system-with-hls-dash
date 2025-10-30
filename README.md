# DynamiProject - Secure Video Streaming Platform

A secure video streaming platform with temporary access tokens and advanced security features.

## Features

- **Secure Token-Based Access**: JWT tokens with configurable expiry times
- **HLS Streaming**: Packet-based video streaming using HLS (HTTP Live Streaming)
- **Fullscreen Enforcement**: Videos can only be watched in fullscreen mode
- **Session Security**: Automatic session expiry on tab switch, minimize, or right-click
- **Token Validation**: Server-side validation for all video chunk requests

## Setup Instructions

### Prerequisites
- Python 3.8+
- FFmpeg installed and available in PATH

### Installation

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Create a `.env` file with your configuration:
```
SECRET_KEY=your-secret-key-here
TOKEN_EXPIRY_MINUTES=5
```

3. Create directories for videos and HLS output:
```bash
mkdir videos
mkdir hls_output
```

4. Place your video files in the `videos` directory

### Running the Application

1. Start the Flask server:
```bash
python app.py
```

2. Open your browser and navigate to `http://localhost:5000`

## API Endpoints

- `GET /` - Main page with video player
- `POST /generate_token/<video_id>` - Generate access token for a video
- `GET /video/<video_id>/<token>/playlist.m3u8` - Get HLS playlist
- `GET /video/<video_id>/<token>/<segment>` - Get video segments
- `POST /expire_token` - Manually expire a token

## Security Features

- JWT token validation on every request
- Automatic token expiry on user actions (minimize, tab switch, right-click)
- HLS streaming prevents direct video file access
- CORS protection
- Fullscreen-only video playback

## Directory Structure

```
project/
├── app.py              # Main Flask application
├── video_processor.py  # FFmpeg HLS conversion utilities
├── static/
│   ├── style.css      # Frontend styles
│   └── script.js      # Frontend JavaScript
├── templates/
│   └── index.html     # Main HTML template
├── videos/            # Source video files
├── hls_output/        # Generated HLS files
└── requirements.txt   # Python dependencies
```
