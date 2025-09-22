# QoSpot

**Transfer Qobuz playlists to Spotify**

Personal little script to sync my playlists, nothing fancy.
Sharing it because i thougt it might be useful, if interest i can add the favorites transfer
Thank you 'claude code' for taking care of the boring part.
You will need a qobuz app-id, this is the difficult part but by looking at the web player login you can easily retrieve it.

## Features

- Export Qobuz playlists to CSV files
- Import playlists and albums to Spotify with smart track matching
- ISRC-based matching for accurate track identification
- Batch processing with rate limiting
- Detailed transfer reports

## Quick Start

### Prerequisites
- Python 3.8+
- Qobuz account
- Spotify account

### Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/qospot.git
cd qospot

# Install dependencies
pip install -r requirements.txt

# Set up credentials
cp .env.example .env
# Edit .env with your API credentials
```

## API Setup

### Qobuz
1. Get an app_id from Qobuz
2. Add credentials to `.env`:
   - `QOBUZ_APP_ID`
   - `QOBUZ_EMAIL` and `QOBUZ_PASSWORD`

### Spotify
1. Create app at [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Add redirect URI: `http://127.0.0.1:8888/callback`
3. Add to `.env`:
   - `SPOTIFY_CLIENT_ID`
   - `SPOTIFY_CLIENT_SECRET`

## Usage

### Export from Qobuz

```bash
# Export all playlists
python qobuz_export.py

# Export specific playlist by ID
python qobuz_export.py --playlist PLAYLIST_ID

# Export to custom directory
python qobuz_export.py --output-dir my_exports
```

### Import to Spotify

```bash
# Import from CSV file
python spotify_import.py --csv qobuz_export.csv

# Import from directory of CSVs
python spotify_import.py --dir qobuz_playlists/

# Import with options
python spotify_import.py --csv file.csv --skip-existing
```

## Command Options

### qobuz_export.py
- `--playlist ID`: Export specific playlist by ID
- `--output-dir DIR`: Output directory (default: `qobuz_playlists/`)

### spotify_import.py
- `--csv FILE`: Import from CSV file
- `--dir DIR`: Import all CSVs from directory
- `--skip-existing`: Skip existing playlists
- `--merge-existing`: Add to existing playlists
- `--force-new`: Create new playlists with timestamp

## Example Workflow

```bash
# Export all playlists from Qobuz
python qobuz_export.py

# Import them to Spotify
python spotify_import.py --dir qobuz_playlists/ --skip-existing
```

## Configuration

Edit `.env` file:

```env
# Qobuz
QOBUZ_APP_ID=your_app_id
QOBUZ_EMAIL=your_email
QOBUZ_PASSWORD=your_password

# Spotify
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
SPOTIFY_REDIRECT_URI=http://localhost:8888/callback
```

## Output Files

### qobuz_export.py
- `qobuz_playlists/`: Directory containing individual playlist CSV files
- `qobuz_playlists/_playlists_index.csv`: Master index of all exported playlists

### spotify_import.py
- `transfer_report.txt`: Summary of transfer results
- `unmatched_tracks.csv`: Tracks that couldn't be found on Spotify

## Troubleshooting

- **Authentication issues**: Delete `.cache*` files and re-authenticate
- **No tracks found**: Verify Qobuz subscription and API credentials
- **Region restrictions**: Some tracks may not be available in your region
- **Debug mode**: Set `DEBUG=true` in `.env` for detailed logging

## Contributing

Contributions welcome! Please submit a Pull Request.

## License

MIT License - see [LICENSE](LICENSE) file.

## Disclaimer

For personal use only. Please respect the terms of service of both Qobuz and Spotify.

## Dependencies

- [Spotipy](https://spotipy.readthedocs.io/) - Spotify Web API wrapper
- [Requests](https://requests.readthedocs.io/) - HTTP library
- [Pandas](https://pandas.pydata.org/) - Data manipulation
- [Python-dotenv](https://pypi.org/project/python-dotenv/) - Environment management
