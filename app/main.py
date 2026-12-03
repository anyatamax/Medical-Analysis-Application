"""AMed Dash application. Run from Project with ``poetry run python -m app.main``."""

from __future__ import annotations

import os
import sqlite3

from dash import Dash, Input, Output, State, ctx, dash_table, dcc, html, no_update
import plotly.graph_objects as go

from app import database_ui, repository
from app.analysis import measurements as analysis
from app.db import DEFAULT_DB_PATH, PROJECT_ROOT, initialize
from app.upload import import_uploaded_csv


initialize(DEFAULT_DB_PATH)
app = Dash(__name__, title="AMed | Medical Data Analysis", suppress_callback_exceptions=True,
           assets_folder=str(PROJECT_ROOT / "assets"))
server = app.server

METRIC_OPTIONS = [
    {"label": f"{label} ({unit})" if unit != "source units" else label, "value": key}
    for key, (label, unit) in analysis.METRICS.items()
]
CORE_OPTIONS = [item for item in METRIC_OPTIONS if item["value"] in analysis.CORE_METRICS]


def metric_name(key: str) -> str:
    label, unit = analysis.METRICS[key]
    return f"{label} ({unit})" if unit != "source units" else label


def blank_figure(message: str = "Choose a patient and a time window") -> go.Figure:
    figure = go.Figure()
    figure.add_annotation(text=message, showarrow=False, font={"color": "#667789", "size": 15})
    figure.update_layout(template="plotly_white", margin={"l": 30, "r": 20, "t": 35, "b": 30},
                         xaxis={"visible": False}, yaxis={"visible": False})
    return figure


def format_value(value: float | int | None, unit: str = "") -> str:
    return "—" if value is None else f"{value:,.1f}{(' ' + unit) if unit and unit != 'source units' else ''}"


def stat_card(title: str, value: str, detail: str = "") -> html.Div:
    return html.Div([html.P(title, className="stat-label"), html.Strong(value),
                     html.Small(detail)], className="stat-card")


def input_field(label: str, field_id: str, value=None, step="any") -> html.Label:
    return html.Span([html.Span(label, className="field-label"),
                      dcc.Input(id=field_id, type="number", value=value, step=step,
                                className="field-input")], className="field")


def subject_options():
    subjects = repository.list_subjects(limit=500)
    return [{"label": f"{row['source_subject_id']} · {row['measurement_count']} hours · "
                       f"{'Your data' if row['source_name'] == repository.USER_SOURCE else 'Clinical_data'}",
             "value": row["subject_id"]} for row in subjects]


def control_panel():
    options = subject_options()
    return html.Div([
        html.Div([html.Div([html.H3("Explore one ICU stay"),
                            html.P("Choose an ICU stay, inspect the raw values, then compare analyses.")]),
                  html.Span("Clinical_data · source cohort", className="micro-pill")], className="section-heading"),
        html.Div([
            html.Label([html.Span("Patient / ICU stay", className="field-label"),
                        dcc.Dropdown(id="patient-select", options=options,
                                     value=options[0]["value"] if options else None, clearable=False)], className="field wide"),
            html.Label([html.Span("Metric", className="field-label"),
                        dcc.Dropdown(id="metric-select", options=METRIC_OPTIONS, value="hr_bpm", clearable=False)], className="field"),
            input_field("From ICU hour", "start-hour", 1, 1),
            input_field("To ICU hour", "end-hour", None, 1),
            html.Button("Reset filters", id="reset-filters", className="button ghost"),
        ], className="controls-grid"),
        html.Div([
            html.Label([html.Span("Display filter", className="field-label"),
                        dcc.Dropdown(id="filter-mode", clearable=False, value="moving_average",
                                     options=[{"label": "Moving average", "value": "moving_average"},
                                              {"label": "Threshold", "value": "threshold"},
                                              {"label": "Raw only", "value": "none"}])], className="field"),
            input_field("Window (hours)", "window-hours", 3, 1),
            input_field("Lower threshold", "lower-threshold"),
            input_field("Upper threshold", "upper-threshold"),
            html.Span("Filters create a display series; source values never change.", className="control-note"),
        ], className="controls-grid secondary"),
    ], className="panel controls-panel")


