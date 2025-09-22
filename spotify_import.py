#!/usr/bin/env python3
"""
CSV to Spotify Playlist Import Script
Imports playlists from CSV files to Spotify
"""

import argparse
import os
import time
import logging
from typing import List, Optional
from dataclasses import dataclass
from glob import glob

import pandas as pd
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class Track:
    """Represents a track with metadata"""
    title: str
    artist: str
    album: str
    isrc: Optional[str] = None
    duration: Optional[int] = None


class PlaylistImporter:
    """Handles importing playlists from CSV to Spotify"""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str = "http://localhost:8888/callback"):
        """Initialize Spotify client"""
        # Need both scopes to properly control visibility and read playlists
        self.scope = "playlist-modify-private playlist-modify-public user-library-read playlist-read-private playlist-read-collaborative"

        self.sp = spotipy.Spotify(auth_manager=SpotifyOAuth(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            scope=self.scope
        ))

        self.user_id = self.sp.current_user()['id']
        logger.info(f"Successfully authenticated with Spotify as user {self.user_id}")

        # Statistics
        self.stats = {
            'playlists_created': 0,
            'tracks_found': 0,
            'tracks_not_found': 0,
            'errors': 0
        }

    def read_tracks_from_csv(self, csv_path: str) -> List[Track]:
        """Read tracks from a playlist CSV file"""
        tracks = []

        try:
            df = pd.read_csv(csv_path)

            # Filter for track entries
            track_rows = df[df['type'] == 'track']

            for _, row in track_rows.iterrows():
                title = row.get('title', '')
                artist = row.get('artist', '')
                album = row.get('album', '')
                isrc = row.get('isrc', None)
                duration = row.get('duration_ms', None)

                if title and artist:
                    tracks.append(Track(
                        title=str(title),
                        artist=str(artist),
                        album=str(album) if album else "",
                        isrc=str(isrc) if isrc and str(isrc) != 'nan' else None,
                        duration=int(duration) if duration and str(duration) != 'nan' else None
                    ))

        except Exception as e:
            logger.error(f"Error reading CSV file {csv_path}: {e}")

        return tracks

    def search_track(self, track: Track) -> Optional[str]:
        """Search for a track on Spotify and return its ID"""
        # Try searching with ISRC first (most accurate)
        if track.isrc:
            try:
                results = self.sp.search(q=f"isrc:{track.isrc}", type='track', limit=1)
                if results['tracks']['items']:
                    return results['tracks']['items'][0]['id']
            except Exception as e:
                logger.debug(f"ISRC search failed for {track.isrc}: {e}")

        # Clean up artist name - extract just the main artist
        artist_clean = track.artist
        if ',' in artist_clean:
            # Take only the first artist if multiple are listed
            artist_clean = artist_clean.split(',')[0].strip()
        if ' - ' in artist_clean:
            # Remove role descriptions (e.g., "Artist - Role")
            artist_clean = artist_clean.split(' - ')[0].strip()

        # Build query with length limit
        base_query = f"track:{track.title[:100]} artist:{artist_clean[:100]}"

        # If query is still too long, try simpler search
        if len(base_query) > 240:
            # Just search by track and first word of artist
            artist_first = artist_clean.split()[0] if artist_clean else ""
            base_query = f"{track.title[:100]} {artist_first[:50]}"

        try:
            results = self.sp.search(q=base_query, type='track', limit=10)

            # First, try to match with cleaned artist
            for item in results['tracks']['items']:
                spotify_title = item['name'].lower()
                spotify_artist = item['artists'][0]['name'].lower() if item['artists'] else ""

                if (spotify_title == track.title.lower() and
                    artist_clean.lower() in spotify_artist or spotify_artist in artist_clean.lower()):
                    return item['id']

            # Then try partial match on title
            for item in results['tracks']['items']:
                spotify_title = item['name'].lower()
                if track.title.lower() in spotify_title or spotify_title in track.title.lower():
                    # Check if any part of the artist matches
                    spotify_artist = item['artists'][0]['name'].lower() if item['artists'] else ""
                    artist_words = artist_clean.lower().split()
                    if any(word in spotify_artist for word in artist_words if len(word) > 2):
                        return item['id']

            # If no good match, return first result if title matches reasonably well
            if results['tracks']['items']:
                first_result = results['tracks']['items'][0]
                if track.title.lower() in first_result['name'].lower():
                    return first_result['id']

        except Exception as e:
            # If still failing, try even simpler search
            if "Query exceeds maximum length" in str(e):
                try:
                    simple_query = f"{track.title[:50]}"
                    results = self.sp.search(q=simple_query, type='track', limit=5)
                    if results['tracks']['items']:
                        # Return first result with matching title
                        for item in results['tracks']['items']:
                            if track.title.lower() in item['name'].lower():
                                return item['id']
                except Exception as e2:
                    logger.debug(f"Simple search also failed for '{track.title}': {e2}")
            else:
                logger.debug(f"Error searching for track '{track.title}' by '{artist_clean}': {e}")

        return None

    def find_existing_playlist(self, name: str) -> Optional[str]:
        """Check if a playlist with the given name already exists"""
        try:
            # Get all user playlists
            offset = 0
            total_playlists = 0
            user_playlists = 0
            logger.info(f"Checking for existing playlist '{name}'...")

            while True:
                results = self.sp.current_user_playlists(limit=50, offset=offset)

                # Check if we have valid results
                if not results or 'items' not in results:
                    logger.error(f"  Invalid response from Spotify API")
                    break

                batch_count = len(results['items'])
                total_playlists += batch_count

                for playlist in results['items']:
                    playlist_name = playlist['name']
                    owner_id = playlist['owner']['id']

                    # Check if user owns this playlist
                    if owner_id == self.user_id:
                        user_playlists += 1

                        if playlist_name.lower() == name.lower():
                            logger.info(f"  ✓ Found existing playlist: '{playlist_name}' (ID: {playlist['id']})")
                            return playlist['id']

                if results['next'] is None:
                    logger.debug(f"  Playlist '{name}' not found ({total_playlists} total, {user_playlists} owned by user)")
                    break
                offset += 50

        except Exception as e:
            logger.error(f"Error checking for existing playlist '{name}': {e}")

        return None

    def create_playlist(self, name: str, description: str = "") -> str:
        """Create a new playlist on Spotify"""
        playlist = self.sp.user_playlist_create(
            user=self.user_id,
            name=name,
            public=False,  # Note: Due to Spotify API bug, may still create as public
            collaborative=False,
            description=description
        )
        playlist_id = playlist['id']
        logger.info(f"Created playlist: {name} (ID: {playlist_id})")
        return playlist_id

    def add_tracks_to_playlist(self, playlist_id: str, track_ids: List[str]) -> int:
        """Add tracks to a Spotify playlist in batches"""
        # Spotify allows max 100 tracks per request
        batch_size = 100
        added_count = 0

        for i in range(0, len(track_ids), batch_size):
            batch = track_ids[i:i + batch_size]
            track_uris = [f"spotify:track:{tid}" for tid in batch]

            try:
                self.sp.playlist_add_items(playlist_id, track_uris)
                added_count += len(batch)
            except Exception as e:
                logger.error(f"Error adding tracks to playlist: {e}")
                self.stats['errors'] += 1

        return added_count

    def import_playlist(self, csv_path: str, playlist_name: str = None, skip_existing: bool = False, merge_existing: bool = False, force_new: bool = False) -> bool:
        """Import a single playlist from CSV to Spotify"""
        # Read tracks from CSV
        tracks = self.read_tracks_from_csv(csv_path)

        if not tracks:
            logger.warning(f"No tracks found in {csv_path}")
            return False

        # Use filename as playlist name if not provided
        if not playlist_name:
            playlist_name = os.path.splitext(os.path.basename(csv_path))[0]

        final_playlist_name = f"{playlist_name} (Qobuz Import)"

        # Check if playlist already exists BEFORE analyzing tracks
        existing_playlist_id = self.find_existing_playlist(final_playlist_name)

        if existing_playlist_id:
            logger.info(f"  ⚠️  Playlist '{final_playlist_name}' already exists (ID: {existing_playlist_id})")

            # Handle based on command line options
            if skip_existing:
                logger.info(f"  ⏭️  Skipping playlist '{final_playlist_name}' (--skip-existing)")
                return False
            elif merge_existing:
                logger.info(f"  ➕ Will add tracks to existing playlist (--merge-existing)")
                # Continue to track search, merge_existing flag is already True
            elif force_new:
                logger.info(f"  ✨ Will create new playlist with timestamp (--force-new)")
                # Continue to track search, force_new flag is already True
            else:
                # Interactive mode - ask user what to do
                print(f"\nPlaylist '{final_playlist_name}' already exists.")
                print("Options:")
                print("1. Skip this playlist")
                print("2. Add tracks to existing playlist")
                print("3. Create with different name")

                choice = input("Choose option (1-3) [default: 1]: ").strip()

                if choice == "1" or choice == "":
                    logger.info(f"  ⏭️  Skipping playlist '{final_playlist_name}'")
                    return False
                elif choice == "2":
                    merge_existing = True
                    logger.info(f"  ➕ User chose to merge with existing playlist")
                elif choice == "3":
                    force_new = True
                    logger.info(f"  ✨ User chose to create new playlist with timestamp")
                else:
                    logger.info(f"  ⏭️  Invalid choice, skipping playlist '{final_playlist_name}'")
                    return False

        logger.info(f"Importing playlist '{playlist_name}' with {len(tracks)} tracks...")

        # Search for tracks on Spotify
        found_track_ids = []
        not_found = []

        for i, track in enumerate(tracks, 1):
            if i % 20 == 0:
                logger.info(f"  Searching... {i}/{len(tracks)} tracks")

            spotify_id = self.search_track(track)

            if spotify_id:
                found_track_ids.append(spotify_id)
                self.stats['tracks_found'] += 1
            else:
                not_found.append(f"{track.title} by {track.artist}")
                self.stats['tracks_not_found'] += 1

            # Rate limiting
            if i % 10 == 0:
                time.sleep(0.5)

        # Create or update playlist if we found any tracks
        if found_track_ids:
            if existing_playlist_id and merge_existing:
                spotify_playlist_id = existing_playlist_id
                logger.info(f"  ➕ Adding tracks to existing playlist (ID: {spotify_playlist_id})")
                added = self.add_tracks_to_playlist(spotify_playlist_id, found_track_ids)
                logger.info(f"  ✅ Added {added} tracks to existing playlist")
            elif force_new:
                # Create with timestamp suffix
                import datetime
                timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                final_playlist_name = f"{playlist_name} (Qobuz Import {timestamp})"
                description = f"Imported from Qobuz. {len(found_track_ids)}/{len(tracks)} tracks found."
                spotify_playlist_id = self.create_playlist(
                    name=final_playlist_name,
                    description=description
                )
                logger.info(f"  ✨ Created new playlist with timestamp: '{final_playlist_name}'")
                added = self.add_tracks_to_playlist(spotify_playlist_id, found_track_ids)
                self.stats['playlists_created'] += 1
                logger.info(f"  ✅ Created playlist with {added} tracks")
            elif not existing_playlist_id:
                # Create new playlist only if it doesn't exist
                description = f"Imported from Qobuz. {len(found_track_ids)}/{len(tracks)} tracks found."
                spotify_playlist_id = self.create_playlist(
                    name=final_playlist_name,
                    description=description
                )
                logger.info(f"  ✨ Created new playlist: '{final_playlist_name}'")
                added = self.add_tracks_to_playlist(spotify_playlist_id, found_track_ids)
                self.stats['playlists_created'] += 1
                logger.info(f"  ✅ Created playlist with {added} tracks")
            else:
                # This shouldn't happen - existing playlist found but no action chosen
                logger.error(f"  ❌ Unexpected state: existing playlist found but no action specified")
                return False

            # Log not found tracks
            if not_found:
                logger.info(f"  ⚠️  {len(not_found)} tracks not found")
                if len(not_found) <= 5:
                    for track in not_found:
                        logger.debug(f"    - {track}")

            return True
        else:
            logger.warning(f"  ❌ No tracks found for playlist '{playlist_name}'")
            return False

    def import_all_playlists(self, directory: str, skip_existing: bool = False, merge_existing: bool = False, force_new: bool = False):
        """Import all playlists from a directory"""
        csv_files = glob(os.path.join(directory, "*.csv"))

        # Exclude the index file
        csv_files = [f for f in csv_files if not os.path.basename(f).startswith("_")]

        if not csv_files:
            logger.warning(f"No CSV files found in {directory}")
            return

        logger.info(f"Found {len(csv_files)} playlist files to import")

        for i, csv_file in enumerate(csv_files, 1):
            logger.info(f"\n[{i}/{len(csv_files)}] Processing {os.path.basename(csv_file)}")
            self.import_playlist(csv_file, skip_existing=skip_existing, merge_existing=merge_existing, force_new=force_new)

            # Rate limiting between playlists
            time.sleep(2)

    def print_summary(self):
        """Print import summary"""
        print("\n" + "="*60)
        print("SPOTIFY PLAYLIST IMPORT SUMMARY")
        print("="*60)
        print(f"Playlists created: {self.stats['playlists_created']}")
        print(f"Tracks found: {self.stats['tracks_found']}")
        print(f"Tracks not found: {self.stats['tracks_not_found']}")

        if self.stats['errors'] > 0:
            print(f"Errors encountered: {self.stats['errors']}")

        total = self.stats['tracks_found'] + self.stats['tracks_not_found']
        if total > 0:
            success_rate = (self.stats['tracks_found'] / total) * 100
            print(f"\nTrack match rate: {success_rate:.1f}%")

        print("="*60)


