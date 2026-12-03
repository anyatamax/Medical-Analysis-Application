-- Simplified SQLite schema for the medical project.
-- The three datasets remain separate cohorts. A subject_id is an internal key,
-- never evidence that records from different sources are the same person.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS subjects (
    subject_id INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL CHECK (length(trim(source_name)) > 0),
    source_subject_id TEXT NOT NULL,
    age_years REAL,
    gender_code TEXT,
    UNIQUE (source_name, source_subject_id)
);

CREATE TABLE IF NOT EXISTS measurements (
    measurement_id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(subject_id) ON DELETE CASCADE,
    source_row_id TEXT NOT NULL,
    time_offset_s REAL NOT NULL CHECK (time_offset_s >= 0),
    time_basis TEXT NOT NULL CHECK (time_basis IN ('icu_admission', 'recording_start')),
    hr_bpm REAL,
    spo2_pct REAL,
    temp_c REAL,
    sbp_mmhg REAL,
    map_mmhg REAL,
    dbp_mmhg REAL,
    resp_per_min REAL,
    etco2 REAL,
    base_excess REAL,
    hco3 REAL,
    fio2 REAL,
    ph REAL,
    paco2 REAL,
    sao2 REAL,
    ast REAL,
    bun REAL,
    alkalinephos REAL,
    calcium REAL,
    chloride REAL,
    creatinine REAL,
    bilirubin_direct REAL,
    glucose REAL,
    lactate REAL,
    magnesium REAL,
    phosphate REAL,
    potassium REAL,
    bilirubin_total REAL,
    troponin_i REAL,
    hct REAL,
    hgb REAL,
    ptt REAL,
    wbc REAL,
    fibrinogen REAL,
    platelets REAL,
    unit1 REAL,
    unit2 REAL,
    hosp_adm_time REAL,
    sepsis_label INTEGER CHECK (sepsis_label IN (0, 1)),
    is_local_edit INTEGER NOT NULL DEFAULT 0 CHECK (is_local_edit IN (0, 1)),
    source_fields_loaded INTEGER NOT NULL DEFAULT 0 CHECK (source_fields_loaded IN (0, 1)),
    UNIQUE (subject_id, source_row_id)
);
CREATE INDEX IF NOT EXISTS idx_measurements_subject_time
    ON measurements(subject_id, time_offset_s);

CREATE TABLE IF NOT EXISTS signal_records (
    signal_id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(subject_id) ON DELETE CASCADE,
    source_record_id TEXT NOT NULL,
    signal_type TEXT NOT NULL CHECK (signal_type IN ('ECG', 'EEG', 'PPG', 'RESP')),
    sample_rate_hz REAL NOT NULL CHECK (sample_rate_hz > 0),
    duration_s REAL CHECK (duration_s > 0),
    lead_name TEXT NOT NULL DEFAULT 'unspecified',
    file_path TEXT NOT NULL,
    header_path TEXT,
    annotation_path TEXT,
    sha256 TEXT,
    UNIQUE (subject_id, source_record_id, signal_type, lead_name)
);

CREATE TABLE IF NOT EXISTS beat_annotations (
    annotation_id INTEGER PRIMARY KEY,
    signal_id INTEGER NOT NULL REFERENCES signal_records(signal_id) ON DELETE CASCADE,
    sample_index INTEGER NOT NULL CHECK (sample_index >= 0),
    symbol TEXT NOT NULL,
    aami_group TEXT CHECK (aami_group IN ('N', 'S', 'V', 'F', 'Q')),
    UNIQUE (signal_id, sample_index, symbol)
);
CREATE INDEX IF NOT EXISTS idx_beats_signal_sample
    ON beat_annotations(signal_id, sample_index);

CREATE TABLE IF NOT EXISTS image_assets (
    image_id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(subject_id) ON DELETE CASCADE,
    source_image_id TEXT NOT NULL,
    modality TEXT NOT NULL CHECK (modality IN ('XRAY', 'MRI', 'CT')),
    file_path TEXT NOT NULL,
    width_px INTEGER CHECK (width_px > 0),
    height_px INTEGER CHECK (height_px > 0),
    file_size_bytes INTEGER CHECK (file_size_bytes >= 0),
    finding_labels_raw TEXT,
    view_position TEXT CHECK (view_position IN ('PA', 'AP')),
    split_name TEXT CHECK (split_name IN ('train_val', 'test')),
    sha256 TEXT,
    UNIQUE (subject_id, source_image_id)
);

CREATE TABLE IF NOT EXISTS image_labels (
    image_label_id INTEGER PRIMARY KEY,
    image_id INTEGER NOT NULL REFERENCES image_assets(image_id) ON DELETE CASCADE,
    label_code TEXT NOT NULL,
    label_status TEXT NOT NULL
        CHECK (label_status IN ('positive', 'negative', 'uncertain')),
    label_source TEXT NOT NULL,
    source_file TEXT,
    UNIQUE (image_id, label_code, label_source)
);
CREATE INDEX IF NOT EXISTS idx_image_labels_code_status
    ON image_labels(label_code, label_status);

-- Correlation is calculated over observations from one source (cohort).
-- A source name is used because the design has no datasets table.
CREATE TABLE IF NOT EXISTS correlation_results (
    correlation_id INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL,
    x_metric TEXT NOT NULL,
    y_metric TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('pearson', 'spearman')),
    coefficient REAL NOT NULL CHECK (coefficient BETWEEN -1 AND 1),
    n_pairs INTEGER NOT NULL CHECK (n_pairs >= 3),
    filter_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(filter_json)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_correlations_source
    ON correlation_results(source_name, x_metric, y_metric);

-- One row represents one FFT/periodogram calculation on a signal window.
-- The two JSON arrays have corresponding frequency and power values.
CREATE TABLE IF NOT EXISTS spectrum_results (
    spectrum_id INTEGER PRIMARY KEY,
    signal_id INTEGER NOT NULL REFERENCES signal_records(signal_id) ON DELETE CASCADE,
    method TEXT NOT NULL CHECK (method IN ('FFT', 'periodogram')),
    start_s REAL NOT NULL CHECK (start_s >= 0),
    end_s REAL NOT NULL CHECK (end_s > start_s),
    sample_rate_hz REAL NOT NULL CHECK (sample_rate_hz > 0),
    window_name TEXT,
    frequency_hz_json TEXT NOT NULL CHECK (json_valid(frequency_hz_json) AND json_type(frequency_hz_json) = 'array'),
    power_json TEXT NOT NULL CHECK (json_valid(power_json) AND json_type(power_json) = 'array'),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (json_array_length(frequency_hz_json) = json_array_length(power_json))
);
CREATE INDEX IF NOT EXISTS idx_spectra_signal
    ON spectrum_results(signal_id, created_at);

-- Original images stay unchanged; each processing run points to its output.
CREATE TABLE IF NOT EXISTS image_processing_results (
    processing_id INTEGER PRIMARY KEY,
    image_id INTEGER NOT NULL REFERENCES image_assets(image_id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    parameters_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(parameters_json)),
    output_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_image_processing_image
    ON image_processing_results(image_id, created_at);