def measurements_page():
    edit_fields = [input_field(analysis.METRICS[key][0], f"edit-{key}") for key in repository.METRICS]
    return html.Div([
        html.Div([html.Div([html.Span("MEASUREMENTS / CLINICAL DATA", className="eyebrow"),
                            html.H2("Measurements"),
                            html.P("Explore hourly ICU measurements, data availability and correlations.")]),
                  html.Div([html.Span("100", className="hero-number"),
                            html.Small("source patients loaded")], className="hero-stat"),
                  html.Div(className="hero-orbit one"), html.Div(className="hero-orbit two")],
                 className="panel page-hero measurement-hero"),
        control_panel(),
        html.Div(id="measurement-stats", className="stats-grid"),
        html.Div([
            html.Div([html.Div([html.H3("Patient timeline"),
                                html.P("Raw and filtered values; gaps are retained.")], className="card-heading"),
                      dcc.Loading(dcc.Graph(id="timeline", config={"displaylogo": False}))], className="panel span-8"),
            html.Div([html.H3("Point details"), html.Div(id="point-details", className="point-details",
                                                     children="Click a measured point to see its record."),
                      html.Div(className="divider"), html.H3("Data availability"),
                      html.Label([html.Span("Scope", className="field-label"),
                                  dcc.RadioItems(id="coverage-scope", value="patient",
                                                 options=[{"label": "This patient", "value": "patient"},
                                                          {"label": "Source cohort", "value": "cohort"}],
                                                 className="radio-row")]),
                      dcc.Loading(dcc.Graph(id="coverage-chart", config={"displaylogo": False}))], className="panel span-4"),
        ], className="content-grid"),
        html.Div([
            html.Div([html.H3("Relationship between metrics"),
                      html.P("One mean point per patient by default; hourly points for one selected patient."),
                      html.Div([
                          html.Label([html.Span("X axis", className="field-label"),
                                      dcc.Dropdown(id="corr-x", options=METRIC_OPTIONS, value="hr_bpm", clearable=False)], className="field"),
                          html.Label([html.Span("Y axis", className="field-label"),
                                      dcc.Dropdown(id="corr-y", options=METRIC_OPTIONS, value="sbp_mmhg", clearable=False)], className="field"),
                          html.Label([html.Span("Method", className="field-label"),
                                      dcc.Dropdown(id="corr-method", value="pearson", clearable=False,
                                                   options=[{"label": "Pearson", "value": "pearson"},
                                                            {"label": "Spearman", "value": "spearman"}])], className="field"),
                          html.Label([html.Span("Observation unit", className="field-label"),
                                      dcc.Dropdown(id="corr-level", value="patient_means", clearable=False,
                                                   options=[{"label": "Patient means", "value": "patient_means"},
                                                            {"label": "Hours of this patient", "value": "patient_hours"}])], className="field"),
                      ], className="controls-grid compact"),
                      html.Div([html.Div(id="correlation-summary"),
                                html.Button("Save correlation", id="save-correlation", className="button secondary-button")],
                               className="correlation-actions"),
                      dcc.Loading(dcc.Graph(id="scatter-chart", config={"displaylogo": False}))], className="panel span-7"),
            html.Div([html.H3("Correlation matrix"),
                      html.P("Hover for the coefficient and number of complete pairs. Click a cell to choose X and Y."),
                      dcc.Loading(dcc.Graph(id="heatmap-chart", config={"displaylogo": False}))], className="panel span-5"),
        ], className="content-grid"),
        html.Div([html.H3("Saved correlations"),
                  html.P("Results remain in SQLite after the application closes. Each entry includes its source, method, observation unit and number of pairs."),
                  html.Div(id="saved-correlations")], className="panel"),
        html.Div([
            html.H3("Measurement records"),
            html.P("Select a row to inspect or edit it. Source rows are read only; your CSV and manual rows can be changed."),
            dash_table.DataTable(id="records-table", page_size=12, row_selectable="single", selected_rows=[],
                                 sort_action="native", filter_action="native", export_format="csv",
                                 style_table={"overflowX": "auto"},
                                 style_cell={"fontFamily": "inherit", "padding": "10px 12px", "textAlign": "left",
                                             "border": "none", "minWidth": "90px"},
                                 style_header={"backgroundColor": "#f1f5f8", "fontWeight": "700"},
                                 style_data_conditional=[{"if": {"filter_query": '{Origin} = "source"'},
                                                          "color": "#667789"}]),
        ], className="panel"),
        html.Div([
            html.Div([html.H3("Manage your data"),
                      html.P("Import a CSV or add a patient and hourly measurement. Source PSV rows stay unchanged."),
                      dcc.Upload(id="csv-upload", children=html.Div(["Drop a CSV here or ", html.A("browse files")]),
                                 className="upload-zone", multiple=False),
                      html.Small("CSV up to 10 MB · patient_id, ICULOS and at least one vital sign required"),
                      html.Div([dcc.Input(id="new-patient-id", placeholder="New patient ID", className="field-input"),
                                dcc.Input(id="new-patient-age", placeholder="Age (optional)", type="number", className="field-input"),
                                dcc.Dropdown(id="new-patient-gender", placeholder="Gender code (optional)",
                                             options=[{"label": "0", "value": "0"}, {"label": "1", "value": "1"}]),
                                html.Button("Add patient", id="add-patient", className="button secondary-button")],
                               className="inline-form")], className="panel span-5"),
            html.Div([html.Div([html.H3("Hourly record"),
                                html.Button("Clear form", id="clear-record", className="button ghost")], className="card-heading"),
                      html.Small("Select a row above to edit. For a new row, enter an ICU hour and values."),
                      dcc.Store(id="edit-record-id"),
                      html.Div([input_field("ICU hour", "edit-hour", step=1), *edit_fields,
                                html.Label([html.Span("SepsisLabel (optional)", className="field-label"),
                                            dcc.Dropdown(id="edit-label", clearable=True,
                                                         options=[{"label": "0", "value": 0},
                                                                  {"label": "1", "value": 1}])], className="field")],
                               className="record-form"),
                      html.Div([html.Button("Add as new", id="add-record", className="button primary-button"),
                                html.Button("Save selected", id="update-record", className="button secondary-button"),
                                dcc.ConfirmDialogProvider(id="confirm-delete", message="Delete this local measurement?",
                                                          children=html.Button("Delete selected", className="button danger-button"))],
                               className="button-row")], className="panel span-7"),
        ], className="content-grid"),
        html.Div(id="action-status", role="status", className="action-status"),
    ], className="page-stack")


