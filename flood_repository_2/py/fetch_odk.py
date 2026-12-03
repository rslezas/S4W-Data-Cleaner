"""
from pyodk.client import Client
import pandas as pd

form_id = 'insert_form_id_here'

with Client() as client:
    data = client.submissions.get_table(form_id=form_id)
    responses = pd.json_normalize(data["value"], sep="/")
"""

import os
import requests
import json
import pandas as pd
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

KOBO_URL = "https://kf.kobotoolbox.org"
TOKEN = os.environ["KOBO_TOKEN"]
ASSET_UID = "aT26khDKpxRHvRcqzgEo5x"

headers = {"Authorization": f"Token {TOKEN}"}

site_root = Path(__file__).resolve().parents[1]
data_folder = site_root / "data"

out_path = data_folder / "observations.csv"
downloads_folder = site_root / "media" / "downloads"

output_columns = [
    "observation_id",
    "event_id",
    "observation_title",
    "event_name",
    "datetime",
    "river",
    "watershed",
    "location",
    "latitude",
    "longitude",
    "description",
    "source_url",
    "author",
    "evidence_type",
    "qc_flag",
    "media"
]

def has_value(v):
    return pd.notna(v) and str(v).strip() != ""

def get_text(observation, field):
    # Kobo leaves out unanswered questions, so a column can be missing entirely
    value = observation.get(field)
    return str(value).strip() if has_value(value) else ""

def get_source_url(observation):
    local = observation.get("local_filename")
    if has_value(local):
        return f"media/downloads/{local}"
    for field in ("Link_to_Social_Media_Post", "Link_to_News_Report"):
        value = observation.get(field)
        if has_value(value):
            return str(value).strip()
    return ""

def safe_download(row):
    try:
        download_attachment(row)
        return None
    except Exception as e:
        print(f"Download failed for {row['observation_id']}: {e}")
        return row["observation_id"]

