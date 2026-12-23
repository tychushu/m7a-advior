"""Register this extension's user-local macOS Native Messaging host."""
import argparse
import base64
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "local.geminiforge.starrail"
KEY = json.loads((ROOT/"extension/manifest.json").read_text())["key"]
ID = hashlib.sha256(base64.b64decode(KEY)).hexdigest()[:32].translate(
    str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
ORIGIN = f"chrome-extension://{ID}/"
BROWSERS = {"edge": "Microsoft Edge", "chrome": "Google/Chrome",
            "testing": "Google/Chrome for Testing", "chromium": "Chromium"}


HOME = Path.home()/"Library/Application Support/GeminiForge-SR"
LIVE = HOME/"runtime"/"adapter"
BROWSERS["dedicated"] = "GeminiForge-SR/profile"


def deploy():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    if HOME.is_symlink() or HOME.stat().st_mode & 0o077:
        raise SystemExit("Private deployment directory required")
    files = ["AGENTS.md","agent_workflow.md","play_journal.md","strategy_memory.md",
             "AGENT_PLAYBOOK.md","差分宇宙_速查.md","cloud_drive.py","cw_lookup.py",
             "cw_play.py","starrail_batch.py","dc_input.py","sr_heap_guard.py"]
    files += ["knowledge/"+x for x in ["rules.md","official_config.json","memories.yaml",
              "affixes.yaml","companions.yaml","traits.yaml","consumables.yaml"]]
    pairs = [(ROOT.parent/p, LIVE.parent/p) for p in files]
    pairs += [(ROOT/p, LIVE/p) for p in ("bridge.py","host.sh","install.py","LICENSE")]
    pairs += [(ROOT/"extension"/p, LIVE/"extension"/p) for p in (
        "manifest.json","sr-worker.js","advice.js","background.js","content.js","page.js","popup.js","popup.html",
        "prompt.txt","advisor.txt","advisor_knowledge.md","icons/icon16.png","icons/icon48.png","icons/icon128.png")]
    for src, dst in pairs:
        if src.is_symlink() or not src.is_file() or dst.resolve()!=dst:
            raise SystemExit(f"Check deployment path {dst}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as tmp:
            tmp.write(src.read_bytes())
        os.chmod(tmp.name,0o700 if src.name=="host.sh" else 0o600)
        os.replace(tmp.name,dst)
    print("extension",LIVE/"extension")


def register(browser, remove=False):
    directory = Path.home()/"Library/Application Support"/BROWSERS[browser]/"NativeMessagingHosts"
    target = directory/(NAME+".json")
    spec = dict(name=NAME, description="GeminiForge SR local bridge",
                path=str(LIVE/"host.sh"), type="stdio", allowed_origins=[ORIGIN])
    if target.is_symlink() or (target.exists() and json.loads(target.read_text()) != spec):
        raise SystemExit(f"Conflicting registration: {target}")
    if remove:
        target.unlink(missing_ok=True)
    elif not target.exists():
        directory.mkdir(parents=True, exist_ok=True)
        with target.open("x") as f:
            json.dump(spec, f, indent=2)
    print("removed" if remove else "registered", target, ID)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", choices=BROWSERS)
    parser.add_argument("--remove", action="store_true")
    opts = parser.parse_args()
    os.umask(0o077)
    if not opts.remove:
        deploy()
    register(opts.browser, opts.remove)