PAGES = [("/", "Overview", "◫"), ("/measurements", "Measurements", "◉"),
         ("/signals", "Signals", "⌁"), ("/images", "Images", "▧"),
         ("/visualizations", "Visualizations", "◈"),
         ("/database", "Database", "▤"), ("/help", "Help", "?")]


def overview_page():
    connection = repository.connect(DEFAULT_DB_PATH)
    try:
        patients = connection.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        rows = connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
    finally:
        connection.close()
    return html.Div([
        html.Div([html.Div([html.Span("AMED / YOUR DATA STUDIO", className="eyebrow"),
                            html.H2("Overview"),
                            html.P("Explore ICU measurements and compare health metrics."),
                            dcc.Link("Explore measurements →", href="/measurements", className="button primary-button hero-link")]),
                  html.Div([html.Span([html.Span("AM"), html.Span("ed", className="overview-monogram-suffix")],
                                      className="overview-monogram"),
                            html.Small("Medical Data Analysis by Any Max")], className="overview-art"),
                  html.Div(className="hero-orbit one"), html.Div(className="hero-orbit two")],
                 className="panel page-hero overview-hero"),
        html.Div([stat_card("Patients", f"{patients:,}"), stat_card("Hourly measurements", f"{rows:,}"),
                  stat_card("Active dataset", "Clinical_data")], className="stats-grid overview-stats"),
        html.Div([html.H3("Coming next"),
                  html.P("ECG spectrum analysis and medical image processing will use the same navigation and database infrastructure."),
                  html.Div([dcc.Link("Signals", href="/signals", className="button secondary-button hero-link"),
                            dcc.Link("Images", href="/images", className="button secondary-button hero-link")],
                           className="button-row")], className="panel"),
    ], className="page-stack")


def placeholder_page(title: str, description: str):
    return html.Div([html.Div([html.Span("COMING NEXT", className="eyebrow"), html.H2(title),
                               html.P(description)], className="panel hero-panel"),
                     html.Div([html.H3("Planned workspace"),
                               html.P("This page has its final place in the navigation. Its data actions will be enabled in the next project stage."),
                               html.Button("Available soon", disabled=True, className="button secondary-button")], className="panel")],
                    className="page-stack")


