"""Database workspace: bounded browsing and controlled local record changes."""

from __future__ import annotations

import math
import sqlite3
import uuid
from datetime import datetime, timezone

from dash import Input, Output, State, ctx, dash_table, dcc, html, no_update

from app import database_browser, repository
from app.analysis.measurements import METRICS
from app.db import DEFAULT_DB_PATH
from app.upload import import_uploaded_csv


def _field(label: str, element) -> html.Label:
    return html.Label([html.Span(label, className="field-label"), element], className="field")


def _number(label: str, field_id: str, step="any") -> html.Label:
    return _field(label, dcc.Input(id=field_id, type="number", step=step, className="field-input"))


def _card(title: str, value: str, detail: str = "") -> html.Div:
    return html.Div([html.P(title, className="stat-label"), html.Strong(value), html.Small(detail)], className="stat-card")


def _subject_options():
    rows = repository.list_subjects(limit=500)
    return [{"label": f"{row['source_subject_id']} · {row['source_name']}", "value": row["subject_id"]}
            for row in rows]


def layout():
    metric_fields = [_number(METRICS[key][0], f"db-{key}") for key in repository.METRICS]
    return html.Div([
        dcc.Store(id="db-revision", data=0), dcc.Store(id="db-edit-id"),
        html.Div([
            html.Div([html.Span("SQLITE WORKSPACE", className="eyebrow"),
                      html.H2("Database"),
                      html.P("Explore the schema, find historical records and manage the data you add.")]),
            html.Div([html.Span("●  LOCAL DATABASE", className="db-health"),
                      html.Small(DEFAULT_DB_PATH.name)], className="db-hero-meta"),
            html.Div(className="hero-orbit one"), html.Div(className="hero-orbit two"),
        ], className="panel page-hero database-hero"),
        html.Div(id="db-summary", className="stats-grid db-stats"),
        html.Div([
            html.Div([html.Div([html.Div([html.Span("01 / EXPLORE", className="eyebrow"),
                                          html.H3("Browse records")]),
                                html.Span("9 related tables", className="micro-pill")], className="card-heading"),
                      html.P("Search and filter on the server. Only the current page is sent to the browser."),
                      html.Div([
                          _field("Table", dcc.Dropdown(id="db-table-name", clearable=False, value="subjects",
                                                       options=[{"label": name.replace("_", " ").title(), "value": name}
                                                                for name in database_browser.TABLE_COLUMNS])),
                          _field("Source", dcc.Dropdown(id="db-source", placeholder="All sources", clearable=True,
                                                        options=[{"label": name, "value": name}
                                                                 for name in database_browser.sources()])),
                          _field("Patient", dcc.Dropdown(id="db-subject", placeholder="All patients", clearable=True,
                                                         options=_subject_options())),
                          _field("Search table", dcc.Input(id="db-search", placeholder="ID, name or value…",
                                                            debounce=True, className="field-input")),
                      ], className="db-filter-grid"),
                      html.Div(id="db-table-description", className="db-table-note"),
                      html.Div(id="db-result-count", className="db-result-count"),
                      dash_table.DataTable(id="db-records", data=[], columns=[],
                                           page_action="custom", page_current=0, page_size=15,
                                           page_count=0, row_selectable="single", selected_rows=[],
                                           export_format="csv", export_headers="display", fill_width=False,
                                           style_table={"overflowX": "auto", "minHeight": "360px"},
                                           style_cell={"fontFamily": "inherit", "padding": "11px 12px",
                                                       "textAlign": "left", "minWidth": "95px", "maxWidth": "260px",
                                                       "overflow": "hidden", "textOverflow": "ellipsis",
                                                       "border": "none"},
                                           style_header={"backgroundColor": "#f1f5f8", "fontWeight": "700"}),
                      html.Small("CSV export includes the current page. Select a row to inspect every stored field.")],
                     className="panel span-8"),
            html.Div([html.Span("02 / INSPECT", className="eyebrow"),
                      html.H3("Record details"),
                      html.Div(id="db-detail", children=html.P("Select a row in the table to inspect its fields."),
                               className="db-detail")], className="panel span-4"),
        ], className="content-grid"),
        html.Div([
            html.Div([html.Span("03 / IMPORT", className="eyebrow"), html.H3("Add data"),
                      html.P("A CSV is validated before its rows are saved. Reimporting the same file skips duplicates."),
                      dcc.Upload(id="db-upload", multiple=False, className="upload-zone",
                                 children=html.Div(["Drop a CSV here or ", html.A("choose a file")])),
                      html.Small("Maximum 10 MB · patient_id, ICULOS and at least one vital sign"),
                      html.Div(className="divider"),
                      html.H3("Create patient"),
                      html.Div([_field("Patient ID", dcc.Input(id="db-new-id", placeholder="e.g. patient-101",
                                                                className="field-input")),
                                _number("Age", "db-new-age"),
                                _field("Gender code", dcc.Dropdown(id="db-new-gender", clearable=True,
                                                                    options=[{"label": "0", "value": "0"},
                                                                             {"label": "1", "value": "1"}]))],
                               className="db-new-subject-grid"),
                      html.Button("Create patient", id="db-create-subject", className="button primary-button")],
                     className="panel span-5"),
            html.Div([html.Span("04 / EDIT", className="eyebrow"), html.H3("Hourly measurement"),
                      html.P("Select a local measurement in the table to edit it. Source rows are read only."),
                      html.Div([_field("Patient", dcc.Dropdown(id="db-editor-subject", options=_subject_options(),
                                                               placeholder="Select patient", clearable=False)),
                                _number("ICU hour", "db-hour", step=1),
                                *metric_fields,
                                _field("SepsisLabel", dcc.Dropdown(id="db-label", clearable=True,
                                                                    options=[{"label": "0", "value": 0},
                                                                             {"label": "1", "value": 1}]))],
                               className="record-form"),
                      html.Small("Patient selection applies to new rows. An existing row stays with its original patient."),
                      html.Div([html.Button("Add new hour", id="db-add-measurement", className="button primary-button"),
                                html.Button("Save selected", id="db-update-measurement", className="button secondary-button",
                                            disabled=True),
                                dcc.ConfirmDialogProvider(id="db-delete-measurement",
                                                          message="Delete this local measurement? This cannot be undone.",
                                                          children=html.Button("Delete selected", id="db-delete-button",
                                                                               className="button danger-button", disabled=True))],
                               className="button-row")], className="panel span-7"),
        ], className="content-grid"),
        html.Div([html.Div([html.Span("05 / MAINTAIN", className="eyebrow"),
                            html.H3("Database health and backup"),
                            html.P("Run SQLite integrity and foreign-key checks, or create a separate backup file.")]),
                  html.Div([html.Button("Check database", id="db-verify", className="button secondary-button"),
                            html.Button("Create backup", id="db-backup", className="button secondary-button")],
                           className="button-row")], className="panel db-maintenance"),
        html.Div(id="db-message", role="status", className="action-status"),
    ], className="page-stack")


