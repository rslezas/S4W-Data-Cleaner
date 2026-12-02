"""Central contracts and scientific choices; edit these before rebuilding data."""
import hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data' / 'processed'
INPUT = ROOT / 'data' / 'input'
TEMPLATES = ROOT / 'data' / 'templates'
TZ = 'Asia/Kathmandu'
# One independent CSV per water type. The file name decides the dataset, so the
# sponsor's own "source" labels are kept for reference but never need mapping.
INPUT_FILES = {
    'precipitation.csv': ('cs_precip_sample', ['precip_mm']),
    'groundwater.csv': ('gw_database', ['gw_depth_m']),
    'surfacewater.csv': ('sw_database', ['water_flow_cms', 'water_level_m', 'wq_temp_c',
                                         'wq_ec_uscm', 'wq_tds_ppm', 'wq_ph']),
}
# Optional per-row station details; each station takes its latest non-blank value.
METADATA_COLUMNS = ['name', 'project', 'watershed']
LABELS = {'cs_precip_sample': 'Citizen-science rainfall', 'sw_database': 'Surface water',
          'gw_database': 'Groundwater', 'tipping_bucket': 'Tipping bucket (future)'}
VARIABLES = {
    'precip_mm': ('Rainfall', 'mm'), 'gw_depth_m': ('Groundwater depth', 'm'),
    'water_flow_cms': ('Streamflow', 'm³/s'), 'wq_temp_c': ('Water temperature', '°C'),
    'wq_ec_uscm': ('Electrical conductivity', 'µS/cm'), 'wq_tds_ppm': ('Total dissolved solids', 'ppm'),
    'wq_ph': ('pH', 'pH units'), 'water_level_m': ('Water level', 'm'),
}
ACCEPTED_QC = ['CheckedGood', 'CheckedCorrected']
RAIN_DAY_MM = 1.0
# Set True ONLY after the sponsor confirms each CS row is one local calendar-day
# total, dated to that day. Multiple same-day rows still remain ambiguous.
CS_DAILY_CONFIRMED = False
MIN_COVERAGE = 0.8
MIN_CLIM_YEARS = 5  # exploratory record climatology, not a 30-year climate normal
MIN_TREND_YEARS = 10
SEASONS = ['Winter', 'Pre-monsoon', 'Monsoon', 'Post-monsoon']


def input_hashes():
    """Fingerprints of every file that feeds the prepared data (used to detect changes)."""
    files = [INPUT / name for name in INPUT_FILES] + [TEMPLATES / 'tipping_bucket_template.csv']
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.exists()}