app.layout = html.Div([
    dcc.Location(id="url"), dcc.Store(id="data-revision", data=0),
    html.Aside([html.Div([html.Span("AMed", className="brand-mark", **{"aria-label": "AMed logo"}),
                         html.Div([html.Strong("AMed"), html.Small("Medical Data Analysis by Any Max")])], className="brand"),
                html.Div("WORKSPACE", className="sidebar-label"),
                html.Nav([dcc.Link([html.Span(icon, className="nav-icon"), name], href=path,
                                   id=f"nav-{name.lower()}", className="nav-link")
                          for path, name, icon in PAGES]),
                html.Div([html.Span("●", className="status-dot"), " Local SQLite database",
                          html.Small("Clinical_data is ready")], className="sidebar-footer")], className="sidebar"),
    html.Main([html.Div(id="page-content", children=measurements_page())], className="main-area")
], className="app-shell")


@app.callback(Output("page-content", "children"), Input("url", "pathname"))
def show_page(pathname):
    if pathname in (None, "/"):
        return overview_page()
    if pathname == "/measurements":
        return measurements_page()
    if pathname == "/database":
        return database_ui.layout()
    descriptions = {
        "/signals": ("Biomedical signals", "ECG waveforms, annotations and interactive FFT spectrum analysis."),
        "/images": ("Medical images", "View X-rays alongside grayscale, blur, edge and threshold results."),
        "/visualizations": ("Saved visualizations", "Compare stored correlations, spectra and image processing results."),
        "/help": ("Help and methods", "Data formats, metric definitions and how each analysis handles missing values."),
    }
    title, description = descriptions.get(pathname, ("Page not found", "Choose a page from the navigation."))
    return placeholder_page(title, description)


@app.callback(*[Output(f"nav-{name.lower()}", "className") for _path, name, _icon in PAGES],
              Input("url", "pathname"))
def highlight_page(pathname):
    return tuple("nav-link active" if pathname == path or (pathname is None and path == "/") else "nav-link"
                 for path, _name, _icon in PAGES)


@app.callback(Output("saved-correlations", "children"), Input("data-revision", "data"))
def show_saved_correlations(_revision):
    rows = repository.list_correlations(limit=8)
    if not rows:
        return html.P("No saved correlations yet. Choose two metrics and click Save correlation.")
    return html.Div([
        html.Div([html.Strong(f"{row['x_metric']} × {row['y_metric']}"),
                  html.Span(f"{row['method'].title()} r = {row['coefficient']:.3f}"),
                  html.Small(f"{row['n_pairs']} pairs · {row['source_name']} · {row['filter_json']}")],
                 className="saved-row") for row in rows
    ])


@app.callback(Output("patient-select", "options"), Output("patient-select", "value"),
              Input("data-revision", "data"), State("patient-select", "value"))
def refresh_patients(_revision, current):
    options = subject_options()
    values = {item["value"] for item in options}
    return options, current if current in values else (options[0]["value"] if options else None)


@app.callback(Output("filter-mode", "value"), Output("window-hours", "value"),
              Output("lower-threshold", "value"), Output("upper-threshold", "value"),
              Output("start-hour", "value"), Output("end-hour", "value"),
              Input("reset-filters", "n_clicks"), prevent_initial_call=True)
def reset_filters(_clicks):
    return "moving_average", 3, None, None, 1, None


@app.callback(Output("metric-select", "value"), Input("coverage-chart", "clickData"), prevent_initial_call=True)
def choose_metric_from_coverage(click):
    if click and click.get("points"):
        key = click["points"][0].get("customdata")
        if key in analysis.METRICS:
            return key
    return no_update


@app.callback(Output("corr-x", "value"), Output("corr-y", "value"),
              Input("heatmap-chart", "clickData"), prevent_initial_call=True)
def choose_pair_from_heatmap(click):
    if click and click.get("points"):
        point = click["points"][0]
        x, y = point.get("x"), point.get("y")
        if x in analysis.METRICS and y in analysis.METRICS and x != y:
            return x, y
    return no_update, no_update


