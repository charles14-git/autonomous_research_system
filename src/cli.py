"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adoption import (
    ADOPTION_STATUSES,
    get_adoption,
    idea_title_from_report,
    list_adoptions,
    set_adoption,
)
from .audit import AuditError, audit_target
from .config import (
    PROJECT_DIR,
    ConfigError,
    load_config,
    load_openrouter_key,
    load_profile,
)
from .index import update_library_index
from .llm import BudgetExceeded, LLMError, OpenRouterClient, list_openrouter_models
from .media import IngestError, fetch_source, normalize_video_id
from .pipeline import PipelineError, prepare_only, run_url


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autonomous_research_system",
        description="Turns YouTube videos into reports covering ideas, viability, plausibility, and benefit.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="Analyzes one or more YouTube URLs.")
    run.add_argument("urls", nargs="+", help="YouTube URLs or video IDs.")
    run.add_argument("--config", help="Path to a config JSON (defaults to the local SQLite settings).")
    run.add_argument("--profile", help="Path to a profile JSON (defaults to the active database profile).")
    run.add_argument("--out", help="Base reports folder (defaults to library/).")
    run.add_argument("--model-extract", help="OpenRouter model for extraction.")
    run.add_argument("--model-evaluate", help="OpenRouter model for evaluation and synthesis.")
    run.add_argument("--budget", type=float, help="Maximum budget in USD per video.")
    run.add_argument("--refresh", action="store_true", help="Ignores video and model-call caches.")
    run.add_argument(
        "--prepare-only",
        action="store_true",
        help="Only downloads the transcript and saves segments; does not call the model.",
    )

    audit = subparsers.add_parser(
        "audit",
        help="Audits the quality of an existing report with a second extractor and an independent judge.",
    )
    audit.add_argument("targets", nargs="+", help="Video ID or report folder inside library.")
    audit.add_argument("--config", help="Path to a config JSON.")
    audit.add_argument("--out", help="Base reports folder (defaults to library/).")
    audit.add_argument("--model-extract", help="OpenRouter model for the second extractor.")
    audit.add_argument("--model-judge", help="OpenRouter model for the audit judge.")
    audit.add_argument("--judge-reasoning", help="Judge reasoning effort (none, low, medium, high).")
    audit.add_argument("--budget", type=float, help="Maximum budget in USD per audit.")
    audit.add_argument("--refresh", action="store_true", help="Ignores the model-call cache.")

    adoption = subparsers.add_parser(
        "adoption", help="Idea adoption log: analysis, viability, and implementation."
    )
    adoption_sub = adoption.add_subparsers(dest="adoption_command", required=True)
    adoption_list = adoption_sub.add_parser("list", help="Lists ideas recorded for adoption.")
    adoption_list.add_argument("--status", choices=ADOPTION_STATUSES, help="Filter by status.")
    adoption_list.add_argument("--json", action="store_true", help="JSON output.")
    adoption_show = adoption_sub.add_parser("show", help="Shows the record and brief for an idea.")
    adoption_show.add_argument("folder", help="Report folder in library/.")
    adoption_show.add_argument("idea_id", help="Idea ID, for example I02.")
    adoption_show.add_argument("--json", action="store_true", help="JSON output.")
    adoption_set = adoption_sub.add_parser("set", help="Creates or updates an idea's adoption record.")
    adoption_set.add_argument("folder", help="Report folder in library/.")
    adoption_set.add_argument("idea_id", help="Idea ID, for example I02.")
    adoption_set.add_argument("--file", help="JSON with the fields to update (status, summary, files, tests…).")
    adoption_set.add_argument("--brief-file", help="Markdown file with the adoption brief.")
    adoption_set.add_argument("--status", choices=ADOPTION_STATUSES, help="New adoption status.")
    adoption_set.add_argument("--summary", help="Short summary of the verdict.")
    adoption_set.add_argument("--decision", help="Decision made.")
    adoption_set.add_argument("--note", help="Note for the history.")
    adoption_set.add_argument("--json", action="store_true", help="JSON output.")

    models = subparsers.add_parser("models", help="Shows low-cost OpenRouter models for calibration.")
    models.add_argument("--max-input-price", type=float, default=0.50, help="Maximum price per million input tokens (USD).")
    models.add_argument("--filter", default="", help="Substring to filter model IDs.")
    models.add_argument("--limit", type=int, default=30, help="Maximum number of rows.")

    serve = subparsers.add_parser("serve", help="Opens the web dashboard (FastAPI backend + frontend).")
    serve.add_argument("--host", default="127.0.0.1", help="Network interface (local only by default).")
    serve.add_argument("--port", type=int, default=8090, help="Dashboard port (default 8090).")
    serve.add_argument("--reload", action="store_true", help="Automatic reload for development.")
    return parser