def download_attachment(observation):
    save_path = downloads_folder / observation["local_filename"]
    if save_path.exists():
        return
    save_path.parent.mkdir(parents=True, exist_ok=True)

    with requests.get(observation["attachment_url"], headers=headers,
                      stream=True, timeout=120) as r:
        r.raise_for_status()                      # currently an error page gets saved as the file
        tmp = save_path.with_name(save_path.name + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(64 * 1024):
                f.write(chunk)
        tmp.replace(save_path)


def clean_removed_attachments(observations):
    if not downloads_folder.exists():
        return 0

    # Get filenames of all attachments currently in KoboToolbox
    if "local_filename" in observations.columns:
        active_files = {
            str(filename).strip()
            for filename in observations["local_filename"].dropna()
            if str(filename).strip()
        }
    else:
        active_files = set()

    deleted_count = 0

    # Delete files that are no longer referenced by Kobo submissions
    for file_path in downloads_folder.iterdir():

        if not file_path.is_file():
            continue

        if file_path.name.endswith(".part"):
            continue

        if file_path.name not in active_files:
            file_path.unlink()
            deleted_count += 1
            print(f"Deleted orphaned attachment: {file_path.name}")

    return deleted_count

def submissions_to_attachment_rows(submissions):
    # Accept a JSON string, a full API response, or a single submission
    if isinstance(submissions, str):
        submissions = json.loads(submissions)
    if isinstance(submissions, dict):
        submissions = submissions.get("results", [submissions])

    records = []
    for sub in submissions:
        base = {k: v for k, v in sub.items() if k != "_attachments"}
        atts = [a for a in sub.get("_attachments", []) if not a.get("is_deleted")]

        if not atts:
            records.append({**base, "observation_id": f"{sub['_id']}-1"})
            continue

        for i, a in enumerate(atts, start=1):
            ext = os.path.splitext(a["filename"])[1].lower()
            records.append({
                **base,
                "observation_id": f"{sub['_id']}-{i}",
                "attachment_uid": a["uid"],
                "attachment_url": a["download_url"],
                "local_filename": f"{a['uid']}{ext}",
            })

    observations = pd.json_normalize(records, sep="/")

    # With no submissions, still return the ID column so the rest of the script works
    if observations.empty:
        observations = pd.DataFrame(columns=["observation_id"])

    return observations



def fetch_submissions():

    url = f"{KOBO_URL}/api/v2/assets/{ASSET_UID}/data/?format=json&limit=1000"

    rows = []
    while url:
        r = requests.get(url, headers=headers, timeout=60)

        # Explain the common failures instead of only showing a traceback
        if r.status_code in (401, 403):
            raise SystemExit(
                f"Kobo refused the request (HTTP {r.status_code}). The KOBO_TOKEN secret is "
                "probably out of date: copy the current token from Kobo (Account Settings > "
                "Security) into the repository's KOBO_TOKEN secret."
            )
        if r.status_code == 404:
            raise SystemExit(f"Kobo form {ASSET_UID} was not found (HTTP 404). Check ASSET_UID.")

        r.raise_for_status()
        page = r.json()
        rows.extend(page["results"])
        url = page["next"]

    # Load existing observations
    if out_path.exists() and out_path.stat().st_size > 0:
        existing_observations = pd.read_csv(out_path, low_memory=False)
    else:
        existing_observations = pd.DataFrame(columns=output_columns)

    # Convert current Kobo submissions into observation rows
    observations = submissions_to_attachment_rows(rows)

    deleted_files = clean_removed_attachments(observations)

    # Get IDs of all currently existing Kobo observations
    if "observation_id" in observations.columns:
        current_ids = set(observations["observation_id"].dropna())
    else:
        current_ids = set()

    # Remove observations that no longer exist in KoboToolbox
    existing_count = len(existing_observations)

    existing_observations = existing_observations[
        existing_observations["observation_id"].isin(current_ids)
    ]

    removed_count = existing_count - len(existing_observations)

    # Determine which observations are new
    existing_ids = set(existing_observations["observation_id"].dropna())

    if observations.empty:
        new_rows = observations
    else:
        new_rows = observations[
            ~observations["observation_id"].isin(existing_ids)
        ]

    # Identify new attachments that need downloading
    if "local_filename" in new_rows.columns:
        to_download = new_rows[
            new_rows["local_filename"].notna() &
            (new_rows["local_filename"].astype(str).str.strip() != "")
        ]
    else:
        to_download = new_rows.iloc[0:0]

    # Download attachments
    with ThreadPoolExecutor(max_workers=12) as pool:
        failed_ids = {
            i for i in pool.map(
                safe_download,
                (r for _, r in to_download.iterrows())
            ) if i
        }

    # Exclude observations whose attachments failed to download
    new_rows = new_rows[
        ~new_rows["observation_id"].isin(failed_ids)
    ]

    # Convert new observations into the output format
    entries = []

    for _, observation in new_rows.iterrows():

        source_url = get_source_url(observation)

        loc = observation.get("Evidence_Location")
        parts = str(loc).split() if has_value(loc) else []
        latitude, longitude = (parts[0], parts[1]) if len(parts) >= 2 else ("", "")

        evidence_type = get_text(observation, "Select_Evidence_Type").replace("_", " ")

        new_entry = {
            "observation_id": observation["observation_id"],
            "event_id": "",
            "observation_title": get_text(observation, "Name_of_Observation"),
            "event_name": "",
            "datetime": get_text(observation, "Date_and_Time_of_Observation"),
            "river": "",
            "watershed": "",
            "location": "",
            "latitude": latitude,
            "longitude": longitude,
            "description": get_text(observation, "textEvidence"),
            "source_url": source_url,
            "author": get_text(observation, "author"),
            "evidence_type": evidence_type,
            "qc_flag": "Unchecked",
            # Local attachment path, used by every page that shows observation media
            "media": source_url if source_url.startswith("media/") else ""
        }

        entries.append(new_entry)

    # Append new observations to the remaining existing observations
    new_observations = pd.DataFrame(entries, columns=output_columns)

    existing_observations = pd.concat(
        [existing_observations, new_observations],
        ignore_index=True
    )

    # Save synchronized observations
    out_path.parent.mkdir(parents=True, exist_ok=True)

    existing_observations.to_csv(out_path, index=False)

    print(f"Kobo submissions retrieved: {len(rows)}")
    print(f"New observations added: {len(new_observations)}")
    print(f"Observations removed: {removed_count}")
    print(f"Removed attachment files deleted: {deleted_files}")
    print(f"Total observations saved: {len(existing_observations)}")
    print(f"Saved to: {out_path}")


if __name__ == "__main__":
    fetch_submissions()