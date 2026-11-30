import tempfile
import time
import requests
import mimetypes

from pathlib import Path
from PIL import Image
from urllib.parse import urlparse
from contextlib import contextmanager

from flood_repository_2.py.helpers.fetch_news_article import get_article_elements
from flood_repository_2.py.helpers.fetch_metadata import verify_media_location
from flood_repository_2.py.helpers.fetch_geodata import get_location_details

# Local media paths such as "media/downloads/abc.jpg" are relative to the website folder
site_root = Path(__file__).resolve().parents[1]

# Minimum size for an image to be displayed
min_width = 200
min_height = 150

# Limits for web requests and downloads
request_timeout = 15
download_timeout = 120
max_download_bytes = 100 * 1024 * 1024  # 100 MiB per file.

# Set to False to accept media with no readable GPS data (a location mismatch is still rejected)
require_location_match = True

# Video types that mimetypes may not know on every system
video_extensions = {".mp4", ".mov", ".m4v", ".webm", ".3gp", ".avi", ".mkv"}

###### Shared Helpers ######

def is_online_url(value):
    return urlparse(str(value or "").strip()).scheme in {"http", "https"}


def resolve_local_path(value):
    """Return the Path of an existing local file inside the site folder, else None."""
    text = str(value or "").strip().replace("\\", "/")

    if not text or is_online_url(text):
        return None

    try:
        path = (site_root / text).resolve()

        # Refuse paths that escape the site folder (e.g. "../../secrets.txt")
        path.relative_to(site_root)

    except (ValueError, OSError):
        return None

    return path if path.is_file() else None


def guess_content_type(suffix):
    # Guess a MIME type from a file extension, with a fallback for common video types
    suffix = suffix.lower()
    guessed = mimetypes.guess_type("file" + suffix)[0] or ""

    if not guessed and suffix in video_extensions:
        guessed = "video/" + suffix.lstrip(".")

    return guessed

@contextmanager
def open_media(source_url):
    """Yield (media_path, content_type) for a local file or a downloaded URL."""

    # Local file: use it in place and guess the type from the extension
    if not is_online_url(source_url):
        local_path = resolve_local_path(source_url)

        if local_path is None:
            raise FileNotFoundError(source_url)

        yield local_path, guess_content_type(local_path.suffix)
        return

    # Online file: download to a temp folder that is deleted afterwards
    with tempfile.TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "media"
        content_type = download_media(source_url, media_path)

        # Some servers send a generic type for video files, so fall back to the extension
        if content_type in {"", "application/octet-stream", "binary/octet-stream"}:
            suffix = Path(urlparse(source_url).path).suffix
            content_type = guess_content_type(suffix) or content_type

        yield media_path, content_type

def is_youtube_url(url):
    hostname = (urlparse(url).hostname or "").lower()

    return hostname in {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }

def download_media(url, destination):
    downloaded_bytes = 0
    started = time.monotonic()

    with requests.get(
        url,
        stream=True,
        timeout=request_timeout,
    ) as response:
        response.raise_for_status()

        # Reject oversized files early when a size is provided
        content_length = response.headers.get("Content-Length", "")

        if content_length.isdigit():
            if int(content_length) > max_download_bytes:
                raise ValueError("Media exceeds the download size limit.")

        # Keep only the type, without parameters such as charset
        content_type = (
            response.headers.get("Content-Type", "")
            .split(";")[0]
            .strip()
            .lower()
        )

        with destination.open("wb") as file:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if time.monotonic() - started > download_timeout:
                    raise TimeoutError("Media download exceeded the time limit.")

                if not chunk:
                    continue

                downloaded_bytes += len(chunk)

                # Enforce the limit even when Content-Length is absent
                if downloaded_bytes > max_download_bytes:
                    raise ValueError("Media exceeds the download size limit.")

                file.write(chunk)

    return content_type


###### Source URL Checks ######

def check_source_url(entry):
    url = str(entry.get("source_url") or "").strip()

    # A blank cell is read from the CSV as NaN, which str() turns into "nan"
    if not url or url.lower() == "nan":
        return "Missing or invalid source URL."

    # Local files only need to exist
    if not is_online_url(url):
        if resolve_local_path(url) is None:
            return "Local media file not found."
        return None

    # Online URLs must respond with a success status
    try:
        parsed = urlparse(url)

        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return "Missing or invalid source URL."

        # Accessing port checks for invalid port values
        parsed.port

        with requests.get(
            url,
            timeout=request_timeout,
            stream=True,
            allow_redirects=True,
        ) as response:
            if not 200 <= response.status_code < 300:

                # Many sites block automated requests with a 403
                if response.status_code == 403:
                    return "Manual entry required."

                return f"HTTP return: {response.status_code}."

    except Exception:
        return "Source URL could not be checked."

    return None


###### Media Location Checks ######

def check_media_location(entry, media_path):
    try:
        result = verify_media_location(
            entry.get("latitude"),
            entry.get("longitude"),
            media_path,
        )

        if result is True:
            return None

        if result is False:
            return "Media failed location verification."

        # No readable GPS data in the file
        if require_location_match:
            return "Media location could not be verified."

        return None

    except Exception:
        return "Media location check failed."


###### Image Processing ######