def _run_command(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.model_extract:
        config.extract_model = args.model_extract.strip()
    if args.model_evaluate:
        config.evaluate_model = args.model_evaluate.strip()
    if args.budget is not None:
        if args.budget <= 0:
            raise ConfigError("--budget must be positive.")
        config.max_cost_usd_per_video = float(args.budget)
    profile = load_profile(args.profile)
    library_dir = Path(args.out) if args.out else PROJECT_DIR / "library"
    cache_dir = PROJECT_DIR / "cache"

    if args.prepare_only:
        for url in args.urls:
            try:
                source = fetch_source(url, cache_dir / "videos", refresh=args.refresh)
                out_dir = library_dir / source.folder_name
                transcript_path, words, segment_count = prepare_only(source, config, out_dir)
                print(
                    f"[prepare] {source.video_id} | {source.title}\n"
                    f"  {len(source.lines)} lines, {words} words, {segment_count} segments\n"
                    f"  transcript: {transcript_path}",
                    flush=True,
                )
            except (IngestError, PipelineError, ConfigError) as exc:
                print(f"[error] {url}: {exc}", file=sys.stderr, flush=True)
                return 1
        return 0

    api_key = load_openrouter_key()
    failures = 0
    for url in args.urls:
        try:
            video_id, _ = normalize_video_id(url)
        except IngestError as exc:
            print(f"[error] {exc}", file=sys.stderr, flush=True)
            failures += 1
            continue
        client = OpenRouterClient(
            api_key,
            cache_dir,
            budget_usd=config.max_cost_usd_per_video,
            timeout_seconds=config.request_timeout_seconds,
            use_cache=not args.refresh,
        )
        print(f"\n[research] {video_id}: downloading metadata and transcript…", flush=True)
        try:
            result = run_url(
                url,
                config,
                profile,
                client,
                cache_dir=cache_dir,
                library_dir=library_dir,
                refresh_source=args.refresh,
            )
            index_path = update_library_index(library_dir)
            print(
                f"[ok] {result.video_id} | cost of this run ${result.cost_usd:.4f} | "
                f"report: {result.report_md}\n     JSON: {result.report_json}\n"
                f"     index: {index_path}",
                flush=True,
            )
            for warning in result.warnings:
                print(f"     warning: {warning}", flush=True)
        except (IngestError, LLMError, PipelineError, BudgetExceeded) as exc:
            print(f"[error] {video_id}: {exc}", file=sys.stderr, flush=True)
            failures += 1
    return 1 if failures else 0


def _audit_command(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.model_extract:
        config.audit_extract_model = args.model_extract.strip()
    if args.model_judge:
        config.audit_judge_model = args.model_judge.strip()
    if args.judge_reasoning:
        config.audit_judge_reasoning_effort = args.judge_reasoning.strip().lower()
    if args.budget is not None:
        if args.budget <= 0:
            raise ConfigError("--budget must be positive.")
        config.max_cost_usd_per_video = float(args.budget)
    api_key = load_openrouter_key()
    library_dir = Path(args.out) if args.out else PROJECT_DIR / "library"
    cache_dir = PROJECT_DIR / "cache"

    failures = 0
    for target in args.targets:
        client = OpenRouterClient(
            api_key,
            cache_dir,
            budget_usd=config.max_cost_usd_per_video,
            timeout_seconds=config.request_timeout_seconds,
            use_cache=not args.refresh,
        )
        try:
            folder, audit = audit_target(
                target, config, client, library_dir=library_dir, cache_dir=cache_dir
            )
            update_library_index(library_dir)
            judgment = audit["judgment"]
            counts = audit["counts"]
            print(
                f"[audit] {folder.name}\n"
                f"  completeness: {judgment['completeness']} | fidelity: {judgment['fidelity']} | "
                f"omissions: {counts['omissions']} (high {counts['omissions_high']}) | "
                f"possible inventions: {counts['possible_inventions']} | "
                f"cost of this run: ${audit['usage']['execution_cost_usd']:.4f}\n"
                f"  audit: {folder / 'audit.md'}",
                flush=True,
            )
        except (AuditError, LLMError) as exc:
            print(f"[error] audit {target}: {exc}", file=sys.stderr, flush=True)
            failures += 1
    return 1 if failures else 0


def _adoption_command(args: argparse.Namespace) -> int:
    if args.adoption_command == "list":
        data = list_adoptions()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        counts = data["counts"]
        print(
            f"Adoption log: {counts.get('total', 0)} idea(s) · "
            f"{counts.get('analyzed', 0)} analyzed · {counts.get('implemented', 0)} implemented."
        )
        rows = [
            record
            for record in data["adoptions"].values()
            if not args.status or record.get("status") == args.status
        ]
        if not rows:
            print("No ideas recorded with that filter.")
            return 0
        for record in sorted(rows, key=lambda item: (item.get("updated_at") or "", item.get("key") or ""), reverse=True):
            print(
                f"- {record['key']} | {record.get('status')} | {record.get('idea_title') or record.get('idea_id')}"
                + (f" — {record.get('summary')}" if record.get("summary") else "")
            )
        return 0

    library_dir = PROJECT_DIR / "library"
    if args.adoption_command == "show":
        record = get_adoption(args.folder, args.idea_id, include_brief=True)
        if not record:
            raise ConfigError(f"No adoption record for {args.folder} :: {args.idea_id}.")
        if args.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        else:
            brief = record.pop("brief_markdown", "")
            print(json.dumps(record, ensure_ascii=False, indent=2))
            if brief:
                print("\n--- Adoption brief ---\n")
                print(brief)
        return 0

    if args.adoption_command == "set":
        title = idea_title_from_report(library_dir, args.folder, args.idea_id)
        if title is None:
            raise ConfigError(
                f"Idea {args.idea_id} does not exist in report '{args.folder}' in {library_dir}."
            )
        data: dict[str, object] = {}
        if args.file:
            try:
                loaded = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise ConfigError(f"Could not read JSON from {args.file}: {exc}") from exc
            if not isinstance(loaded, dict):
                raise ConfigError("The --file file must contain a JSON object.")
            data.update(loaded)
        if args.brief_file:
            try:
                data["brief_markdown"] = Path(args.brief_file).read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise ConfigError(f"Could not read brief {args.brief_file}: {exc}") from exc
        if args.status:
            data["status"] = args.status
        if args.summary is not None:
            data["summary"] = args.summary
        if args.decision is not None:
            data["decision"] = args.decision
        if args.note is not None:
            data["history_note"] = args.note
        try:
            record = set_adoption(args.folder, args.idea_id, data, idea_title=title)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        if args.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        else:
            print(
                f"[adoption] {record['key']} → {record['status']} | {record.get('summary') or 'no summary'}\n"
                f"  brief: {record.get('brief_path') or '(no brief)'}"
            )
        return 0
    return 1


def _serve_command(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError as exc:
        raise ConfigError(
            "Missing uvicorn. Install the dependencies with: "
            "python -m pip install -r requirements.txt"
        ) from exc
    print(f"Web dashboard: http://{args.host}:{args.port}", flush=True)
    app_module = f"{__package__}.server:app" if __package__ else "src.server:app"
    uvicorn.run(
        app_module,
        host=args.host,
        port=args.port,
        reload=bool(args.reload),
    )
    return 0


def _models_command(args: argparse.Namespace) -> int:
    try:
        rows = list_openrouter_models(prompt_price_max=args.max_input_price)
    except Exception as exc:  # requests can fail in many ways
        print(f"[error] Could not query the OpenRouter catalog: {exc}", file=sys.stderr)
        return 1
    rows = [row for row in rows if ":batch" not in row["id"]]
    needle = args.filter.lower().strip()
    if needle:
        rows = [row for row in rows if needle in row["id"].lower() or needle in row["name"].lower()]
    rows = rows[: max(1, args.limit)]
    if not rows:
        print("No models match the filter.")
        return 0
    print(f"{'Model':58s} {'Input $/M':>12s} {'Output $/M':>11s} {'Context':>10s}")
    for row in rows:
        prompt = "variable" if row["prompt_usd_per_million"] is None else f"{row['prompt_usd_per_million']:.4f}"
        completion = "variable" if row["completion_usd_per_million"] is None else f"{row['completion_usd_per_million']:.4f}"
        print(f"{row['id']:58s} {prompt:>12s} {completion:>11s} {row['context_length']:10d}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run_command(args)
        if args.command == "audit":
            return _audit_command(args)
        if args.command == "models":
            return _models_command(args)
        if args.command == "adoption":
            return _adoption_command(args)
        if args.command == "serve":
            return _serve_command(args)
    except (ConfigError, IngestError, LLMError, PipelineError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0
