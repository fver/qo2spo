#!/usr/bin/env python3
"""
Qobuz Playlist Exporter
Exports all Qobuz playlists to CSV files for Spotify import
"""

import argparse
import os
import sys
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import pandas as pd
import requests
from tenacity import retry, stop_after_attempt, wait_exponential_jitter
from dotenv import load_dotenv

BASE = "https://www.qobuz.com/api.json/0.2"

# --------- Config ----------
DEFAULT_PAGE_SIZE = 200
PLAYLISTS_DIR = "qobuz_playlists"  # Directory to store playlist CSVs
os.makedirs(PLAYLISTS_DIR, exist_ok=True)

# --------- Data models ----------
@dataclass
class TrackOut:
    title: str
    artist: str
    album: str
    isrc: Optional[str]
    duration_ms: Optional[int]

@dataclass
class PlaylistInfo:
    id: str
    name: str
    description: str
    track_count: int

# --------- Helpers ----------
def ms(x: Optional[int]) -> Optional[int]:
    try:
        return int(x) * 1000  # qobuz durations are seconds
    except Exception:
        return None

def join_names(arr: List[Dict], key="name") -> str:
    return ", ".join([a.get(key, "") for a in (arr or []) if a.get(key)])

def normalize_artist_from_track(t: Dict) -> str:
    # Prefer credited artists, fallback to performer string, then album artist
    performers = t.get("performers", "")
    credited = join_names(t.get("performers_list", [])) or ""
    primary = join_names(t.get("artists", [])) or ""
    album_artist = join_names(t.get("album", {}).get("artists", [])) or ""
    return credited or primary or performers or album_artist or ""

def track_to_out(t: Dict) -> TrackOut:
    # Handle case where t might not be a dict
    if not isinstance(t, dict):
        print(f"Warning: Expected dict for track, got {type(t)}")
        return TrackOut(title="", artist="", album="", isrc=None, duration_ms=None)

    title = t.get("title", "") or ""
    album_name = (t.get("album", {}) or {}).get("title", "") or ""
    isrc = t.get("isrc") or None
    artist = normalize_artist_from_track(t)
    duration = t.get("duration")  # seconds

    return TrackOut(
        title=title.strip(),
        artist=artist.strip(),
        album=album_name.strip(),
        isrc=isrc.strip() if isinstance(isrc, str) and isrc else None,
        duration_ms=ms(duration),
    )

def sanitize_filename(name: str) -> str:
    """Remove invalid characters from filename"""
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        name = name.replace(char, '_')
    return name.strip()

def write_playlist_csv(playlist_info: PlaylistInfo, tracks: List[TrackOut]) -> str:
    """Write playlist tracks to CSV file"""
    filename = sanitize_filename(playlist_info.name) + ".csv"
    filepath = os.path.join(PLAYLISTS_DIR, filename)

    rows = []
    for t in tracks:
        rows.append({
            "type": "track",
            "title": t.title,
            "artist": t.artist,
            "album": t.album,
            "isrc": t.isrc or "",
            "duration_ms": t.duration_ms if t.duration_ms is not None else ""
        })

    df = pd.DataFrame(rows, columns=["type", "title", "artist", "album", "isrc", "duration_ms"])
    df.to_csv(filepath, index=False, encoding="utf-8")

    print(f"  ✅ Exported {len(tracks)} tracks to {filename}")
    return filepath

def write_master_list(playlists: List[Dict[str, any]]) -> None:
    """Write a master list of all playlists"""
    filepath = os.path.join(PLAYLISTS_DIR, "_playlists_index.csv")

    rows = []
    for p in playlists:
        rows.append({
            "playlist_name": p['name'],
            "track_count": p['track_count'],
            "filename": p['filename'],
            "description": p.get('description', '')
        })

    df = pd.DataFrame(rows)
    df.to_csv(filepath, index=False, encoding="utf-8")
    print(f"\n✅ Master playlist index saved to {filepath}")

