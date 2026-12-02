"""Run from the app folder: python -m scripts.prepare_data.
Inputs: data/input/{precipitation,groundwater,surfacewater}.csv. Outputs: parquet + audit JSON.
The app also runs this automatically when an input file changes.
Input files are never overwritten. See docs/DATA_CONTRACT.md before adding sources.
"""
import json
import numpy as np
import pandas as pd
from portal.config import *
from portal.processing import aggregate, climatology_and_trends, tipping_products, rollup_tipping_daily


def load_inputs(folder):
    """Read the three independent CSVs; return observations, per-file row counts and notes.

    Each file stands alone: its name sets the dataset, and station details come from
    its own rows. Required columns: site_id, msmt_datetime, qc_flag and at least one
    measurement column. Station IDs remain strings.
    """
    frames, counts, ignored = [], {}, {}
    for filename, (dataset, variables) in INPUT_FILES.items():
        path = folder / filename
        if not path.exists():
            raise ValueError(f'Missing required input: {filename} (place it in data/input/).')
        frame = pd.read_csv(path, dtype={'site_id':'string', 'source':'string'}, encoding='utf-8-sig')
        frame.columns = frame.columns.str.strip()
        missing = {'site_id','msmt_datetime','qc_flag'} - set(frame)
        if missing:
            raise ValueError(f'{filename}: missing columns {sorted(missing)}')
        if not any(v in frame for v in variables):
            raise ValueError(f'{filename}: expected at least one measurement column from {variables}')
        frame['site_id'] = frame.site_id.str.strip()
        blank = frame.site_id.isna() | frame.site_id.eq('')
        if blank.any():
            rows = (frame.index[blank][:5] + 2).tolist()
            raise ValueError(f'{filename}: site_id is blank on line(s) {rows}.')
        frame['qc_flag'] = frame.qc_flag.astype('string').str.strip()
        # Measurement columns of other water types are not read from this file.
        known = {'site_id','msmt_datetime','qc_flag','source','latitude','longitude','elevation'}
        known |= set(METADATA_COLUMNS) | set(variables)
        extra = sorted(set(frame) - known)
        if extra:
            ignored[filename] = extra
            frame = frame.drop(columns=extra)
        frame['original_source'] = frame['source'] if 'source' in frame else pd.NA
        frame['source'] = dataset
        for c in ['latitude','longitude','elevation'] + METADATA_COLUMNS:
            if c not in frame: frame[c] = np.nan
        counts[filename] = len(frame)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True), counts, ignored


def parse_times(text):
    """Timestamps -> naive Nepal wall-clock times; also return how many had no offset.

    Offsets (e.g. +05:45 or Z) are respected. Times without an offset are taken as
    Nepal local time, which is how the sponsor spreadsheets record them.
    """
    text = text.astype('string').str.strip()
    aware = text.str.contains(r'(?:Z|[+-]\d{2}:?\d{2})$', regex=True, na=False)
    with_offset = pd.to_datetime(text.where(aware), utc=True, errors='coerce', format='mixed')
    local = pd.to_datetime(text.where(~aware), errors='coerce', format='mixed')
    local = local.dt.tz_localize(TZ).dt.tz_convert('UTC')
    parsed = with_offset.fillna(local)
    return parsed.dt.tz_convert(TZ).dt.tz_localize(None), int((~aware & local.notna()).sum())


def latest_text(values):
    """Most recent non-blank text value, or missing."""
    values = values.dropna().astype(str).str.strip()
    values = values[values.ne('') & values.str.lower().ne('nan')]
    return values.iloc[-1] if len(values) else pd.NA


