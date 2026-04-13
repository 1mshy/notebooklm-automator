#!/usr/bin/env python3
"""
NotebookLM Podcast Automator
============================
Automatically generates audio podcast overviews for each PDF lecture slide file
using the unofficial notebooklm-py library.

Usage:
    python automator.py [OPTIONS]

Run `python automator.py --help` for full usage.
"""

import asyncio
import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from datetime import datetime

from notebooklm import NotebookLMClient, RPCError, AudioFormat, AudioLength

# ── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("nlm-automator")


# ── State persistence ─────────────────────────────────────────────────────────

STATE_FILE = Path(".automator_state.json")


def load_state() -> dict:
    """Load progress state so the script can resume after interruptions."""
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except json.JSONDecodeError:
            log.warning("State file is corrupted, starting fresh.")
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2))


# ── Core logic ────────────────────────────────────────────────────────────────

async def process_pdf(
    client: NotebookLMClient,
    pdf_path: Path,
    output_dir: Path,
    instructions: str,
    audio_format: AudioFormat,
    audio_length: AudioLength,
    poll_interval: int,
    gen_timeout: int,
    profile: str | None,
    dry_run: bool,
    state: dict,
) -> bool:
    """
    Process a single PDF:
      1. Create notebook
      2. Upload PDF as source
      3. Generate audio overview
      4. Download MP3

    Returns True on success, False on failure.
    """
    stem = pdf_path.stem  # filename without extension, used as notebook title
    output_path = output_dir / f"{stem}.mp3"

    # ── Skip if already done ──────────────────────────────────────────────────
    if state.get(stem) == "done":
        log.info(f"[SKIP]  '{stem}' already processed — delete state file to redo.")
        return True

    log.info(f"[START] Processing '{stem}'")

    if dry_run:
        log.info(f"[DRY]   Would create notebook, upload '{pdf_path.name}', generate audio → '{output_path}'")
        return True

    notebook_id: str | None = state.get(f"{stem}__notebook_id")
    source_id: str | None = state.get(f"{stem}__source_id")
    task_id: str | None = state.get(f"{stem}__task_id")

    try:
        # ── Step 1: Create notebook ───────────────────────────────────────────
        if not notebook_id:
            log.info(f"  → Creating notebook '{stem}'")
            nb = await client.notebooks.create(stem)
            notebook_id = nb.id
            state[f"{stem}__notebook_id"] = notebook_id
            save_state(state)
            log.info(f"  → Notebook created: {notebook_id}")
        else:
            log.info(f"  → Reusing existing notebook: {notebook_id}")

        # ── Step 2: Upload PDF ────────────────────────────────────────────────
        if not source_id:
            log.info(f"  → Uploading '{pdf_path.name}' …")
            source = await client.sources.add_file(notebook_id, pdf_path)
            source_id = source.id
            state[f"{stem}__source_id"] = source_id
            save_state(state)
            log.info(f"  → Source uploaded: {source_id}")

            # Give NotebookLM a moment to index the source before generating
            log.info("  → Waiting 15 s for source indexing …")
            await asyncio.sleep(15)
        else:
            log.info(f"  → Reusing existing source: {source_id}")

        # ── Step 3: Generate audio ────────────────────────────────────────────
        if not task_id:
            log.info("  → Triggering audio overview generation …")
            status = await client.artifacts.generate_audio(
                notebook_id,
                source_ids=[source_id],
                instructions=instructions or None,
                audio_format=audio_format,
                audio_length=audio_length,
            )
            task_id = status.task_id
            state[f"{stem}__task_id"] = task_id
            save_state(state)
            log.info(f"  → Generation started, task: {task_id}")
        else:
            log.info(f"  → Polling existing generation task: {task_id}")

        # ── Step 4: Wait for completion ───────────────────────────────────────
        log.info(f"  → Waiting for generation (timeout={gen_timeout}s, poll every {poll_interval}s) …")
        final = await client.artifacts.wait_for_completion(
            notebook_id,
            task_id,
            timeout=gen_timeout,
            poll_interval=poll_interval,
        )

        if not final.is_complete:
            log.error(f"  ✗ Generation timed out or failed for '{stem}'. Status: {final.status}")
            return False

        log.info("  → Generation complete, downloading …")

        # ── Step 5: Download ──────────────────────────────────────────────────
        output_dir.mkdir(parents=True, exist_ok=True)
        saved = await client.artifacts.download_audio(notebook_id, str(output_path))
        log.info(f"  ✓ Saved: {saved}")

        # Mark done and clean up intermediate state keys
        state[stem] = "done"
        for key in [f"{stem}__notebook_id", f"{stem}__source_id", f"{stem}__task_id"]:
            state.pop(key, None)
        save_state(state)
        return True

    except RPCError as exc:
        log.error(f"  ✗ RPC error for '{stem}': {exc}")
        log.error("    If this is an auth error, re-run: notebooklm login")
        return False
    except Exception as exc:
        log.error(f"  ✗ Unexpected error for '{stem}': {exc}", exc_info=True)
        return False