def register_callbacks(app):
    @app.callback(Output("db-summary", "children"), Input("db-revision", "data"))
    def summary(_revision):
        values = database_browser.counts()
        return [_card("Patients", f"{values['subjects']:,}", "Across separate source cohorts"),
                _card("Measurements", f"{values['measurements']:,}", "Hourly ICU records"),
                _card("Signal records", f"{values['signal_records']:,}", "Metadata only"),
                _card("Medical images", f"{values['image_assets']:,}", "Metadata only"),
                _card("Saved analyses", f"{values['correlation_results'] + values['spectrum_results'] + values['image_processing_results']:,}",
                      "Correlations · spectra · images")]

    @app.callback(Output("db-source", "options"), Output("db-editor-subject", "options"),
                  Input("db-revision", "data"))
    def refresh_options(_revision):
        return ([{"label": name, "value": name} for name in database_browser.sources()],
                _subject_options())

    @app.callback(Output("db-subject", "disabled"), Input("db-table-name", "value"))
    def subject_filter_available(table):
        return database_browser.OWNER.get(table or "subjects", (None, None, None))[2] is None

    @app.callback(Output("db-records", "page_current"),
                  Input("db-table-name", "value"), Input("db-source", "value"),
                  Input("db-subject", "value"), Input("db-search", "value"),
                  prevent_initial_call=True)
    def reset_page(_table, _source, _subject, _search):
        return 0

    @app.callback(Output("db-records", "data"), Output("db-records", "columns"),
                  Output("db-records", "page_count"), Output("db-records", "selected_rows"),
                  Output("db-result-count", "children"), Output("db-table-description", "children"),
                  Input("db-table-name", "value"), Input("db-source", "value"),
                  Input("db-subject", "value"), Input("db-search", "value"),
                  Input("db-records", "page_current"), Input("db-records", "page_size"),
                  Input("db-revision", "data"))
    def browse(table, source, subject_id, search, page, page_size, _revision):
        table = table or "subjects"
        rows, total = database_browser.browse(table, source=source, subject_id=subject_id,
                                              search=search or "", page=page or 0,
                                              page_size=page_size or 15)
        columns = [{"name": name.replace("_", " ").title(), "id": name}
                   for name in database_browser.TABLE_COLUMNS[table]]
        pages = max(1, math.ceil(total / (page_size or 15)))
        return (rows, columns, pages, [],
                f"{total:,} matching records · page {(page or 0) + 1} of {pages}",
                database_browser.TABLE_DESCRIPTIONS[table])

    @app.callback(Output("db-detail", "children"), Output("db-edit-id", "data"),
                  Output("db-editor-subject", "value"), Output("db-hour", "value"),
                  *[Output(f"db-{key}", "value") for key in repository.METRICS],
                  Output("db-label", "value"),
                  Input("db-records", "selected_rows"), State("db-records", "data"),
                  State("db-table-name", "value"), prevent_initial_call=True)
    def inspect(selected, rows, table):
        blank = (None, None, None, *([None] * len(repository.METRICS)), None)
        if not selected or not rows or selected[0] >= len(rows):
            return (html.P("Select a row in the table to inspect its fields."), *blank)
        row_id = rows[selected[0]][database_browser.TABLE_COLUMNS[table][0]]
        details = database_browser.detail(table, row_id)
        if details is None:
            return (html.P("Record was removed. Refresh the table."), *blank)
        detail_view = html.Div([
            html.Div([html.Span(key.replace("_", " ")), html.Strong(
                "NULL" if value is None else str(value)[:180] + ("…" if len(str(value)) > 180 else ""))],
                className="db-detail-row") for key, value in details.items()
        ])
        if table != "measurements":
            return (detail_view, *blank)
        return (detail_view, row_id, details["subject_id"], details["time_offset_s"] / 3600 + 1,
                *(details[key] for key in repository.METRICS), details["sepsis_label"])

    @app.callback(Output("db-update-measurement", "disabled"), Output("db-delete-button", "disabled"),
                  Input("db-records", "selected_rows"), State("db-records", "data"),
                  State("db-table-name", "value"))
    def edit_permissions(selected, rows, table):
        allowed = bool(table == "measurements" and selected and rows and
                       selected[0] < len(rows) and rows[selected[0]]["is_local_edit"] == 1)
        return not allowed, not allowed

    @app.callback(Output("db-revision", "data"), Output("db-message", "children"),
                  Input("db-upload", "contents"), Input("db-create-subject", "n_clicks"),
                  Input("db-add-measurement", "n_clicks"), Input("db-update-measurement", "n_clicks"),
                  Input("db-delete-measurement", "submit_n_clicks"),
                  Input("db-verify", "n_clicks"), Input("db-backup", "n_clicks"),
                  State("db-upload", "filename"), State("db-new-id", "value"),
                  State("db-new-age", "value"), State("db-new-gender", "value"),
                  State("db-editor-subject", "value"), State("db-edit-id", "data"),
                  State("db-hour", "value"),
                  *[State(f"db-{key}", "value") for key in repository.METRICS],
                  State("db-label", "value"), State("db-revision", "data"),
                  prevent_initial_call=True)
    def mutate(contents, _create, _add, _update, _delete, _verify, _backup,
               filename, new_id, age, gender, subject_id, record_id, hour, *tail):
        values = tail[:len(repository.METRICS)]
        label, revision = tail[len(repository.METRICS):]
        action = ctx.triggered_id
        changed = False
        try:
            if action == "db-upload":
                result = import_uploaded_csv(contents, filename)
                message = f"Imported {result['new_subjects']} patients and {result['new_measurements']} measurements."
                changed = True
            elif action == "db-create-subject":
                if not new_id or not new_id.strip():
                    raise ValueError("Enter a patient ID")
                row = repository.create_subject(new_id, age, gender)
                message = f"Created patient {row['source_subject_id']} (ID {row['subject_id']})."
                changed = True
            elif action in {"db-add-measurement", "db-update-measurement"}:
                if subject_id is None or hour is None or float(hour) < 1:
                    raise ValueError("Select a patient and enter an ICU hour of at least 1")
                metrics = dict(zip(repository.METRICS, values))
                if action == "db-add-measurement":
                    row = repository.add_measurement(subject_id, (float(hour) - 1) * 3600, metrics, label)
                    message = f"Added measurement #{row['measurement_id']}."
                else:
                    if record_id is None:
                        raise ValueError("Select a local measurement first")
                    existing = database_browser.detail("measurements", record_id)
                    if existing is None or existing["subject_id"] != subject_id:
                        raise ValueError("The selected measurement belongs to a different patient")
                    row = repository.update_measurement(record_id, {**metrics,
                        "time_offset_s": (float(hour) - 1) * 3600, "sepsis_label": label})
                    message = f"Updated measurement #{row['measurement_id']}."
                changed = True
            elif action == "db-delete-measurement":
                if record_id is None:
                    raise ValueError("Select a local measurement first")
                repository.delete_measurement(record_id)
                message = f"Deleted measurement #{record_id}."
                changed = True
            elif action == "db-verify":
                report = repository.verify()
                message = (f"Integrity: {report['integrity']}; foreign-key errors: "
                           f"{len(report['foreign_key_errors'])}; schema version: {report['schema_version']}.")
            elif action == "db-backup":
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                target = DEFAULT_DB_PATH.parent / "data" / "backups" / f"amed_{stamp}_{uuid.uuid4().hex[:6]}.db"
                message = f"Backup created: {repository.backup(target)}"
            else:
                return no_update, no_update
            return ((revision or 0) + 1 if changed else no_update,
                    html.Div(message, className="success-message"))
        except (ValueError, OSError, sqlite3.Error) as exc:
            return no_update, html.Div(str(exc), className="error-message")
