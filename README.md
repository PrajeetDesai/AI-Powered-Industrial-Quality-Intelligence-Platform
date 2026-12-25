# Industrial AI

Industrial AI predicts the final quality of a production batch while the batch is still running: pH, specific gravity (SG), moisture and any other parameter you add. It learns from historical batch records and sensor readings, reports abnormal behaviour, and explains every prediction.

It is read-only towards the plant. Data comes in; no command ever goes out to a PLC, DCS or machine.

<img src="docs/screenshots/live-prediction.jpg" alt="Live Quality Prediction: a glass vessel filled to 83 percent, next to the expected final pH, specific gravity and moisture of the running batch with their likely ranges">

*Live prediction: the expected final quality of a running batch, with the likely range and the specification limits.*

> **Tested with synthetic data only.** The platform has not been connected to a real plant, and nothing here says how accurate it will be for your product. That can only be measured with your own batches, on the *Model Performance* page. All pictures in this file show demo data.

**Contents:** [Quick start](#quick-start) · [The pages](#the-pages) · [Features](#features) · [How it works](#how-it-works) · [Technology stack](#technology-stack) · [Project structure](#project-structure) · [Installation](#installation) · [Running](#running) · [Configuration](#configuration) · [Dataset formats](#dataset-formats) · [Uploading data](#uploading-data) · [Live sensor data](#live-sensor-data) · [Training models](#training-models) · [Predictions](#predictions) · [Anomaly detection](#anomaly-detection) · [Explanations](#explanations) · [Reports](#reports) · [Tests](#tests) · [Connecting a real plant](#connecting-a-real-plant) · [Credits](#credits)

## Quick start

On Windows:

1. Install 64-bit [Python 3.12](https://www.python.org/downloads/).
2. Download this repository (*Code*, *Download ZIP*) or clone it:

   ```
   git clone https://github.com/PrajeetDesai/AI-Powered-Industrial-Quality-Intelligence-Platform.git
   ```

3. Double-click `start.bat` in the project folder. The first start downloads the libraries, about 1 GB.
4. Open http://localhost:6173, then *Data upload* and *Load demo data*. Creating the batches and training the models takes some minutes.

[Installation](#installation) and [Running](#running) show the same steps as commands.

## The pages

<table>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/dashboard.jpg" alt="A refinery at dusk with four figures pinned to it: right first time, open anomalies, batches at risk and batches running"><br><b>Dashboard</b> (Executive Dashboard): Quality, risk and models at a glance</td>
    <td width="50%" valign="top"><img src="docs/screenshots/batch-monitoring.jpg" alt="Running batches as glass tanks in front of copper kettles, each filled to its progress"><br><b>Batch monitoring</b>: Every batch from its first reading to the lab result</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/batch-history.jpg" alt="Barrels in a warehouse, below them one stripe of heat colour for every batch"><br><b>Batch history</b> (Historical Batch Analysis): Sensor curves, phases and predictions of one batch</td>
    <td width="50%" valign="top"><img src="docs/screenshots/actual-vs-predicted.jpg" alt="Laboratory flasks above the average error, RMSE, R² and interval coverage of the pH predictions"><br><b>Actual vs predicted</b>: How close the predictions came to the lab results</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/anomalies.jpg" alt="A turbine blade in a flame next to the number of critical, high and warning anomalies"><br><b>Anomalies</b> (Anomaly Detection): Unusual readings, trends and process deviations</td>
    <td width="50%" valign="top"><img src="docs/screenshots/feature-importance.jpg" alt="Coloured streams run from the sensors to final pH, specific gravity and moisture; the wider, the more important"><br><b>Feature importance</b>: What drives the predictions</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/models.jpg" alt="The fan of a wind tunnel behind three figures, filled up to the R² of the model in use"><br><b>Models</b> (Model Performance): Training, comparing and choosing models</td>
    <td width="50%" valign="top"><img src="docs/screenshots/reports.jpg" alt="A printing press behind the choice of report and format"><br><b>Reports</b>: PDF, Excel, CSV and web page reports to download</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/data-upload.jpg" alt="The open door of a vacuum chamber with a round field for a CSV or Excel file"><br><b>Data upload</b> (Data Upload and Management): Import, sensor connection, data versions, demo data</td>
    <td width="50%" valign="top"><img src="docs/screenshots/settings.jpg" alt="Tables and fields for quality parameters, limits and sensors, with a list of the sections at the side"><br><b>Settings</b>: Parameters, limits, sensors, phases, appearance, motion</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/themes.jpg" alt="The phases of a batch as photographs and its forecast curve, once in the light and once in the dark theme"><br><b>Light and dark</b>: Photographs stay dark, the working surfaces follow the theme</td>
    <td width="50%" valign="top"><img src="docs/screenshots/phone.jpg" alt="Dashboard, live prediction and menu on a phone"><br><b>Phone</b>: The same pages on small screens</td>
  </tr>
</table>

Every page opens with a photograph and one sentence that says how things stand. The line at the bottom leads to all eleven pages, *Menu* shows them in large type. The button at the top right switches between the dark and the light theme, and the browser remembers the choice.

The photographs are symbols. None of them shows the plant whose data is on the page, and the heat colours are drawn from their brightness, not measured.

**Motion** can be set to full, calm or none under *Settings*. Calm means that nothing moves by itself: a page draws only when there is something new. When the system asks for less motion, as the Windows Server used for the tests does, the pages start calm and offer *Turn on animations* at the top right.

## Features

| Area | What it does |
|---|---|
| Data upload | CSV and Excel files, suggested column mapping, checks for IDs, timestamps, duplicates, missing values and impossible sensor values. The original file is kept byte for byte. |
| Live data | Sensor readings over HTTP, one by one or up to 5,000 per request. Batches are recognised automatically when the source sends no batch ID. |
| Prediction | Every quality parameter, for a finished batch, up to the end of a phase, or at any point of a running batch. Each value comes with an interval and is stored in the history. |
| Models | Ridge regression, random forest, XGBoost, CatBoost and an LSTM, compared for each quality parameter. The best validated one is used. |
| Anomaly detection | Statistical process monitoring and Isolation Forest, with severity, usual range and an explanation for every event. |
| Explanations | SHAP values: overall, per quality parameter and per batch, with positive and negative contributions. |
| Interface | Eleven pages, each with its own photograph and layout: live refresh, pop-up notifications, batch search and filters, dark and light theme, three levels of motion, and layouts for desktop, tablet and phone. Every chart has its values as a table. |
| Reports | PDF, Excel, CSV or web page: batch report, quality summary, anomaly log, model performance. |
| History | Every version of the training data and of the models is recorded, with a fingerprint of the data each model was trained on. |

## How it works

```mermaid
flowchart TB
    files["CSV and Excel files"] --> check["Validation and<br>batch recognition"]
    live["Sensor readings<br>over HTTP"] --> check
    check --> db[("SQLite")]
    db --> features["Cleaning and<br>features"]
    features --> models["Model training<br>and comparison"]
    db --> anomalies["Anomaly<br>detection"]
    models --> predictions["Predictions with<br>an interval"]
    models --> shap["Explanations<br>with SHAP"]
    predictions --> pages["Web pages, reports,<br>notifications, API"]
    anomalies --> pages
    shap --> pages
```

A new reading is checked, stored, used for a new prediction and compared with the usual profile, all within one request. Training is separate and runs only when you start it.

## Technology stack

| Part | Used |
|---|---|
| Frontend | HTML5, CSS3, browser JavaScript, Chart.js, Anybody and Archivo fonts, Lucide icons, photographs under free licences (all stored in the project) |
| Backend | Python 3.12, FastAPI, Uvicorn |
| Data | pandas, NumPy, SQLite through SQLAlchemy |
| Machine learning | scikit-learn, XGBoost, CatBoost, TensorFlow/Keras (LSTM), SHAP |
| Files | openpyxl, xlrd, ReportLab |

No Node.js, no Docker, no frontend framework and no build step. After the installation the platform runs without an internet connection.

## Project structure

```
run.py                  starts the web pages, the API and its documentation
start.bat               the same for Windows, installs everything on first use
simulate.py             mock sensor feed for tests without a plant
frontend_server.py      serves the web pages
requirements.txt        Python libraries with fixed versions
.env.example            all environment variables, copy it to .env
config/                 default process definition (parameters, sensors, phases, limits)
backend/
  main.py               the FastAPI application
  api/                  endpoints, one file per topic, and the memory for repeated answers
  core/                 configuration, access protection, logging
  database/             tables and sessions
  ingestion/            reading files, validation, batch recognition, storing
  preprocessing/        cleaning, rolling values
  features/             feature engineering
  ml/                   algorithms, validation, training, data and model versions
  prediction/           prediction engine, updates after new readings
  anomaly/              usual profile, detection, stored events
  explainability/       SHAP
  reports/              report contents, PDF, Excel, CSV and web page
  demo/                 synthetic batches and the simulated feed
frontend/
  index.html, pages/    the eleven pages
  css/                  theme (colours, fonts), layout (frame, photo scene, menu), components, pages
  js/core/              API calls, page frame, photo scene, charts, drawn vessel, icons, shared parts
  js/pages/             one script per page
  photos/               photographs with their heat pictures, authors in CREDITS.md
  vendor/               Chart.js, fonts, licences
tests/                  automated tests
docs/screenshots/       the pictures in this file
data/                   created on first start: database, uploads, models, reports, logs
```

## Installation

You need 64-bit [Python 3.12](https://www.python.org/downloads/), about 4 GB of free disk space (the installed libraries take 2.4 GB) and, for the installation only, an internet connection. A graphics card is not used. The platform was tested on Windows Server 2019. Windows 10 and 11 should work the same way but were not tried.

**Simplest way:** double-click `start.bat`. It creates the Python environment, installs the libraries and starts the platform.

**By hand**, in the project folder:

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

The code is not tied to Windows. On Linux or macOS, which were not tested either, use `python3.12 -m venv .venv` and `.venv/bin/python` instead.

## Running

```
.venv\Scripts\python run.py
```

| What | Address |
|---|---|
| Web application | http://localhost:6173 |
| Backend (API) | http://localhost:8090 |
| API documentation | http://localhost:8070/docs, also http://localhost:8090/docs |

Stop everything with Ctrl+C. Backend and frontend can also be started separately, in two windows:

```
.venv\Scripts\python run.py --backend-only
.venv\Scripts\python frontend_server.py
```

### If the pages feel slow

- **Motion.** Without a graphics card, or over Remote Desktop, the processor has to draw everything. Leave *Motion* under *Settings* at calm or none on such a computer.
- **Other programs.** A program that keeps the processor busy slows the pages and the predictions down as well. The Task Manager shows which one it is.
- **First visit.** Only the first visit loads scripts, styles and photographs. The browser then keeps them until a file changes, and the server keeps its answers until the data changes.

### On Windows

Do not start the API with a plain `uvicorn` command. Python's default event loop there can close the port for good when a client disconnects at the wrong moment; `run.py` uses a loop that keeps running. It serves up to 400 connections at the same time on Windows.

### First steps with demo data

1. Open *Data Upload and Management* and choose *Load demo data*. This creates 220 synthetic batches and trains 15 models in the background. On a four-thread computer that took six to nine minutes.
2. Open *Live Quality Prediction* and choose *Start feed*, or run `.venv\Scripts\python simulate.py`.

Demo data and production data are kept apart everywhere. A model trained on demo data can never score a production batch, and every page and report that shows demo data says so. After your first upload, choose *Show production data* in the result to see your own batches. The same button appears under *Data Upload and Management*, *Demo data*, as soon as both kinds exist.

## Configuration

**Process settings** (quality parameters, limits, sensors, phases, thresholds, training) are edited on the *Settings* page. The defaults are in `config/default_config.json`.

**Technical settings** are environment variables. Copy `.env.example` to `.env` and change what you need. Variables that are already set in the environment win over the file. Restart the platform after a change.

| Variable | Default | Meaning |
|---|---|---|
| `INDUSTRIAL_AI_API_KEY` | none | Access key for the whole platform, at least 16 characters |
| `INDUSTRIAL_AI_INGEST_KEY` | none | Second key for gateways, may only send sensor readings |
| `INDUSTRIAL_AI_SESSION_HOURS` | `12` | Hours until a browser has to sign in again |
| `INDUSTRIAL_AI_HOST` | `127.0.0.1` | `0.0.0.0` opens the platform to the network and needs an access key |
| `INDUSTRIAL_AI_FRONTEND_PORT` | `6173` | Web pages |
| `INDUSTRIAL_AI_BACKEND_PORT` | `8090` | API |
| `INDUSTRIAL_AI_DOCS_PORT` | `8070` | Second address of the API and its documentation, `0` switches it off |
| `INDUSTRIAL_AI_CORS_ORIGINS` | the two local page addresses | Addresses the web pages are opened from, separated by commas |
| `INDUSTRIAL_AI_DATA_DIR` | `data` | Database, uploads, models, reports and logs |
| `INDUSTRIAL_AI_MAX_UPLOAD_MB` | `50` | Largest upload |
| `INDUSTRIAL_AI_MAX_ROWS` | `1000000` | Most rows per file |
| `INDUSTRIAL_AI_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

**Access.** Without a key the platform only answers programs on the same computer. With `INDUSTRIAL_AI_API_KEY` set, the web pages ask for the key once, and other programs send it in the `X-API-Key` header. Create a key with:

```
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Keys are read from the environment and never stored in the database or the log. The connection itself is not encrypted: put the platform behind a reverse proxy with HTTPS before you open it to a network.

**Log.** Changes, warnings and errors are written to `data/logs/industrial_ai.log` (five files of 2 MB). *Settings* shows the latest problems. An unexpected error gives the user a reference number that leads to its log entry.

## Dataset formats

| Format | Details |
|---|---|
| `.csv` | Separator comma, semicolon, tab or vertical bar. UTF-8, UTF-16 or Windows-1252. Decimal commas are understood when the separator is not a comma. |
| `.xlsx`, `.xlsm`, `.xls` | Only the first sheet is read. No password protection. |

The first row holds the column names. A file may have up to 50 MB, 1,000,000 rows and 500 columns.

### Required columns

| Column | Needed for | Example |
|---|---|---|
| Batch ID | always, unless batches are to be recognised automatically | `24/0117` |
| Timestamp | sensor readings | `2026-01-15T08:30:00` |
| At least one sensor | sensor readings | `81.4` |
| At least one quality parameter | lab results | `7.02` |
| Phase | optional, otherwise derived from the planned duration of the phases | `Reaction` |
| Product | optional | `Compound A` |
| Production line | optional, needed for automatic recognition when a file covers several lines | `Reactor 1` |

The names do not have to match: common names such as `Lot`, `Temp (°C)` or `SG` are recognised, and every column can be assigned by hand. Sensor readings and lab results may be in one file, or in separate files that share the batch ID. *Download template* on the upload page gives an empty CSV with all configured columns.

A file with sensor readings:

```
Batch ID,Timestamp,Phase,Temperature,Pressure,Inline pH
24/0117,2026-01-15 08:30,Charging,25.1,1.01,8.42
24/0117,2026-01-15 08:35,Charging,25.3,1.02,8.41
```

A file with lab results:

```
Batch ID,Final pH,SG,Moisture
24/0117,7.02,1.0512,10.9
```

**Default sensors:** temperature, pressure, agitator speed, flow rate, inline pH, viscosity, ambient humidity. **Default quality parameters:** final pH, specific gravity, moisture. Both lists can be changed under *Settings*.

**Timestamps** may be ISO 8601, day first (`31/12/2025`, tick the option), Excel dates, or epoch seconds or milliseconds. Times without an offset count as plant-local time.

### What the validation does

| Finding | Result |
|---|---|
| Missing batch ID, unreadable timestamp, timestamp before 1990 or in the future | Row is rejected |
| Same batch and timestamp twice in the file | The last row counts |
| Reading that is already stored | Skipped, so importing a file twice changes nothing |
| Text where a number belongs | Value is left empty |
| Sensor value outside the possible range | Stored and marked as a sensor fault, ignored by the models |
| Lab value outside the valid range | Value is left empty |
| Missing sensor value | Stays empty in storage; short gaps are filled from earlier readings, for the models only |

Every finding is listed with its row number after the import.

## Uploading data

1. Open *Settings* and check the quality parameters, sensors and phases. Set the phases before the first import.
2. Open *Data Upload and Management*, choose the file, then *Upload and preview*.
3. Check the suggested columns and match phase names that were not recognised.
4. Choose *Validate and import*. The result shows the imported rows, the new batches and all findings. If the pages still show demo data, choose *Show production data* there.

Lab results of running batches are entered under *Batch Monitoring*, *Enter lab results*, or uploaded as a second file.

*Data versions* on the same page lists each state of the training data and the models trained on it. *Original* downloads the untouched file.

## Live sensor data

A gateway sends readings to the API. In the Command Prompt:

```
curl -X POST http://localhost:8090/api/sensors/readings -H "Content-Type: application/json" -d "{\"readings\": [{\"batch_id\": \"B-1001\", \"timestamp\": \"2026-01-15T08:30:00\", \"phase\": \"Reaction\", \"values\": {\"temperature\": 81.4, \"inline_ph\": 7.3}}]}"
```

In PowerShell:

```
Invoke-RestMethod -Method Post http://localhost:8090/api/sensors/readings -ContentType application/json -Body '{"readings": [{"batch_id": "B-1001", "timestamp": "2026-01-15T08:35:00", "phase": "Reaction", "values": {"temperature": 81.6, "inline_ph": 7.28}}]}'
```

Each request stores the readings, creates unknown batches, updates the predictions and checks for anomalies. The answer contains all of that. Repeating a request is safe, for example after a lost connection: a reading is stored once and then counted as `already_stored`. New readings for a finished batch are refused.

**Without a batch ID** the platform recognises the batches of each `line` itself. A new batch starts when the process returns to its first phase, when the product changes, or after a pause of more than 120 minutes (adjustable). Its ID is built from the line and the first timestamp, for example `AUTO-Reactor-1-20260115-083000`.

**Refresh and notifications.** The live pages ask for news every 5 seconds. *Live updates and notifications* under *Settings* changes the interval and the severity from which a new anomaly pops up.

**Without a plant,** use the mock sensor feed. It sends synthetic readings to the same address, without batch IDs, and stores them as demo data:

```
.venv\Scripts\python simulate.py
.venv\Scripts\python simulate.py --lines 2 --batches 3 --interval 0.5
.venv\Scripts\python simulate.py --fault overshoot
```

## Training models

1. Import at least 30 finished batches with sensor readings and lab results. The LSTM needs 60.
2. Open *Model Performance*, choose the parameters and algorithms, then *Start training*. Training runs in a process of its own, so live data keeps flowing.
3. Compare the models. The one with the lowest validation error is used automatically; *Use this model* chooses another one.

Models that already used exactly the same data and settings are not trained again. *Train again anyway* overrides that. Older versions stay available until you delete them.

**How the errors are measured**

- Batches are sorted by start time. The newest 20 % are held out. They play no part in training or in choosing a model.
- The other batches are validated in three steps, each time training on the past and testing on the batches that follow.
- All readings of a batch stay on the same side of every split, and every feature uses only readings up to the moment of the prediction.
- MAE, RMSE and R² are measured on training, validation and holdout batches, overall and per phase.
- Overfitting is judged by the gap between R² on training and on validation batches: low up to 0.15, moderate up to 0.30, high above. A model that is no better than the historical average gets a warning.

To add a quality parameter, enter it under *Settings*, import its lab results and train. No code has to be changed.

## Predictions

| Where | What |
|---|---|
| *Live Quality Prediction* | All running batches. A new prediction follows each new reading, and a curve shows how the forecast developed since the start of the batch. |
| *Live Quality Prediction*, *Predict from part of the batch* | What the models would have said at the end of a phase or at a share of the batch. Later readings are not used. |
| *Historical Batch Analysis* | Predictions at the end of each phase, next to the lab result. |
| *Batch Monitoring*, *Predict now* | A new prediction for the selected batch. |
| *Actual vs Predicted* | Lab results against predictions that never saw them, with MAE, RMSE, R² and the error of each batch. |
| `POST /api/predictions/run` | The same for other programs: `{"batch_id": "B-1001", "phase": "Reaction"}`, or with `progress` or `until`. |
| `GET /api/predictions/course` | How the forecast of a batch developed, in one request: `?batch_id=B-1001&by=phase`, or `by=progress` for steps of 5 %. Nothing is stored. |

The first prediction needs two readings. Its interval comes from the errors on batches the model had not seen, separately for each phase, and is meant to contain the real value in 90 % of the cases. *Model Performance* shows how often it really did.

A prediction is marked as less reliable when the batch looks unlike the training data or when a sensor shows a critical anomaly. Check that sensor first: a failed sensor can move a prediction far outside its interval.

## Anomaly detection

Every new reading is checked automatically. *Anomaly Detection* lists the events with filters and shows each one in a chart with its usual range. *Acknowledge* closes an event. *Check all batches again* repeats the check, for example after a change of the thresholds.

| Method | Finds |
|---|---|
| Sensor range | Values the sensor cannot really have measured |
| Control limit | Readings far from the usual value at that moment of the phase |
| Change within batch | Sudden jumps compared with the batch's own recent level |
| Sustained shift, trend | Long stretches on one side of the usual value, steady drifts |
| Phase deviation | A phase with an unusual average or duration |
| Isolation Forest | Unusual combinations of several sensors |

Severity follows the distance from the usual value: warning from 3.5 sigma, high from 5, critical from 8. All thresholds are under *Settings*. The usual profile is learned from at least 15 finished batches; before that, only the sensor range is checked.

## Explanations

*Feature Importance* shows which sensors and features matter for each quality parameter, measured with SHAP on the holdout batches. *Why did one batch get its prediction?* on the same page shows what raised and what lowered the prediction of a single batch, at the end of any phase. The average prediction plus all contributions equals the prediction. The contributions describe the model; they do not prove causes in the process.

## Reports

Open *Reports*, choose the report and the format, then *Create report*.

| Report | Contents |
|---|---|
| Batch report | Batch data, phases, predictions, lab results, prediction errors, anomalies, important process variables, model performance |
| Quality summary | All batches with lab results, predictions and errors |
| Anomaly log | All events with value, usual range, severity and explanation |
| Model performance | All models with their errors, overfitting check, data version and important variables |

PDF reports also contain charts. Reports on demo data are marked as such.

## Tests

```
.venv\Scripts\python -m pytest
```

The tests use a temporary folder and never touch `data/`. They train real models, so a full run takes six to nine minutes on a four-thread computer, and longer while other programs keep it busy. A single file runs on its own, for example `.venv\Scripts\python -m pytest tests/test_uploads.py`.

## Connecting a real plant

These steps are open, because they depend on the site:

1. **Data source.** A gateway or historian export that sends readings to `POST /api/sensors/readings`. There is no built-in OPC UA, MQTT or Modbus client.
2. **Process definition.** The real sensors, units, phases, durations and specification limits, entered under *Settings*.
3. **History.** Finished batches with lab results: 30 at least, a few hundred for dependable models.
4. **Validation.** A comparison of predictions and lab results on new batches, before anyone relies on them.
5. **Operation.** Access keys, HTTPS, a Windows service or scheduled task that starts `run.py`, and a backup of the `data` folder.

## Credits

- **Photographs:** symbol pictures under free licences. [Authors, licences and sources](frontend/photos/CREDITS.md)
- **Fonts:** Anybody and Archivo, SIL Open Font License 1.1
- **Icons:** Lucide, ISC License
- **Charts:** Chart.js, MIT License