# --------- API client ----------
class QobuzClient:
    def __init__(self, app_id: str, email: Optional[str]=None,
                 password: Optional[str]=None, user_auth_token: Optional[str]=None):
        self.session = requests.Session()
        self.app_id = app_id
        self.email = email
        self.password = password
        self.user_auth_token = user_auth_token
        self.user_id: Optional[int] = None

    @retry(wait=wait_exponential_jitter(1, 5), stop=stop_after_attempt(5))
    def _get(self, path: str, params: Dict) -> Dict:
        url = f"{BASE}/{path}"
        p = {"app_id": self.app_id, **(params or {})}
        if self.user_auth_token:
            p["user_auth_token"] = self.user_auth_token
        r = self.session.get(url, params=p, timeout=30)
        if r.status_code == 429:
            time.sleep(2)
            raise requests.HTTPError("429 Too Many Requests")
        r.raise_for_status()
        return r.json()

    def login(self):
        if self.user_auth_token:
            try:
                me = self._get("user/get", {"user_id": "me"})
                self.user_id = me.get("id")
                return
            except Exception:
                pass

        if not (self.email and self.password):
            raise RuntimeError("Missing Qobuz email/password or user_auth_token.")

        # Use MD5 hash for password
        import hashlib
        password_hash = hashlib.md5(self.password.encode()).hexdigest()

        data = self._get(
            "user/login",
            {"email": self.email, "password": password_hash}
        )

        self.user_auth_token = data.get("user_auth_token")
        user = data.get("user") or {}
        self.user_id = user.get("id")

        if not self.user_auth_token or not self.user_id:
            raise RuntimeError("Login failed. Check credentials.")

    def get_playlists(self, page_size=DEFAULT_PAGE_SIZE) -> List[PlaylistInfo]:
        """Get all user playlists"""
        playlists = []
        offset = 0

        while True:
            res = self._get("playlist/getUserPlaylists", {
                "user_id": self.user_id,
                "limit": page_size,
                "offset": offset
            })

            # Handle nested structure
            if "playlists" in res and isinstance(res["playlists"], dict):
                items = res["playlists"].get("items", [])
            else:
                items = res.get("items", []) or res.get("playlists", [])

            if not items:
                break

            for p in items:
                playlists.append(PlaylistInfo(
                    id=str(p.get("id")),
                    name=p.get("name", "Untitled"),
                    description=p.get("description", ""),
                    track_count=p.get("tracks_count", 0)
                ))

            offset += len(items)
            if len(items) < page_size:
                break

        return playlists

    def get_playlist_tracks(self, playlist_id: str, page_size=DEFAULT_PAGE_SIZE) -> List[TrackOut]:
        """Get all tracks from a playlist"""
        tracks = []
        offset = 0

        while True:
            res = self._get("playlist/get", {
                "playlist_id": playlist_id,
                "limit": page_size,
                "offset": offset,
                "extra": "tracks"
            })

            # Handle nested structure
            if "tracks" in res and isinstance(res["tracks"], dict):
                items = res["tracks"].get("items", [])
            else:
                items = []

            if not items:
                break

            for item in items:
                # Handle case where track might be nested
                if "track" in item and isinstance(item["track"], dict):
                    t = item["track"]
                else:
                    t = item

                track_out = track_to_out(t)
                if track_out.title:  # Only add valid tracks
                    tracks.append(track_out)

            offset += len(items)
            if len(items) < page_size:
                break

        return tracks

# --------- Export orchestration ----------
def export_all_playlists(qb: QobuzClient) -> int:
    """Export all user playlists to CSV files"""
    print("Fetching your playlists...")
    playlists = qb.get_playlists()

    if not playlists:
        print("No playlists found.")
        return 0

    print(f"Found {len(playlists)} playlists\n")

    playlist_data = []
    total_tracks = 0

    for i, playlist in enumerate(playlists, 1):
        print(f"[{i}/{len(playlists)}] Exporting '{playlist.name}' ({playlist.track_count} tracks)...")

        try:
            tracks = qb.get_playlist_tracks(playlist.id)

            if tracks:
                filename = write_playlist_csv(playlist, tracks)
                playlist_data.append({
                    'name': playlist.name,
                    'track_count': len(tracks),
                    'filename': os.path.basename(filename),
                    'description': playlist.description
                })
                total_tracks += len(tracks)
            else:
                print(f"  ⚠️  No tracks found in playlist")

        except Exception as e:
            print(f"  ❌ Error exporting playlist: {e}")

        # Rate limiting
        time.sleep(0.5)

    # Write master index
    if playlist_data:
        write_master_list(playlist_data)

    return total_tracks

# --------- CLI ----------
def load_env() -> tuple:
    load_dotenv()
    app_id = os.getenv("QOBUZ_APP_ID")
    email = os.getenv("QOBUZ_EMAIL")
    password = os.getenv("QOBUZ_PASSWORD")
    token = os.getenv("QOBUZ_USER_AUTH_TOKEN")

    if not app_id:
        print("Missing QOBUZ_APP_ID in .env", file=sys.stderr)
        sys.exit(1)

    return app_id, email, password, token

def main():
    global PLAYLISTS_DIR

    ap = argparse.ArgumentParser(description="Export Qobuz playlists to CSV files")
    ap.add_argument("--playlist", type=str, help="Export specific playlist by ID (optional)")
    ap.add_argument("--output-dir", type=str, default=PLAYLISTS_DIR,
                   help=f"Output directory (default: {PLAYLISTS_DIR})")
    args = ap.parse_args()

    PLAYLISTS_DIR = args.output_dir
    os.makedirs(PLAYLISTS_DIR, exist_ok=True)

    app_id, email, password, token = load_env()
    qb = QobuzClient(app_id=app_id, email=email, password=password, user_auth_token=token)

    print("Logging in to Qobuz...")
    qb.login()
    print(f"Logged in as user ID: {qb.user_id}\n")

    if args.playlist:
        # Export single playlist
        print(f"Exporting playlist {args.playlist}...")
        tracks = qb.get_playlist_tracks(args.playlist)
        playlist_info = PlaylistInfo(
            id=args.playlist,
            name=f"Playlist_{args.playlist}",
            description="",
            track_count=len(tracks)
        )
        if tracks:
            write_playlist_csv(playlist_info, tracks)
            print(f"Exported {len(tracks)} tracks")
        else:
            print("No tracks found in playlist")
    else:
        # Export all playlists
        total = export_all_playlists(qb)
        print(f"\n{'='*50}")
        print(f"EXPORT COMPLETE")
        print(f"{'='*50}")
        print(f"Total tracks exported: {total}")
        print(f"Playlists saved to: {os.path.abspath(PLAYLISTS_DIR)}/")
        print(f"{'='*50}")

if __name__ == "__main__":
    main()