@app.callback(Output("measurement-stats", "children"), Output("timeline", "figure"),
              Output("coverage-chart", "figure"), Output("records-table", "data"),
              Output("records-table", "columns"), Output("records-table", "selected_rows"),
              Input("patient-select", "value"), Input("metric-select", "value"),
              Input("start-hour", "value"), Input("end-hour", "value"),
              Input("filter-mode", "value"), Input("window-hours", "value"),
              Input("lower-threshold", "value"), Input("upper-threshold", "value"),
              Input("coverage-scope", "value"), Input("data-revision", "data"))
def update_patient_view(subject_id, metric, start, end, filter_mode, window, lower, upper, scope, _revision):
    columns = [{"name": label, "id": key} for label, key in
               (("ID", "measurement_id"), ("ICU hour", "icu_hour"),
                ("HR", "hr_bpm"), ("O2Sat", "spo2_pct"), ("Temp", "temp_c"),
                ("SBP", "sbp_mmhg"), ("MAP", "map_mmhg"), ("DBP", "dbp_mmhg"),
                ("Resp", "resp_per_min"), ("Label", "sepsis_label"), ("Origin", "Origin"))]
    if not subject_id:
        return [], blank_figure(), blank_figure(), [], columns, []
    try:
        frame = analysis.patient_rows(subject_id, start, end)
        source = analysis.source_for_subject(subject_id)
        availability = analysis.coverage(subject_id, source, scope, start, end)
        if frame.empty:
            return [stat_card("Observations", "0", "Try a wider ICU-hour range")], blank_figure("No records in this range"), blank_figure(), [], columns, []
        stats = analysis.descriptive_stats(frame, metric)
        filtered = analysis.filtered_series(frame, metric, filter_mode, window or 3, lower, upper)
        unit = analysis.METRICS[metric][1]
        cards = [stat_card("Observed", f"{stats['observed']} / {stats['total']}",
                           f"{stats['missing']} missing · {100 * stats['observed'] / stats['total']:.0f}% coverage"),
                 stat_card("Mean", format_value(stats["mean"], unit)),
                 stat_card("Median", format_value(stats["median"], unit)),
                 stat_card("Range", f"{format_value(stats['min'])}–{format_value(stats['max'])}", unit),
                 stat_card("Std. deviation", format_value(stats["std"], unit))]
        timeline = go.Figure()
        timeline.add_trace(go.Scatter(x=frame.icu_hour, y=frame[metric], mode="lines+markers",
                                      name="Raw", connectgaps=False, marker={"size": 7, "color": "#177d9b"},
                                      line={"color": "#177d9b", "width": 2},
                                      customdata=frame.measurement_id,
                                      hovertemplate="ICU hour %{x}<br>Raw: %{y}<br>Record #%{customdata}<extra></extra>"))
        if filter_mode != "none":
            timeline.add_trace(go.Scatter(x=frame.icu_hour, y=filtered, mode="lines+markers",
                                          name="Moving mean" if filter_mode == "moving_average" else "Inside thresholds",
                                          connectgaps=False, line={"color": "#e68c5c", "width": 3},
                                          marker={"size": 5}, customdata=frame.measurement_id,
                                          hovertemplate="ICU hour %{x}<br>Filtered: %{y}<extra></extra>"))
        timeline.update_layout(template="plotly_white", height=390, margin={"l": 45, "r": 20, "t": 20, "b": 45},
                               xaxis_title="ICU hour", yaxis_title=metric_name(metric), hovermode="x unified",
                               legend={"orientation": "h", "y": 1.12}, uirevision=f"{subject_id}-{metric}")
        availability["color"] = ["#177d9b" if key in analysis.CORE_METRICS else "#abc3ce" for key in availability.metric]
        availability["detail"] = [f"{observed} observed · {missing} missing"
                                  for observed, missing in zip(availability.observed, availability.missing)]
        coverage_figure = go.Figure(go.Bar(x=availability.coverage_pct, y=availability.label,
                                           orientation="h", marker_color=availability.color,
                                           customdata=availability.metric,
                                           hovertext=availability.detail,
                                           text=availability.coverage_pct.round(0).astype(int).astype(str) + "%",
                                           hovertemplate="%{y}: %{x:.1f}% observed<br>%{hovertext}<extra></extra>"))
        coverage_figure.update_layout(template="plotly_white", height=430,
                                      margin={"l": 125, "r": 15, "t": 15, "b": 35},
                                      xaxis={"range": [0, 105], "title": "Available (%)"},
                                      yaxis={"autorange": "reversed"})
        records = frame[[key for key in frame.columns if key in {c["id"] for c in columns}]].copy()
        records["Origin"] = frame.is_local_edit.map({0: "source", 1: "your data"})
        records = records.astype(object).where(records.notna(), None)
        return cards, timeline, coverage_figure, records.to_dict("records"), columns, []
    except (ValueError, KeyError, sqlite3.Error) as exc:
        return [stat_card("Please adjust the selection", str(exc))], blank_figure(str(exc)), blank_figure(), [], columns, []