async def run(args: argparse.Namespace) -> None:
    slides_dir = Path(args.slides_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()

    if not slides_dir.exists():
        log.error(f"Slides directory not found: {slides_dir}")
        sys.exit(1)

    # Collect PDFs, optionally sorted
    pdfs = sorted(slides_dir.glob("*.pdf"))
    if not pdfs:
        log.error(f"No PDF files found in {slides_dir}")
        sys.exit(1)

    log.info(f"Found {len(pdfs)} PDF(s) in {slides_dir}")

    if args.list:
        for p in pdfs:
            print(f"  {p.name}")
        return

    # Filter to only specific files if requested
    if args.only:
        targets = {t.strip() for t in args.only.split(",")}
        pdfs = [p for p in pdfs if p.stem in targets or p.name in targets]
        if not pdfs:
            log.error("None of the --only targets matched any PDF files.")
            sys.exit(1)
        log.info(f"Filtered to {len(pdfs)} PDF(s): {[p.name for p in pdfs]}")

    # Resolve audio format
    fmt_map = {
        "deep_dive": AudioFormat.DEEP_DIVE,
        "brief": AudioFormat.BRIEF,
        "critique": AudioFormat.CRITIQUE,
        "debate": AudioFormat.DEBATE,
    }
    audio_format = fmt_map.get(args.format.lower(), AudioFormat.DEEP_DIVE)

    len_map = {
        "short": AudioLength.SHORT,
        "default": AudioLength.DEFAULT,
        "long": AudioLength.LONG,
    }
    audio_length = len_map.get(args.length.lower(), AudioLength.DEFAULT)

    state = load_state()

    log.info("Connecting to NotebookLM …")
    kwargs = {}
    if args.profile:
        kwargs["profile"] = args.profile

    async with await NotebookLMClient.from_storage(**kwargs) as client:
        succeeded = []
        failed = []

        for i, pdf in enumerate(pdfs, 1):
            log.info(f"\n{'─'*60}")
            log.info(f"[{i}/{len(pdfs)}] {pdf.name}")
            log.info(f"{'─'*60}")

            ok = await process_pdf(
                client=client,
                pdf_path=pdf,
                output_dir=output_dir,
                instructions=args.instructions,
                audio_format=audio_format,
                audio_length=audio_length,
                poll_interval=args.poll_interval,
                gen_timeout=args.timeout,
                profile=args.profile,
                dry_run=args.dry_run,
                state=state,
            )

            if ok:
                succeeded.append(pdf.name)
            else:
                failed.append(pdf.name)

            # Rate-limit courtesy delay between notebooks (skip if last)
            if i < len(pdfs) and not args.dry_run and ok:
                delay = args.delay
                log.info(f"\nWaiting {delay}s before next notebook (rate-limit courtesy) …")
                await asyncio.sleep(delay)

    log.info(f"\n{'═'*60}")
    log.info(f"  Finished: {len(succeeded)} succeeded, {len(failed)} failed")
    if failed:
        log.info(f"  Failed:   {', '.join(failed)}")
    log.info(f"  Podcasts: {output_dir.resolve()}")
    log.info(f"{'═'*60}\n")

    if failed:
        sys.exit(1)


# ── CLI ───────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate NotebookLM audio podcasts from a folder of PDF lecture slides.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
EXAMPLES
  # Generate podcasts for all chapters in ./slides, save to ./podcasts
  python automator.py

  # Use a custom folder and instructions
  python automator.py --slides ./lectures --output ./audio \\
      --instructions "Focus on exam-relevant content and explain each concept step by step."

  # Only process specific chapters (comma-separated stems or filenames)
  python automator.py --only "Chapter01,Chapter04"

  # Use your work enterprise account (separate profile)
  python automator.py --profile work

  # List discovered PDFs without processing
  python automator.py --list

  # Dry-run (shows what would happen, no API calls)
  python automator.py --dry-run

FIRST-TIME SETUP
  pip install "notebooklm-py[browser]"
  playwright install chromium
  notebooklm login              # opens browser for Google auth
  # For a separate work account:
  notebooklm login --profile work

RATE LIMITS
  Google limits audio generation per day (typically 3–10 per day on free/AI Pro).
  The script saves progress to .automator_state.json so you can stop and resume
  across multiple days without reprocessing completed chapters.
        """,
    )

    p.add_argument(
        "--slides", dest="slides_dir", default="./slides",
        metavar="DIR",
        help="Directory containing lecture slide PDFs. (default: ./slides)",
    )
    p.add_argument(
        "--output", dest="output_dir", default="./podcasts",
        metavar="DIR",
        help="Directory to save generated MP3 podcasts. (default: ./podcasts)",
    )
    p.add_argument(
        "--instructions", default="",
        metavar="TEXT",
        help=(
            "Custom instructions for the AI hosts, e.g. "
            '"Explain this like I am preparing for a final exam and focus on definitions."'
        ),
    )
    p.add_argument(
        "--format", default="deep_dive",
        choices=["deep_dive", "brief", "critique", "debate"],
        help="Audio format style. (default: deep_dive)",
    )
    p.add_argument(
        "--length", default="default",
        choices=["short", "default", "long"],
        help="Audio length. (default: default)",
    )
    p.add_argument(
        "--only", default="",
        metavar="NAMES",
        help="Comma-separated list of PDF stems/names to process (e.g. 'Chapter01,Chapter02').",
    )
    p.add_argument(
        "--profile", default=None,
        metavar="NAME",
        help="notebooklm-py auth profile to use (e.g. 'work'). Default: active profile.",
    )
    p.add_argument(
        "--delay", type=int, default=30,
        metavar="SECONDS",
        help="Seconds to wait between notebooks to avoid rate limiting. (default: 30)",
    )
    p.add_argument(
        "--poll-interval", type=int, default=15,
        metavar="SECONDS",
        help="Seconds between generation status polls. (default: 15)",
    )
    p.add_argument(
        "--timeout", type=int, default=600,
        metavar="SECONDS",
        help="Max seconds to wait for one audio generation. (default: 600)",
    )
    p.add_argument(
        "--list", action="store_true",
        help="List discovered PDF files and exit (no processing).",
    )
    p.add_argument(
        "--dry-run", action="store_true",
        help="Print what would happen without making any API calls.",
    )
    p.add_argument(
        "--reset", action="store_true",
        help="Delete the progress state file and start fresh.",
    )
    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.reset:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
            print("✓ Progress state cleared.")
        else:
            print("Nothing to clear — no state file found.")
        sys.exit(0)

    asyncio.run(run(args))


if __name__ == "__main__":
    main()
