# Autonomous Research System

**Creators:** Carlos Diaz ([@charles14-git](https://github.com/charles14-git)) and Frangel Veloz ([@frangelvz](https://github.com/frangelvz)).

A local tool for turning long YouTube videos into structured research reports. You give it a URL, it gets the transcript (captions, or local Whisper when captions are missing), splits it into segments, extracts ideas with timestamps and quotes, and scores each idea against an evaluation profile you define. A second model can audit the report, and another pass can check strong claims against OpenAlex. Reports are saved as Markdown and JSON in `library/`.

The backend is Python (FastAPI). The web panel is plain HTML/CSS/JS with no build step. It runs on `127.0.0.1` for a single user.

![Home dashboard](docs/screenshots/home.png)

| Analysis | Library |
|---|---|
| ![Analysis view](docs/screenshots/analyze.png) | ![Library view](docs/screenshots/library.png) |

| Report view | Cross-video memory |
|---|---|
| ![Report view](docs/screenshots/report.png) | ![Cross-video memory](docs/screenshots/memory.png) |

| Evaluation profile | Settings |
|---|---|
| ![Evaluation profile](docs/screenshots/profile.png) | ![Settings](docs/screenshots/settings.png) |

The screenshots show the panel with a few demo reports. No reports are included in the repo; they are generated when you analyze videos.

## What it does

- Downloads metadata, chapters and subtitles from YouTube with `yt-dlp`. If subtitles are missing or YouTube rate-limits captions, it downloads the audio and transcribes it locally with `faster-whisper`.
- Optionally extracts frames from a low-resolution video and sends them to a vision model to read slides, code, charts and tables.
- Splits the transcript by chapters, extracts atomic ideas per segment, then consolidates and evaluates them in a second pass.
- Scores ideas separately by plausibility of the mechanism, evidence, viability, effort, dependencies, confidence, recommended action and benefit over short, medium and long horizons.
- Checks every quote against the clean transcript (`exact`, `approximate` or `not found`).
- Runs an optional quality audit with a second extractor and a separate judge that compares the report with the full transcript.
- Verifies strong claims against academic abstracts from OpenAlex and stores sources, evidence and verdicts.
- Builds a local cross-video memory index to find repeated concepts, with triage decisions.
- Keeps a persistent analysis queue, request cache, per-video budget and cost accounting.
- Has both a local web panel and a CLI.

## Quick start

Python 3.12 is recommended. `ffmpeg` must be in `PATH` for local Whisper transcription and visual analysis.

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

On Windows, double-click `run.bat` in the project folder. It starts the server and opens `http://127.0.0.1:8090`. From a terminal you can also run:

```powershell
python main.py serve --port 8090
```

The first time the app starts, it creates `data/autonomous.db` with one editable **Sample profile** and an empty library. The folders `data/`, `cache/`, `library/` and `state/` are created at runtime and ignored by git.

The server listens on `127.0.0.1` only and has no authentication. Do not expose it to the internet or an untrusted network.

## Using the web panel

The panel is organized around the workflow: set up a key and a profile, analyze videos, then read, audit and verify the reports. The left sidebar switches between views, changes the active profile, toggles the light/dark theme and shows the current system status.

### 1. Save your OpenRouter API key

Open **Settings**. In the **Environment and security** card on the right, paste your key into the password field and press **Save API key**. The key is written to `data/.env` and is never shown again. You can also set the `OPENROUTER_API_KEY` environment variable; it takes priority over `data/.env`.

Once a key is present, the status strip in Settings shows **OpenRouter key · Configured in .env** and the bottom of the sidebar changes to **SYSTEM READY**. The same Settings page holds the model choices, default budget, visual analysis limits, YouTube options and the OpenRouter catalog. Use **Save changes** at the top right for the settings form (the API key has its own save button).

### 2. Create or edit an evaluation profile

Open **Profile**. The app starts with a complete **Sample profile** so you can run an analysis right away. It has four sections that change how ideas are scored:

- **Priorities** with a weight (`Very high`, `High`, `Medium`, `Low`) and a short description. Benefit in each horizon is judged against these.
- **Constraints** such as time, budget or hardware limits.
- **Ecosystem** describing what you already have (scripts, notebooks, datasets, services) and how viability should be judged inside it.
- **Benefit horizons** defining what short, medium and long term mean for your project, plus cross-cutting **evaluation guidance**.

Use **New** to start an empty profile, **Duplicate** to copy the selected one, or the trash button to delete it. A profile must have at least one priority, one constraint, an ecosystem section, the three horizons and at least one guidance line before the Analysis view will accept it. The selected profile is active per section: reports and analyses are scoped to it, and every report stores a snapshot of the exact profile version used. You can switch profiles from the bottom of the sidebar, from the Profile view or from the dropdown in Analysis.

### 3. Analyze a video

Open **Analysis**. Paste one or more YouTube URLs into the text box, one per line. Regular `youtube.com/watch` URLs, `youtu.be`, Shorts, embeds and raw 11-character IDs are accepted. A job takes up to 10 videos, and each video is saved in its own folder.

Pick the **Evaluation profile**, leave **Include visual analysis** checked if you want frames and vision notes (it needs `ffmpeg` and adds a small vision cost; you can turn it off per video). The **Try with** buttons fill the box with example URLs. Under **Advanced options** you can override the extraction model, the evaluation model and the maximum budget per video; the **Choose** buttons open a searchable list from the OpenRouter catalog with prices and context length.

Press **Start analysis**. The job runs in the background, one video at a time. The dock at the bottom of the panel shows the current stage and progress while you keep using the other views, and **Recent jobs** on the right lists jobs from the current server session. Stages are transcription, segmentation, extraction, evaluation and, if enabled, visual analysis.

Below the form is the **Persistent video queue**. Paste URLs there and press **Add to queue** to leave videos for later. The queue is stored in `state/inbox.json`, survives restarts, and processes items automatically when a key is configured. You can pause and resume it, remove pending items, retry failed ones, clear finished items and open the report when an item is done. If YouTube returns 429, the item waits for the cooldown and is retried automatically.

### 4. Read the reports

Finished analyses appear in **Library**. You can search by title, channel or idea text, filter by audit status, rating or recommended action, and sort by date or other fields. Each card shows the rating for the profile, whether it has been audited, the top ideas, cost and idea count.

Open a report to see its header with the buttons **YouTube**, **Markdown**, **JSON**, **Re-audit** and delete. The tabs are:

- **Summary** — central thesis, executive summary, final ideas and verified quotes, cost, audit result, highlighted ideas, fit with the active profile and the audit card.
- **Ideas** — the full idea list with filters and sorting. Click an idea to open its drawer: scores and reasoning, video quotes, visual evidence, viability, effort, dependencies, benefit by horizon, risks, missing information, next step, related ideas from other videos, triage status and adoption status.
- **Coverage** — every segment with its time range, chapters, raw ideas, final idea IDs and extraction note, plus the raw ideas that were not assigned to a final idea and why.
- **Visual** — extracted frames and the vision model notes when visual analysis was enabled.
- **Audit** — the independent audit verdict, completeness and fidelity, omissions, possible inventions and other issues.
- **Verification** — claims from the report, their verdicts and sources, plus a form for checking a custom claim.
- **Transcript** — the clean timestamped transcript.
- **Appendix** — profile snapshot, model and generation details, usage table, cost breakdown and warnings.

Triage is available from the idea drawer and from the dropdown on memory cards. The four states are `Pending`, `In review`, `Adopted` and `Discarded`; decisions are stored on the server in `state/decisions.json` and shared by the report, Memory and Home views.

### 5. Audit reports

Open **Audit** to see all reports, how many have been audited, total omissions, possible inventions and audit cost. Use the **All / Audited / Pending** filters, then **Audit report**, **View audit** or **Re-audit** on a card. The **Audit pending** button in the header queues every report that has not been audited yet.

The audit runs a second extractor with a different model over the same segmented transcript, then an independent judge compares those ideas with the final report and the full transcript. It reports omissions (with importance, timestamps, quote, closest existing idea and why it is not covered), possible inventions or misattributions, other issues, and completeness/fidelity ratings. It uses the same cache and per-video budget as the analysis. Treat the result as a second opinion that helps you find parts to check against the video, not as ground truth.

### 6. Verify claims

Inside a report, open **Verification**. The evaluation proposes a few strong claims from the video. Press **Verify pending (N)** to check them all, or **Verify** on a single card. There is also a **Custom claim** form at the bottom if you want to check a claim that was not in the report; you can optionally link it to idea IDs.

For each claim the system asks a small model for an English academic query, searches OpenAlex for up to four papers, and asks a conservative judge to compare the abstracts with the claim. The result is one of `Supported`, `Partial`, `Contradicted` or `Insufficient`, with a confidence level, a short summary, per-source reading notes, caveats, a suggested sentence for the report and links to the papers. Results are saved as `verification.json` and `verification.md` in the report folder. If no sources are found or the abstracts do not address the claim, the verdict is `Insufficient`.

### 7. Cross-video memory

Open **Memory** to see repeated concepts across reports. The index is built locally with TF-IDF and cosine similarity; there are no embeddings or external calls. The top row shows shared concepts, connected ideas, videos in memory and saved decisions. The connection matrix shows how many clusters each pair of videos shares.

Below that you can search clusters and filter by triage status, idea type, adoption status and sort order. Each cluster shows the videos and ideas involved, keywords, an affinity score, the recommended action and a status dropdown. Use **Open details** to jump to the idea inside its report and open its drawer.

### 8. Home and sidebar

**Home** collects the high-level state: number of reports, final ideas and audited reports, total analysis cost, verified claims, report tiles with the latest items, desk notes for claims, queue, audits and adoption, and the weights of the active profile. The URL box at the top sends you to Analysis with that URL already filled in.

The sidebar shows the navigation with small counters (library total, audit ratio, queue pending), the active profile selector, the OpenRouter key status and the seal with the audited ratio. The sun/eye button switches between dark and light themes and saves the choice in `localStorage`; the small arrow next to **INDEX** collapses the navigation on narrow screens.

## CLI

The same workflow is available from the terminal:

```powershell
# Analyze one or more videos
python main.py run "https://www.youtube.com/watch?v=qcUCBLRcGLA"
python main.py run URL1 URL2 URL3

# Download transcript and segments only
python main.py run URL --prepare-only

# Change models or budget for a run
python main.py run URL --model-extract deepseek/deepseek-v4.1-flash `
  --model-evaluate openai/gpt-6-luna --budget 0.10

# Ignore video and model caches
python main.py run URL --refresh

# Audit existing reports by folder or video ID
python main.py audit qcUCBLRcGLA

# Adoption registry commands
python main.py adoption show <folder> I02
python main.py adoption set <folder> I02 --status viable `
  --summary "Verdict in one sentence." --brief-file path/to/brief.md
python main.py adoption list --status viable

# Browse low-cost models from the OpenRouter catalog
python main.py models --max-input-price 0.50 --filter deepseek

# Start the web panel
python main.py serve --port 8090
```

`run` also accepts `--profile path/to/profile.json` and `--out folder` for a custom profile file or reports folder. By default the CLI uses the active profile, settings and `library/` from the project folder.

## How it works

1. **Ingestion.** `src/media.py` fetches metadata, chapters and captions. Manual subtitles are preferred; automatic captions use `json3` to avoid duplicated rolling lines. In `auto` mode, a failed caption download falls back to Whisper. Rate limits trigger cooldowns and, for captions, a temporary switch to local transcription.
2. **Segmentation.** `src/segmentation.py` groups short chapters and splits long ones using word and duration limits.
3. **Extraction.** Each segment is sent to the extraction model with its transcript and, if available, visual notes. The model returns atomic ideas with summaries, quotes, timestamps, claims and open questions.
4. **Evaluation.** `src/pipeline.py` sends the raw ideas and the active profile to the evaluation model, which merges duplicates, accounts for every raw idea, scores each dimension and writes the executive summary. Traceability is checked in code.
5. **Visual analysis (optional).** `src/visual.py` selects frames from chapters and periodic samples, extracts them with `ffmpeg`, filters near-duplicates and describes them with a vision model.
6. **Audit (optional).** `src/audit.py` runs a second extractor with a different model. A judge compares those ideas with the final report and the full transcript, reporting omissions, possible inventions and other issues.
7. **Claim verification (optional).** `src/verification.py` turns a claim into an English academic query, searches OpenAlex for up to four papers and asks a conservative judge for a verdict with evidence.
8. **Output.** The pipeline writes `report.json`, `report.md`, `transcript.txt`, `raw_ideas.json`, `metadata.json` and `usage.json` into a per-video folder under `library/`.

## Project layout

```
autonomous_research_system/
  main.py                 CLI entry point
  run.bat                 Windows launcher for the web panel
  src/
    __init__.py           package version
    adoption.py           idea adoption registry and briefs
    audit.py              independent report audit
    cli.py                command-line interface
    config.py             settings, profiles and .env loading
    database.py           SQLite storage for profiles and settings
    inbox.py              persistent video queue
    index.py              library/index.md generator
    llm.py                OpenRouter client, cache and usage tracking
    media.py              YouTube ingestion, subtitles and Whisper
    memory.py             TF-IDF memory index and triage decisions
    pipeline.py           segmentation, extraction and evaluation flow
    report.py             Markdown report renderer
    schema.py             labels, normalization and quote checks
    segmentation.py       chapter grouping and transcript formatting
    server.py             FastAPI backend for the web panel
    utils.py              progress, timestamps and atomic writes
    verification.py       OpenAlex claim verification
    visual.py             frame selection, extraction and vision notes
  prompts/                system prompts used by each model task
  tests/                  pytest test suite
  web/static/             index.html, CSS, JS, fonts and icons
  docs/screenshots/       images used in this README
  requirements.txt        Python dependencies
  data/                   SQLite database and .env (created at runtime)
  cache/                  video, LLM and Whisper caches (created at runtime)
  library/                generated reports (created at runtime)
  state/                  queue, triage and adoption records (created at runtime)
```

## Configuration

Settings are stored in the local SQLite database `data/autonomous.db` and edited from the Settings view:

| Area | Fields |
|---|---|
| Models | `extract_model`, `evaluate_model`, `audit_extract_model`, `audit_judge_model`, `verify_query_model`, `verify_judge_model`, `visual_model` |
| Generation | `extract_temperature`, `evaluate_temperature`, `extract_max_tokens`, `evaluate_max_tokens`, `audit_*_max_tokens`, `verify_judge_max_tokens`, `*_reasoning_effort` |
| Cost and limits | `max_cost_usd_per_video`, `request_timeout_seconds`, `segment_max_words`, `segment_max_seconds` |
| YouTube | `youtube_transcription_mode` (`auto`, `audio`, `subtitles`), `whisper_model`, `youtube_cookies_from_browser`, `youtube_proxy`, `youtube_cookies_file` |
| Visual analysis | `visual_analysis_default`, `visual_model`, `visual_max_frames`, `visual_frame_interval_seconds`, `visual_image_width`, `visual_max_tokens_per_frame` |

YouTube cookies can also come from `YOUTUBE_COOKIES_FILE`, `YOUTUBE_COOKIES_FROM_BROWSER` or `YOUTUBE_PROXY`, or from a `cookies.txt` file in the project folder. Cookies are used locally by `yt-dlp` and are never written into reports, caches or the panel.

### Transcription modes

| Mode | Behavior |
|---|---|
| `auto` (default) | Try YouTube subtitles. If none exist or the request fails (including 429), download audio and transcribe locally with Whisper. |
| `audio` | Always transcribe locally with Whisper. |
| `subtitles` | Use YouTube subtitles only. Retries and applies a 10-minute circuit breaker on rate limits. |

Local Whisper runs on CPU with `faster-whisper` and does not use OpenRouter. Models `tiny`, `base`, `small` and `medium` are available; the first run downloads the selected model into `cache/whisper_models/`. Temporary audio and video files live under `cache/videos/<video_id>/` and are cleaned up after use.

## Output

`library/index.md` is regenerated after analyses and audits. Each report folder has a readable name ending with the YouTube video ID (`<title-slug>__<video_id>`):

| File | Contents |
|---|---|
| `report.md` | Human-readable report |
| `report.json` | Complete bundle: video, profile snapshot, segments, raw ideas, evaluation, coverage, usage and visual notes |
| `transcript.txt` | Clean transcript with timestamps |
| `raw_ideas.json` | Raw ideas before consolidation and evaluation |
| `metadata.json` | Video metadata and chapters |
| `usage.json` | Calls, tokens and cost reported by OpenRouter |
| `audit.md`, `audit.json`, `audit_raw_ideas.json` | Quality audit results and independent extraction |
| `verification.md`, `verification.json` | Claim verification verdicts, evidence, sources and queries |
| `frames/`, `visual_frames.json`, `visual_notes.json` | Extracted frames and vision notes when visual analysis is enabled |

Persistent local state lives in `state/`:

- `state/inbox.json`: persistent analysis queue and pause state.
- `state/decisions.json`: idea triage (`pending`, `in_review`, `adopted`, `discarded`).
- `state/adoptions.json` and `state/adoption_briefs/`: idea adoption registry and Markdown briefs.

`library/`, `cache/`, `state/`, `data/` (including `.env`), `cookies.txt`, `config.json` and `profile.json` are ignored by git. Reports and caches stay on disk so interrupted runs can resume.

## Adoption records

Triage answers whether an idea interests you. Adoption is a separate record about whether the idea exists in or can be integrated into a codebase. Statuses are `not_analyzed`, `in_analysis`, `viable`, `not_viable`, `already_implemented`, `partially_implemented`, `in_progress`, `implemented` and `verified`.

Each record stores a summary, decision, next step, repository areas, files, tests, commits, dependencies, risks, notes and a short history. You can update it from the idea drawer in a report, from the CLI with `main.py adoption ...` or through the API routes `/api/adoptions`, `/api/adoptions/{folder}/{idea_id}`. Markdown briefs are saved under `state/adoption_briefs/`.

## Tests

```powershell
python -m pytest tests -q
```

The tests cover transcript ingestion and parsing, segmentation, label and schema normalization, quote verification, raw-idea accounting, offline report generation, cost caching, configuration validation, cross-video memory, verification normalization, profile CRUD and scoping, persistent queue recovery, YouTube circuit breakers, Whisper VTT conversion, frame selection, visual note normalization, report resolution and the adoption registry.

## Notes and limitations

- The models produce guesses with structure. Quote checks and traceability help you inspect them, but the conclusions still need a human read.
- The tool only writes research reports. It does not place orders, connect to exchanges or modify other projects.
- Visual analysis and Whisper are best-effort. If YouTube blocks the video, `ffmpeg` is missing or a vision call fails, the report falls back to transcript-only with a warning instead of failing the whole run.
- Memory similarity is lexical, not semantic. Two ideas can match on wording while saying different things, and related ideas with different wording may not be linked.
- YouTube may rate-limit an IP. Cookies, a proxy or local Whisper can help, but they do not guarantee access.
- Costs depend on the models you pick and current OpenRouter pricing. Every report records the cost reported by the API; cached calls are not billed again.
- The panel is meant for local use on `127.0.0.1` and has no user authentication.

## License

All rights reserved. See [LICENSE](LICENSE).
