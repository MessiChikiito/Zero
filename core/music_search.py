"""Búsqueda de pistas independiente de las ventanas abiertas."""

import re
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from urllib.parse import urlsplit


VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")


@dataclass(frozen=True)
class Song:
    video_id: str
    title: str
    artist: str
    duration: str = ""
    cover_url: str = ""

    def __post_init__(self):
        if not VIDEO_ID.fullmatch(self.video_id):
            raise ValueError("YouTube Music devolvió un identificador de canción inválido.")

    @property
    def url(self):
        return f"https://music.youtube.com/watch?v={self.video_id}"


def find_songs(queries, limit=6):
    from requests import Session
    from ytmusicapi import YTMusic

    songs = {}
    with Session() as session:
        session.request = partial(session.request, timeout=8)
        catalog = YTMusic(requests_session=session)
        result_sets = [catalog.search(query, filter="songs", limit=limit) for query in dict.fromkeys(queries)]
        for index in range(max(map(len, result_sets), default=0)):
            for results in result_sets:
                if index >= len(results):
                    continue
                item = results[index]
                video_id, title = item.get("videoId"), item.get("title")
                if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id) or not title:
                    continue
                artists = ", ".join(artist["name"] for artist in item.get("artists") or () if artist.get("name"))
                thumbnails = item.get("thumbnails") or ()
                cover_url = thumbnails[-1].get("url", "") if thumbnails else ""
                songs.setdefault(video_id, Song(video_id, title, artists, item.get("duration") or "", cover_url))
                if len(songs) >= limit:
                    return tuple(songs.values())
    return tuple(songs.values())


def fetch_cover(url, size=(44, 44)):
    import requests
    from PIL import Image, ImageOps

    try:
        address = urlsplit(url)
        if address.scheme != "https" or address.netloc not in {"yt3.googleusercontent.com", "lh3.googleusercontent.com",
                                                              "i.ytimg.com", "yt3.ggpht.com"}:
            return None
        with requests.get(url, timeout=(3, 5), stream=True, allow_redirects=False) as response:
            if response.status_code != 200 or not response.headers.get("Content-Type", "").startswith("image/"):
                return None
            data = bytearray()
            for chunk in response.iter_content(8192):
                data.extend(chunk)
                if len(data) > 512_000:
                    return None
        with Image.open(BytesIO(data)) as image:
            if image.width > 1024 or image.height > 1024:
                return None
            return ImageOps.fit(image.convert("RGB"), size, Image.Resampling.LANCZOS)
    except (requests.RequestException, OSError, ValueError, Image.DecompressionBombError):
        return None
