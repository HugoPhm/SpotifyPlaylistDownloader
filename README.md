# Spotify to M4A/MP3 Downloader
A simple tool to download Spotify songs, albums, or playlists as M4A or MP3 files using Spotipy and youtube-dl.

## Setup Instructions
- You need to set SPOTIPY_CLIENT_ID and SPOTIPY_CLIENT_SECRET in a .env file
- Optionally set DEFAULT_OUTPUT_LOCATION in .env to change the default download location
- Pip install -r requirements.txt to install dependencies  


## Usage
- Run main.py to open the GUI  
- Fill in your Spotify URL (song, album, or playlist)
- Select the format (M4A or MP3)
- Select the output location (optional, defaults to DEFAULT_OUTPUT_LOCATION in .env)
- Click Download to start downloading