def check_image(entry, media_path, check_location=True):
    # The file must decode as an image and be large enough to display
    try:
        with Image.open(media_path) as image:
            image.load()
            width, height = image.size

        if width < min_width or height < min_height:
            return "Image is too small to display."

    except Exception:
        return "Image could not be decoded."

    if check_location:
        return check_media_location(entry, media_path)

    return None


def populate_image(entry):
    # Save with forward slashes so local paths work in a URL
    entry["image_url"] = str(entry["source_url"]).strip().replace("\\", "/")


def process_image(entry, check_location=True):
    source_url = str(entry["source_url"]).strip()

    try:
        # Local files are used in place, online files are downloaded to a temp folder
        with open_media(source_url) as (media_path, content_type):
            rejection_reason = check_image(
                entry,
                media_path,
                check_location=check_location,
            )

            if rejection_reason is not None:
                return rejection_reason

            populate_image(entry)

    except FileNotFoundError:
        return "Local media file not found."

    except ValueError:
        return "Image exceeds the download size limit."

    except TimeoutError:
        return "Image download exceeded the time limit."

    except Exception:
        return "Image processing failed."

    return None


###### Video Processing ######

def get_youtube_info(video_url):
    # YouTube's oEmbed endpoint returns the title and author without an API key
    response = requests.get(
        "https://www.youtube.com/oembed",
        params={
            "url": video_url,
            "format": "json",
        },
        timeout=request_timeout,
    )

    response.raise_for_status()
    data = response.json()

    return {
        "provider": "youtube",
        "type": data.get("type"),
        "title": data.get("title"),
        "author": data.get("author_name"),
    }


def check_video(entry, video_data, media_path=None):
    # YouTube videos only need valid metadata
    if video_data["provider"] == "youtube":
        if video_data.get("type") != "video":
            return "YouTube video metadata is unavailable."

        if not (video_data.get("title") or "").strip():
            return "YouTube video title is missing."

        # YouTube links do not provide original-file GPS metadata
        return None

    # This checks the declared or guessed type, not video decoding
    content_type = video_data.get("content_type", "")

    if not content_type.startswith("video/"):
        return "Video file type could not be confirmed."

    if media_path is None:
        return "Video file is unavailable for location verification."

    return check_media_location(entry, media_path)


def populate_video(entry, video_data):
    # Save with forward slashes so local paths work in a URL
    entry["video_url"] = str(entry["source_url"]).strip().replace("\\", "/")

    # YouTube's title and author replace the submitted ones
    if video_data["provider"] == "youtube":
        if video_data.get("title"):
            entry["observation_title"] = video_data["title"]

        if video_data.get("author"):
            entry["author"] = video_data["author"]


def process_video(entry):
    video_url = str(entry["source_url"]).strip()

    try:
        if is_youtube_url(video_url):
            video_data = get_youtube_info(video_url)

            rejection_reason = check_video(entry, video_data)

            if rejection_reason is not None:
                return rejection_reason

            populate_video(entry, video_data)

        else:
            # Direct video files (online or local) need a local path for GPS inspection
            with open_media(video_url) as (media_path, content_type):
                video_data = {
                    "provider": "direct",
                    "content_type": content_type,
                }

                rejection_reason = check_video(
                    entry,
                    video_data,
                    media_path=media_path,
                )

                if rejection_reason is not None:
                    return rejection_reason

                populate_video(entry, video_data)

    except FileNotFoundError:
        return "Local media file not found."

    except ValueError:
        return "Video size or metadata is invalid."

    except TimeoutError:
        return "Video download exceeded the time limit."

    except Exception:
        return "Video processing failed."

    return None


###### News Report Processing ######

def check_news_report(article_data):
    # The article needs a headline and a source name
    title, _, _, _, source = article_data

    if not (title or "").strip() or not (source or "").strip():
        return "Headline or source missing."

    return None


def populate_news_report(entry, article_data):
    title, date, thumbnail, description, source = article_data

    # The article's headline and source replace the submitted title and author
    entry["observation_title"] = title
    entry["author"] = source

    if date is not None:
        entry["publication_date"] = date

    if description:
        entry["description"] = description

    # Use the article's thumbnail as the image if it passes the image checks
    if thumbnail:
        thumbnail_entry = {"source_url": thumbnail}

        # A news thumbnail does not need to match submitted GPS
        thumbnail_reason = process_image(
            thumbnail_entry,
            check_location=False,
        )

        if thumbnail_reason is None:
            entry["image_url"] = thumbnail_entry["image_url"]


def process_news_report(entry):
    try:
        article_data = get_article_elements(
            str(entry["source_url"]).strip()
        )

        rejection_reason = check_news_report(article_data)

        if rejection_reason is not None:
            return rejection_reason

        populate_news_report(entry, article_data)

    except Exception:
        return "News report processing failed."

    return None


###### Populate Location Fields ######

def populate_location(entry):
    # Look up the watershed and nearest river within 1 km of the coordinates
    details = get_location_details(
        entry.get("latitude"),
        entry.get("longitude"),
        max_river_distance_m=1000,
    )

    entry["watershed"] = details["watershed"]
    entry["river"] = details["river"]

    #if not entry.get("location"):
    #    entry["location"] = details["location_name"]


###### Processing Passes ######

# Checks run on every observation, in order
common_passes = [
    check_source_url,
]

# Extra checks for each evidence type, run after the common ones
type_passes = {
    "image": [
        process_image,
    ],
    "video": [
        process_video,
    ],
    "news report": [
        process_news_report,
    ],
    "social media link": []
}