@app.callback(Output("point-details", "children"), Input("timeline", "clickData"), prevent_initial_call=True)
def show_point(click):
    if not click or not click.get("points"):
        return no_update
    point = click["points"][0]
    record = point.get("customdata")
    return f"Record #{record} · ICU hour {point.get('x')} · value {point.get('y')}"


def correlation_data(subject_id, level, start, end, metrics):
    source = analysis.source_for_subject(subject_id)
    if level == "patient_means":
        return analysis.cohort_frame(source, metrics, start, end), source
    if level == "patient_hours":
        return analysis.patient_rows(subject_id, start, end), source
    raise ValueError("Unknown observation unit")


@app.callback(Output("scatter-chart", "figure"), Output("heatmap-chart", "figure"),
              Output("correlation-summary", "children"),
              Input("patient-select", "value"), Input("corr-x", "value"), Input("corr-y", "value"),
              Input("corr-method", "value"), Input("corr-level", "value"),
              Input("start-hour", "value"), Input("end-hour", "value"), Input("data-revision", "data"))
def update_correlations(subject_id, x_metric, y_metric, method, level, start, end, _revision):
    if not subject_id:
        return blank_figure(), blank_figure(), "Choose a patient."
    try:
        metrics = list(dict.fromkeys([*analysis.CORE_METRICS, x_metric, y_metric]))
        frame, _source = correlation_data(subject_id, level, start, end, metrics)
        if x_metric == y_metric:
            return blank_figure("Choose two different metrics"), blank_figure(), "Choose two different metrics."
        paired, coefficient = analysis.pairwise(frame, x_metric, y_metric, method)
        scatter = go.Figure()
        if not paired.empty:
            labels = paired.source_subject_id if level == "patient_means" else paired.icu_hour.map(lambda value: f"ICU hour {value:g}")
            scatter.add_trace(go.Scatter(x=paired[x_metric], y=paired[y_metric], mode="markers",
                                         marker={"color": "#177d9b", "size": 9, "opacity": 0.65},
                                         text=labels,
                                         hovertemplate="%{text}<br>X: %{x:.2f}<br>Y: %{y:.2f}<extra></extra>"))
        scatter.update_layout(template="plotly_white", height=390,
                              margin={"l": 55, "r": 20, "t": 20, "b": 60},
                              xaxis_title=metric_name(x_metric), yaxis_title=metric_name(y_metric),
                              uirevision=f"{x_metric}-{y_metric}-{level}")
        coeffs, pair_counts = analysis.correlation_matrix(frame, metrics, method)
        heatmap = go.Figure(go.Heatmap(z=coeffs, x=metrics, y=metrics, customdata=pair_counts,
                                      zmin=-1, zmax=1, colorscale="RdBu", reversescale=True,
                                      hoverongaps=False,
                                      hovertemplate="%{y} × %{x}<br>r = %{z:.2f}<br>pairs = %{customdata}<extra></extra>"))
        heatmap.update_layout(template="plotly_white", height=420,
                              margin={"l": 90, "r": 20, "t": 20, "b": 85},
                              xaxis={"tickangle": -40})
        unit = "patient means" if level == "patient_means" else "hours of this patient"
        result = (f"{method.title()} r = {coefficient:.3f} · {len(paired)} complete {unit}"
                  if coefficient is not None else f"Correlation undefined · {len(paired)} complete {unit}")
        return scatter, heatmap, result
    except (ValueError, KeyError, sqlite3.Error) as exc:
        return blank_figure(str(exc)), blank_figure(str(exc)), str(exc)


@app.callback(Output("edit-record-id", "data"), Output("edit-hour", "value"),
              *[Output(f"edit-{key}", "value") for key in repository.METRICS],
              Output("edit-label", "value"),
              Input("records-table", "selected_rows"), Input("clear-record", "n_clicks"),
              State("records-table", "data"), prevent_initial_call=True)