def main():
    """Main function"""
    parser = argparse.ArgumentParser(description='Import playlists from CSV to Spotify')
    parser.add_argument('--csv', type=str, help='Path to single CSV file')
    parser.add_argument('--dir', type=str, default='qobuz_playlists',
                       help='Directory containing playlist CSV files (default: qobuz_playlists)')
    parser.add_argument('--name', type=str, help='Custom name for imported playlist (for single CSV)')
    parser.add_argument('--skip-existing', action='store_true',
                       help='Automatically skip playlists that already exist')
    parser.add_argument('--merge-existing', action='store_true',
                       help='Automatically add tracks to existing playlists')
    parser.add_argument('--force-new', action='store_true',
                       help='Always create new playlists with timestamp suffix')
    parser.add_argument('--debug', action='store_true',
                       help='Enable debug logging for troubleshooting')

    args = parser.parse_args()

    # Set logging level based on debug flag
    if args.debug:
        logger.setLevel(logging.DEBUG)
        logging.getLogger().setLevel(logging.DEBUG)

    # Load configuration from .env
    load_dotenv()
    client_id = os.getenv('SPOTIFY_CLIENT_ID')
    client_secret = os.getenv('SPOTIFY_CLIENT_SECRET')
    redirect_uri = os.getenv('SPOTIFY_REDIRECT_URI', 'http://localhost:8888/callback')

    if not client_id or not client_secret:
        logger.error("Spotify credentials not found in .env file")
        print("\nPlease ensure your .env file contains:")
        print("SPOTIFY_CLIENT_ID=your_spotify_client_id")
        print("SPOTIFY_CLIENT_SECRET=your_spotify_client_secret")
        return

    # Initialize importer
    try:
        importer = PlaylistImporter(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri
        )

        if args.csv:
            # Import single playlist
            if not os.path.exists(args.csv):
                logger.error(f"File not found: {args.csv}")
                return

            importer.import_playlist(
                args.csv,
                args.name,
                skip_existing=args.skip_existing,
                merge_existing=args.merge_existing,
                force_new=args.force_new
            )
        else:
            # Import all playlists from directory
            if not os.path.exists(args.dir):
                logger.error(f"Directory not found: {args.dir}")
                return

            importer.import_all_playlists(
                args.dir,
                skip_existing=args.skip_existing,
                merge_existing=args.merge_existing,
                force_new=args.force_new
            )

        # Print summary
        importer.print_summary()

    except Exception as e:
        logger.error(f"Error during import: {e}")
        raise


if __name__ == "__main__":
    main()