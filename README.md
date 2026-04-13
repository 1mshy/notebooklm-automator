# NotebookLM Podcast Automator

Automatically generates audio podcasts from your lecture slide PDFs using Google NotebookLM — no manual clicking required.

## How it works

For every `.pdf` in your slides folder the script will:
1. Create a new NotebookLM notebook named after the file
2. Upload the PDF as its source
3. Trigger an Audio Overview (podcast) generation
4. Download the finished MP3 to your output folder
5. Save progress so it can resume safely across multiple days

---

## One-time Setup

### 1. Install dependencies

```bash
pip install "notebooklm-py[browser]"
playwright install chromium
```

### 2. Authenticate

```bash
# For your personal AI Pro account (opens browser for Google login)
notebooklm login

# For your separate work/enterprise account
notebooklm login --profile work
```

Your credentials are saved locally in `~/.notebooklm/`. You only need to do this once (or when your session expires).

---

## Usage

### Basic — process all PDFs in `./slides`, save to `./podcasts`

```bash
python automator.py
```

### Custom folders

```bash
python automator.py --slides ./lecture_slides --output ./audio_podcasts
```

### Add custom instructions for the AI hosts

```bash
python automator.py \
  --instructions "Explain this as if I am preparing for a final exam. Emphasise core definitions, important theorems, and practical applications."
```

### Process only specific chapters

```bash
python automator.py --only "Chapter01,Chapter04,Chapter09"
```

### Use your work enterprise account

```bash
python automator.py --profile work
```

### See all options

```bash
python automator.py --help
```

---

## All Options

| Flag | Default | Description |
|------|---------|-------------|
| `--slides DIR` | `./slides` | Folder containing your lecture PDFs |
| `--output DIR` | `./podcasts` | Folder where MP3s are saved |
| `--instructions TEXT` | *(none)* | Custom prompt for the AI podcast hosts |
| `--format` | `deep_dive` | Audio style: `deep_dive`, `brief`, `critique`, `debate` |
| `--length` | `default` | Duration: `short`, `default`, `long` |
| `--only NAMES` | *(all)* | Comma-separated PDF stems to process |
| `--profile NAME` | *(default)* | Auth profile (e.g. `work` for enterprise) |
| `--delay SECONDS` | `30` | Wait time between notebooks (rate limiting) |
| `--poll-interval SECONDS` | `15` | How often to check generation status |
| `--timeout SECONDS` | `600` | Max wait per podcast generation |
| `--list` | — | List found PDFs and exit |
| `--dry-run` | — | Show what would happen, no API calls |
| `--reset` | — | Clear progress and start fresh |

---

## Resuming After Hitting Daily Limits

Progress is saved in `.automator_state.json`. Simply re-run the same command the next day — already-completed chapters are automatically skipped.

```bash
# Next day, just run it again
python automator.py
```

To start completely fresh:

```bash
python automator.py --reset
```

---

## Tips for Better Podcasts

- **Slide-heavy PDFs** (lots of images, diagrams): Add `--instructions` to guide the hosts, e.g. *"Focus on the conceptual explanations shown in the diagrams."*
- **Math-heavy courses**: Try `--instructions "Walk through each proof step by step and explain the intuition behind it."`
- **Exam prep**: `--instructions "This is for exam revision. Focus on definitions, key formulas, and common exam question patterns."`
- **Pacing**: Use `--length long` for complex topics, `--length short` for quick reviews.
- **Two-host debate style**: `--format debate` works well for controversial or multi-perspective topics.

---

## Expected Folder Structure

```
notebooklm-automator/
├── automator.py
├── slides/               ← put your PDFs here
│   ├── Chapter01.pdf
│   ├── Chapter02.pdf
│   └── ...
└── podcasts/             ← generated MP3s appear here
    ├── Chapter01.mp3
    ├── Chapter02.mp3
    └── ...
```

---

## Troubleshooting

**`RPCError` / auth failure**
```bash
notebooklm login         # re-authenticate
notebooklm auth check --test
```

**Generation timed out**
Increase the timeout: `--timeout 900` (15 minutes). NotebookLM can be slow under load.

**Rate limited** (daily cap reached)
Stop the script, wait until the next day, and re-run — progress is preserved.

**`playwright install chromium` fails**
See the [troubleshooting guide](https://github.com/teng-lin/notebooklm-py/blob/main/docs/troubleshooting.md).