def derive_stations(d):
    """One row per station, built from that station's own observation rows."""
    x = d.sort_values('time').copy()
    for c in ['latitude','longitude','elevation']:
        x[c] = pd.to_numeric(x[c], errors='coerce')
    g = x.groupby('station_key', sort=True)
    stations = g.agg(source=('source','first'), site_id=('site_id','first'),
                     latitude=('latitude','median'), longitude=('longitude','median'),
                     elevation=('elevation','median'), records=('site_id','size'),
                     start_date=('time','min'), end_date=('time','max')).reset_index()
    for c in METADATA_COLUMNS + ['original_source']:
        stations[c] = stations.station_key.map(g[c].agg(latest_text))
    return stations[['station_key','source','original_source','site_id'] + METADATA_COLUMNS +
                    ['latitude','longitude','elevation','records','start_date','end_date']]


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    # Validate each water type independently before combining in memory.
    # Inputs stay as three independent wide CSVs; downstream outputs are long-format.
    d, input_counts, ignored = load_inputs(INPUT)
    report = {'input_rows':len(d), 'accepted_qc':ACCEPTED_QC,
              'cs_daily_confirmed':CS_DAILY_CONFIRMED, 'input_counts': input_counts,
              'ignored_columns': ignored}
    d['time'], report['times_without_offset_read_as_nepal_time'] = parse_times(d.msmt_datetime)
    report['invalid_times'] = int(d.time.isna().sum())
    d['station_key'] = d.source + '::' + d.site_id
    # Station metadata comes from the same files, so it can never disagree with them.
    sites = derive_stations(d[d.time.notna()])
    report['input_sites'] = len(sites)
    report['excluded_qc_rows'] = int((~d.qc_flag.isin(ACCEPTED_QC)).sum())
    d = d[d.qc_flag.isin(ACCEPTED_QC) & d.time.notna()].copy()
    dup = d.duplicated(['station_key','time'], keep=False)
    # All ambiguous duplicates are quarantined rather than arbitrarily summed.
    d[dup].to_csv(DATA/'duplicate_rows.csv',index=False)
    report['quarantined_duplicate_rows'] = int(dup.sum())
    d = d[~dup].copy()
    report['numeric_coercions'] = {}
    for v in VARIABLES:
        if v not in d: d[v] = np.nan
        before = d[v].notna()
        d[v] = pd.to_numeric(d[v], errors='coerce')
        report['numeric_coercions'][v] = int((before & d[v].isna()).sum())
        # Conservative physical checks, not a substitute for sponsor QC.
        bad = ~np.isfinite(d[v]) & d[v].notna()
        if v in ['precip_mm','water_flow_cms','wq_ec_uscm','wq_tds_ppm']: bad |= d[v].lt(0)
        if v == 'wq_ph': bad |= ~d[v].between(0,14) & d[v].notna()
        report[f'invalid_{v}'] = int(bad.sum())
        d.loc[bad,v] = np.nan
        # Remove floating-point noise from spreadsheet exports (e.g. 0.04999999999999999).
        d[v] = d[v].round(6)
    long = d.melt(id_vars=['station_key','source','site_id','time','qc_flag'],
                   value_vars=list(VARIABLES),var_name='variable',value_name='value').dropna(subset=['value'])
    long = long.sort_values(['station_key','variable','time'])
    valid_coord = sites.latitude.between(-90,90)&sites.longitude.between(-180,180)
    sites.loc[~valid_coord,['latitude','longitude']] = np.nan
    counts = long.groupby('station_key').size()
    sites['valid_values'] = sites.station_key.map(counts).fillna(0).astype(int)
    report['stations_without_accepted_values'] = int(sites.valid_values.eq(0).sum())
    report['missing_coordinates'] = int(sites.latitude.isna().sum())
    report['valid_long_values'] = len(long)
    summary = aggregate(long)
    climate, anomalies, trends = climatology_and_trends(summary)
    # Diurnal water-temperature means are grouped by observation hour, not a
    # reconstructed continuous daily temperature cycle.
    temperature = long[long.variable.eq('wq_temp_c')].copy()
    temperature['hour'] = temperature.time.dt.hour
    diurnal = temperature.groupby(['station_key','hour']).value.agg(['mean','count']).reset_index()
    for name, frame in [('observations',long),('stations',sites),('summary',summary),
                        ('climatology',climate),('anomalies',anomalies),('trends',trends),('diurnal',diurnal)]:
        frame.to_parquet(DATA/f'{name}.parquet',index=False)
    # The future tipper contract is shipped as an empty template, never fake data.
    tip = pd.read_csv(TEMPLATES/'tipping_bucket_template.csv')
    if len(tip):
        if not tip.timestamp.astype(str).str.contains(r'(?:Z|[+-]\d{2}:?\d{2})$',regex=True).all():
            raise ValueError('Tipping-bucket timestamps must contain a timezone offset.')
        tip['time'] = pd.to_datetime(tip.timestamp,utc=True,format='mixed').dt.tz_convert(TZ).dt.tz_localize(None)
        tip['station_key'] = 'tipping_bucket::'+tip.site_id.astype(str)
        products = tipping_products(tip)
        rollup_tipping_daily(products[1]).to_parquet(DATA/'tipper_summary.parquet',index=False)
        for name, frame in zip(['tipper_hourly','tipper_daily','tipper_extremes','tipper_diurnal'], products):
            frame.to_parquet(DATA/f'{name}.parquet',index=False)
    else:
        for name in ['tipper_hourly','tipper_daily','tipper_extremes','tipper_diurnal','tipper_summary']:
            (DATA/f'{name}.parquet').unlink(missing_ok=True)
    report['input_sha256'] = input_hashes()
    report['built_utc'] = pd.Timestamp.now(tz='UTC').isoformat()
    (DATA/'audit.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__ == '__main__': main()
