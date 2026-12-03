# Measurements exploration

Open `01_measurements_exploration.ipynb` in JupyterLab. It contains completed tables and interactive Plotly charts from the first 100 sorted PSV patient files in `Clinical_data/challenge-2019/1.0.0/training/`.

From the `Project` directory, install the notebook dependencies defined in `pyproject.toml` and run JupyterLab:

```bash
poetry env use python3.12
poetry install -E notebooks
poetry run jupyter lab notebooks/01_measurements_exploration.ipynb
```

For all planned project features, use `poetry install --all-extras` instead.

Run the notebook with **Kernel → Restart Kernel and Run All Cells**. It reads PSV files but does not write to `project.db`. Edit `MAX_PATIENTS`, `PATIENT`, `METRIC`, `START_HOUR` and `END_HOUR` in the relevant cells to explore other examples. The last cell is a decision list for choosing which analyses to implement in Dash.

One PSV file represents one ICU stay with several hourly rows. The 100-file notebook sample matches the current limited database import: 100 subjects and 3,704 hourly measurements.
