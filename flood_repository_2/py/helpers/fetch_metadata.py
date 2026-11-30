import json
import math
import os
import shutil
import subprocess
from pathlib import Path

# Seconds to wait for ExifTool to read one file
request_timeout = 30

# Largest allowed difference between the submitted location and the file's GPS, in degrees (~500 m)
margin = 0.005

project_root = Path(__file__).resolve().parent.parent

# Bundled Windows copy of ExifTool
bundled_exiftool = project_root / "tools" / "exiftool" / "exiftool.exe"

###### ExifTool ######

def find_exiftool():
    # The bundled copy is for Windows; elsewhere (Linux, GitHub Actions) use an installed ExifTool
    if os.name == "nt" and bundled_exiftool.is_file():
        return str(bundled_exiftool)

    return shutil.which("exiftool")

# Retrieves gps metadata from an image or video, or None if it has no readable GPS data
def get_gps(path):
    media_path = Path(path).resolve()

    if not media_path.is_file():
        return None

    exiftool = find_exiftool()

    # A missing ExifTool is a setup problem, so it raises instead of looking like "no GPS data"
    if exiftool is None:
        raise RuntimeError("ExifTool was not found. Install it, or place it in tools/exiftool.")

    try:
        result = subprocess.run(
            [
                exiftool,
                "-json",
                "-n",  # Return numeric coordinates in decimal degrees.
                "-GPSLatitude",
                "-GPSLongitude",
                str(media_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=request_timeout,
        )

        metadata = json.loads(result.stdout)[0]

        latitude = metadata.get("GPSLatitude")
        longitude = metadata.get("GPSLongitude")

        if latitude is None or longitude is None:
            return None

        latitude = float(latitude)
        longitude = float(longitude)

        # Some cameras write 0, 0 when they have no GPS fix, which is not a real location
        if latitude == 0 and longitude == 0:
            return None

        return {
            "Latitude": latitude,
            "Longitude": longitude,
        }

    except (
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        ValueError,
        IndexError,
    ):
        # Unreadable file, ExifTool error, or unexpected output
        return None

###### Location Verification ######

# Compares the submitted location with the GPS data stored in a photo or video
# True: the file's GPS is within the margin of the submitted location
# False: the submitted coordinates are unusable, or the file's GPS is too far away
# None: the file has no readable GPS data, so nothing could be compared
def verify_media_location(latitude, longitude, path):

    # Submitted coordinates must be valid numbers (CSV cells can be text, blank or NaN)
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return False

    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        return False

    data = get_gps(path)

    if not data:
        return None

    # Straight-line distance in degrees
    error = math.hypot(
        latitude - data["Latitude"],
        longitude - data["Longitude"],
    )

    return error < margin