def fill_record_form(selected, _clear, records):
    if ctx.triggered_id == "clear-record" or not selected or not records:
        return (None, None, *([None] * len(repository.METRICS)), None)
    index = selected[0]
    if index >= len(records):
        return (None, None, *([None] * len(repository.METRICS)), None)
    row = records[index]
    return (row["measurement_id"], row["icu_hour"],
            *(row.get(key) for key in repository.METRICS), row.get("sepsis_label"))


@app.callback(Output("data-revision", "data"), Output("action-status", "children"),
              Input("csv-upload", "contents"), Input("add-patient", "n_clicks"),
              Input("add-record", "n_clicks"), Input("update-record", "n_clicks"),
              Input("confirm-delete", "submit_n_clicks"), Input("save-correlation", "n_clicks"),
              State("csv-upload", "filename"), State("new-patient-id", "value"),
              State("new-patient-age", "value"), State("new-patient-gender", "value"),
              State("patient-select", "value"), State("edit-record-id", "data"),
              State("edit-hour", "value"),
              *[State(f"edit-{key}", "value") for key in repository.METRICS],
              State("edit-label", "value"), State("corr-x", "value"), State("corr-y", "value"),
              State("corr-method", "value"), State("corr-level", "value"),
              State("start-hour", "value"), State("end-hour", "value"),
              State("data-revision", "data"), prevent_initial_call=True)
def mutate_data(contents, _add_patient, _add_record, _update_record, _delete_record, _save_corr,
                filename, new_id, age, gender, subject_id, record_id, hour,
                *remaining):
    metric_values = remaining[:len(repository.METRICS)]
    label, x_metric, y_metric, method, level, start, end, revision = remaining[len(repository.METRICS):]
    action = ctx.triggered_id
    try:
        if action == "csv-upload":
            result = import_uploaded_csv(contents, filename)
            message = f"Imported {result['new_subjects']} patients and {result['new_measurements']} hourly records."
        elif action == "add-patient":
            row = repository.create_subject(new_id, age, gender)
            message = f"Added patient {row['source_subject_id']} (ID {row['subject_id']}). Select this patient above to add measurements."
        elif action in {"add-record", "update-record"}:
            if subject_id is None or hour is None or float(hour) < 1:
                raise ValueError("Select a patient and enter an ICU hour of at least 1")
            metrics = dict(zip(repository.METRICS, metric_values))
            if action == "add-record":
                row = repository.add_measurement(subject_id, (float(hour) - 1) * 3600, metrics, label)
                message = f"Added measurement #{row['measurement_id']}."
            else:
                if record_id is None:
                    raise ValueError("Select a local row in the table first")
                changes = {**metrics, "time_offset_s": (float(hour) - 1) * 3600, "sepsis_label": label}
                row = repository.update_measurement(record_id, changes)
                message = f"Updated measurement #{row['measurement_id']}."
        elif action == "confirm-delete":
            if record_id is None:
                raise ValueError("Select a local row in the table first")
            repository.delete_measurement(record_id)
            message = f"Deleted measurement #{record_id}."
        elif action == "save-correlation":
            if subject_id is None:
                raise ValueError("Select a patient first")
            frame, source = correlation_data(subject_id, level, start, end, [x_metric, y_metric])
            paired, coefficient = analysis.pairwise(frame, x_metric, y_metric, method)
            if coefficient is None:
                raise ValueError("Correlation is undefined for the current selection")
            row = repository.save_correlation(x_metric, y_metric, method, coefficient, len(paired),
                                              {"level": level, "subject_id": subject_id if level == "patient_hours" else None,
                                               "start_hour": start, "end_hour": end}, source_name=source)
            message = f"Saved correlation #{row['correlation_id']} (r = {coefficient:.3f})."
        else:
                return no_update, no_update
        return (revision or 0) + 1, html.Div(message, className="success-message")
    except (ValueError, OSError, sqlite3.Error) as exc:
        return no_update, html.Div(str(exc), className="error-message")


database_ui.register_callbacks(app)


if __name__ == "__main__":
    app.run(host=os.environ.get("APP_HOST", "127.0.0.1"), port=int(os.environ.get("APP_PORT", "8050")), debug=False)
