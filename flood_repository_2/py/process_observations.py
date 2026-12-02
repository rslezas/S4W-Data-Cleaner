from tqdm import tqdm
from pathlib import Path
import pandas as pd
import sys
from helpers.observation_checks import common_passes, type_passes, populate_location

# Paths to saved tables
site_root = Path(__file__).resolve().parents[1]
observations_path = site_root / "data" / "observations.csv"
manual_observations_path = site_root / "data" / "manual_observations.csv"
observations_output_path = site_root / "data" / "processed_observations.csv"

# Optional: observation_id,event_id pairs that link observations (e.g. Kobo submissions) to flood events
event_assignments_path = site_root / "data" / "event_assignments.csv"

# Other names that forms use for the supported evidence types
evidence_type_aliases = {
    "photo": "Image",
    "photograph": "Image",
    "picture": "Image",
}

# Read observations and manual observations.
# No Kobo submissions is valid: observations.csv then has only its header (or is
# missing/empty), and only the manual observations are processed. A failed fetch
# stops the workflow before this script runs, so an empty file here is not an error.
if observations_path.exists() and observations_path.stat().st_size > 0:
    observations = pd.read_csv(observations_path, low_memory=False)
else:
    observations = pd.DataFrame(columns=["observation_id"])

records = observations.to_dict("records")

manual_observations = pd.read_csv(manual_observations_path, low_memory=False)
manual_records = manual_observations.to_dict("records")

passed_entries = []
rejected_entries = []

# Check if processed observations exist and are not empty
if observations_output_path.exists() and observations_output_path.stat().st_size > 0:

    previous = pd.read_csv(observations_output_path, low_memory=False)

    if not previous.empty and {"qc_flag", "observation_id"}.issubset(previous.columns):

        # Keep previously auto-passed records (manual ones are regenerated below)
        kept = previous[previous["qc_flag"] == "AutoPassed"].to_dict("records")

        # Remove processed observations that aren't in observations.csv
        current_ids = {r["observation_id"] for r in records}
        kept = [r for r in kept if r["observation_id"] in current_ids]

        # Add previously passed records to the passed_entries array
        passed_entries.extend(kept)
        done_ids = {r["observation_id"] for r in kept}

        # Only process records that are not previously passed
        records = [r for r in records if r["observation_id"] not in done_ids]

def has_value(value):
    return pd.notna(value) and str(value).strip() != ""

def prepare_entry(entry, manual):
    # Use one name for each evidence type (e.g. Kobo's "photo" becomes "Image")
    evidence_type = str(entry.get("evidence_type") or "").strip()
    entry["evidence_type"] = evidence_type_aliases.get(evidence_type.lower(), evidence_type)

    source_url = str(entry.get("source_url") or "").strip() if has_value(entry.get("source_url")) else ""

    # media holds every local file of an observation as "|"-separated paths from the site folder
    if not has_value(entry.get("media")):
        entry["media"] = source_url if source_url.startswith("media/") else ""

    # Manual observations skip the checks, so copy online sources into the fields the website displays
    if manual and source_url.startswith(("http://", "https://")):
        evidence_type = entry["evidence_type"].lower()

        if evidence_type == "image" and not has_value(entry.get("image_url")):
            entry["image_url"] = source_url

        if evidence_type == "video" and not has_value(entry.get("video_url")):
            entry["video_url"] = source_url

def process_observation(entry):
    evidence_type = str(entry.get("evidence_type") or "").strip().lower()

    if evidence_type not in type_passes:
        return "Unsupported evidence type."

    passes = common_passes + type_passes[evidence_type]

    for processing_pass in passes:
        rejection_reason = processing_pass(entry)

        if rejection_reason is not None:
            return rejection_reason

    return None

def run_processing(records, manual=False):
    for observation in tqdm(records, desc="Processing observations", unit="entry"):
        entry = observation.copy()
        prepare_entry(entry, manual)
        rejection_reason = None if manual else process_observation(entry)

        # Look up river and watershed for every observation, including rejected ones
        try:
            populate_location(entry)
        except Exception as e:
            # One bad coordinate shouldn't stop the whole run
            tqdm.write(f"populate_location failed for {entry.get('observation_id')}: {e}")

        if rejection_reason is None:
            entry["qc_flag"] = "HumanPassed" if manual else "AutoPassed"
            passed_entries.append(entry)
        else:
            entry["qc_flag"] = "AutoRejected"
            entry["rejection_reason"] = rejection_reason
            rejected_entries.append(entry)

# Process submitted and manual (historical) records
run_processing(records)
run_processing(manual_records, manual=True)

# Abort if there is nothing to write, so an empty result never overwrites the file
if not (passed_entries or rejected_entries):
    sys.exit("No observations to write; leaving processed_observations.csv unchanged.")

# Combine and sort entries
processed = (
    pd.DataFrame(passed_entries + rejected_entries)
    .sort_values("observation_id", key=lambda s: s.astype(str), kind="stable")
    .reset_index(drop=True)
)

# Apply event links from event_assignments.csv (these override the event_id in the source files)
if event_assignments_path.exists():
    assignments = pd.read_csv(event_assignments_path, dtype=str, keep_default_na=False)
    assignments = assignments[assignments["event_id"].str.strip() != ""]
    assigned = dict(zip(assignments["observation_id"].str.strip(), assignments["event_id"].str.strip()))

    processed["event_id"] = [
        assigned.get(str(observation_id), event_id)
        for observation_id, event_id in zip(processed["observation_id"], processed["event_id"])
    ]

# Save to processed_observations.csv
processed.to_csv(observations_output_path, index=False, encoding="utf-8-sig")