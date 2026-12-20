#!/usr/bin/env python3
"""Modular dual-git-pull patcher for KIA EV9 (2024, MV) on CarrotPilot (carrot-wip).

Structure:
  - Keeps /data/openpilot (ajouatom/openpilot carrot-wip) clean.
  - Adds [패치 pull] button next to [git pull] in Carrot Web (:7000).
  - Automatically re-applies EV9 patches after upstream [git pull].
  - Does NOT lock /data/openpilot repo_lock during patch_git_pull so background
    updater `git fetch` never blocks [패치 pull].
  - Only removes `prebuilt` when compiled/C++/schema files actually change.
  - Supports --check (dry-run anchor validation), --revert, and --ui-only.
  - Runs py_compile verification and rolls back automatically on error.
"""
from __future__ import annotations

import argparse
import os
import py_compile
import sys
from pathlib import Path

PATCH_VERSION = "v0.1.1"
PATCH_MARKER = "EV9_CARROT_PATCH"
DEFAULT_PATCH_URL = "https://github.com/anggama-gif/carrot-2024EV9-patch.git"

# File extensions that do NOT require removing `prebuilt` marker / C++ rebuild
NO_PREBUILT_EXTS = {".py", ".js", ".html", ".css", ".md", ".txt", ".json"}

# ---------------------------------------------------------------------------
# 1. CarrotPilot Web UI "[패치 pull]" button + backend action
# ---------------------------------------------------------------------------
ACTIONS_ANCHOR = '  "git_pull",'
ACTIONS_ADD = f'  "patch_git_pull",  # [{PATCH_MARKER}]'

DISPATCHER_AFTER_GITPULL_ANCHOR = (
    '      result = jobs.result_from_log(job, rc, update_summary=update_summary, '
    'summary_key="git_result_pull_done") if update_summary else jobs.result_from_log(job, rc)\n'
    '      jobs.finish(job, ok=rc == 0, result=result)\n'
    '      return'
)

DISPATCHER_AFTER_GITPULL_NEW = f'''      result = jobs.result_from_log(job, rc, update_summary=update_summary, summary_key="git_result_pull_done") if update_summary else jobs.result_from_log(job, rc)
      if rc == 0 and os.path.exists("/data/carrot_patch/apply_patch.py"):  # [{PATCH_MARKER}_HOOK]
        jobs.append(job, "\\n$ re-applying EV9 patch after git pull...\\n")
        rc_chk = await jobs.stream_exec(job, ["python3", "/data/carrot_patch/apply_patch.py", "--repo", repo_dir, "--check"], cwd=repo_dir, timeout=45)
        if rc_chk == 0:
          await jobs.stream_exec(job, ["python3", "/data/carrot_patch/apply_patch.py", "--repo", repo_dir], cwd=repo_dir, timeout=45)
        else:
          jobs.append(job, "\\n[WARN] full patch check failed on new upstream; keeping UI Patch Pull hook only.\\n")
          await jobs.stream_exec(job, ["python3", "/data/carrot_patch/apply_patch.py", "--repo", repo_dir, "--ui-only"], cwd=repo_dir, timeout=30)
      jobs.finish(job, ok=rc == 0, result=result)
      return

    if action == "patch_git_pull":  # [{PATCH_MARKER}_ACTION]
      patch_dir = os.environ.get("CARROT_PATCH_DIR", "/data/carrot_patch")
      patch_url = os.environ.get("CARROT_PATCH_URL", "{DEFAULT_PATCH_URL}")
      jobs.progress(job, message="patch git fetch", current=1, total=4)
      if not os.path.isdir(os.path.join(patch_dir, ".git")):
        jobs.append(job, f"$ git clone {{patch_url}} {{patch_dir}}\\n")
        rc1 = await jobs.stream_exec(job, ["git", "clone", patch_url, patch_dir], cwd="/data", timeout=120)
      else:
        jobs.append(job, f"$ git -C {{patch_dir}} fetch origin && reset --hard origin/main\\n")
        rc1 = await jobs.stream_exec(job, ["bash", "-lc", f"git -C {{patch_dir}} fetch origin && git -C {{patch_dir}} reset --hard origin/main"], cwd=patch_dir, timeout=120)
      if rc1 != 0:
        jobs.finish(job, ok=False, result=jobs.result_from_log(job, rc1))
        return
      jobs.progress(job, message="clean previous patch", current=2, total=4)
      jobs.append(job, f"\\n$ python3 {{patch_dir}}/apply_patch.py --repo {{repo_dir}} --revert\\n")
      await jobs.stream_exec(job, ["python3", os.path.join(patch_dir, "apply_patch.py"), "--repo", repo_dir, "--revert"], cwd=repo_dir, timeout=45)
      jobs.progress(job, message="apply patch check", current=3, total=4)
      jobs.append(job, f"\\n$ python3 {{patch_dir}}/apply_patch.py --repo {{repo_dir}} --check\\n")
      rc2 = await jobs.stream_exec(job, ["python3", os.path.join(patch_dir, "apply_patch.py"), "--repo", repo_dir, "--check"], cwd=repo_dir, timeout=60)
      if rc2 != 0:
        await jobs.stream_exec(job, ["python3", os.path.join(patch_dir, "apply_patch.py"), "--repo", repo_dir, "--ui-only"], cwd=repo_dir, timeout=30)
        jobs.finish(job, ok=False, result=jobs.result_from_log(job, rc2))
        return
      jobs.progress(job, message="apply patch", current=4, total=4)
      jobs.append(job, f"\\n$ python3 {{patch_dir}}/apply_patch.py --repo {{repo_dir}}\\n")
      rc3 = await jobs.stream_exec(job, ["python3", os.path.join(patch_dir, "apply_patch.py"), "--repo", repo_dir], cwd=repo_dir, timeout=60)
      jobs.finish(job, ok=rc3 == 0, result=jobs.result_from_log(job, rc3))
      return'''

# Legacy v0.1 lock line so --revert cleanly removes it when upgrading from v0.1 -> v0.1.1
DISPATCHER_LOCK_OLD = (
    '  return (action.startswith("git_") and action != "git_log") or action == "rebuild_all" or ('
)
DISPATCHER_LOCK_V01 = (
    '  return (action.startswith("git_") and action != "git_log") '
    f'or action in ("rebuild_all", "patch_git_pull") or (  # [{PATCH_MARKER}_LOCK]'
)

INDEX_BTN_ANCHOR = """              <button id="btnGitPull" class="btn git-pull-btn" type="button">
                <span>git pull</span>
                <span id="gitPullBadge" class="git-pull-btn__badge" hidden aria-label="pending commits">0</span>
              </button>"""

INDEX_BTN_NEW = INDEX_BTN_ANCHOR + """
              <button id="btnPatchGitPull" class="btn" type="button" title="EV9 별도 패치 Git Pull">
                <span>패치 pull</span>
              </button>"""

INDEX_SCRIPT_ANCHOR = "</body>"
INDEX_SCRIPT_NEW = '  <script src="/js/patch_pull.js" defer></script>\n</body>'

PATCH_PULL_JS = f"""// [{PATCH_MARKER}] Separate Patch Git Pull UI button handler ({PATCH_VERSION})
(function () {{
  function initPatchPull() {{
    const btn = document.getElementById("btnPatchGitPull");
    if (!btn || btn.dataset.patchBound) return;
    btn.dataset.patchBound = "1";
    btn.addEventListener("click", async () => {{
      if (btn.disabled) return;
      btn.disabled = true;
      const origText = btn.innerHTML;
      btn.innerHTML = "<span>패치 중...</span>";
      try {{
        const res = await fetch("/api/tools/start", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ action: "patch_git_pull" }}),
        }});
        const data = await res.json();
        if (!data.ok || !data.job_id) {{
          throw new Error(data.error || "patch_git_pull start failed");
        }}
        for (let i = 0; i < 180; i++) {{
          await new Promise((r) => setTimeout(r, 1000));
          const jr = await fetch(`/api/tools/job?id=${{encodeURIComponent(data.job_id)}}`, {{ cache: "no-store" }});
          const job = await jr.json();
          if (job.done) {{
            const ok = Boolean(job.status === "done" && (job.result ? job.result.ok : job.ok));
            const log = (job.log || "").trim();
            const errDetail = (job.error || (job.result && job.result.error) || log.split("\\n").slice(-2).join(" / ") || "").slice(0, 120);
            const msg = ok
              ? "EV9 패치 적용 완료! ({PATCH_VERSION})"
              : "EV9 패치 실패: " + (errDetail || "로그 확인 필요");
            if (typeof window.showAppToast === "function") {{
              window.showAppToast(msg);
            }} else {{
              alert(msg + (log ? "\\n\\n" + log.slice(-600) : ""));
            }}
            break;
          }}
        }}
      }} catch (err) {{
        alert("패치 pull 오류: " + (err?.message || err));
      }} finally {{
        btn.disabled = false;
        btn.innerHTML = origText;
      }}
    }});
  }}
  if (document.readyState === "loading") {{
    document.addEventListener("DOMContentLoaded", initPatchPull);
  }} else {{
    initPatchPull();
  }}
}})();
"""


# ---------------------------------------------------------------------------
# 2. EV9 Custom Logic / UI Patches (add modules here as we build them)
# ---------------------------------------------------------------------------
# Each entry: (relative_path, [(label, op_fn), ...])
EV9_MODULAR_PATCHES: list[tuple[str, list]] = []


# ---------------------------------------------------------------------------
# Patch helpers
# ---------------------------------------------------------------------------
def insert_after(text: str, anchor: str, addition: str, check_str: str) -> tuple[str, str]:
    if check_str in text:
        return text, "already"
    if anchor not in text:
        raise ValueError(f"anchor not found: {anchor[:60]!r}")
    return text.replace(anchor, anchor + "\n" + addition, 1), "applied"


def replace_once(text: str, old: str, new: str, check_str: str) -> tuple[str, str]:
    if check_str in text:
        return text, "already"
    if old not in text:
        raise ValueError(f"pattern not found: {old[:60]!r}")
    return text.replace(old, new, 1), "applied"


def remove_legacy_lock(text: str) -> tuple[str, str]:
    if DISPATCHER_LOCK_V01 in text:
        return text.replace(DISPATCHER_LOCK_V01, DISPATCHER_LOCK_OLD, 1), "removed_v01_lock"
    return text, "clean"


def revert_replace(text: str, new: str, old: str) -> tuple[str, str]:
    if new in text:
        return text.replace(new, old, 1), "reverted"
    return text, "clean"


def build_ui_plan(repo: Path) -> list[tuple[Path, list]]:
    return [
        (
            repo / "openpilot/selfdrive/carrot/server/features/tools/actions.py",
            [("actions:patch_git_pull", lambda t: insert_after(t, ACTIONS_ANCHOR, ACTIONS_ADD, '"patch_git_pull"'))],
        ),
        (
            repo / "openpilot/selfdrive/carrot/server/features/tools/dispatcher.py",
            [
                ("dispatcher:no_repo_lock", remove_legacy_lock),
                ("dispatcher:patch_git_pull", lambda t: replace_once(t, DISPATCHER_AFTER_GITPULL_ANCHOR, DISPATCHER_AFTER_GITPULL_NEW, f"[{PATCH_MARKER}_HOOK]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/carrot/web/index.html",
            [
                ("index:btnPatchGitPull", lambda t: replace_once(t, INDEX_BTN_ANCHOR, INDEX_BTN_NEW, 'id="btnPatchGitPull"')),
                ("index:patch_pull.js", lambda t: replace_once(t, INDEX_SCRIPT_ANCHOR, INDEX_SCRIPT_NEW, '/js/patch_pull.js')),
            ],
        ),
    ]


def apply_all(repo: Path, ui_only: bool, check_only: bool) -> int:
    print(f"[EV9 CarrotPilot Patch {PATCH_VERSION}] repo={repo} ui_only={ui_only} check_only={check_only}")
    plan = build_ui_plan(repo)
    if not ui_only:
        for rel_path, ops in EV9_MODULAR_PATCHES:
            plan.append((repo / rel_path, ops))

    backups: dict[Path, str] = {}
    changed_py: list[Path] = []
    needs_rebuild = False
    errors: list[str] = []

    try:
        for path, ops in plan:
            if not path.exists():
                raise FileNotFoundError(f"target missing: {path}")
            orig = path.read_text(encoding="utf-8")
            updated = orig
            for label, op in ops:
                updated, status = op(updated)
                print(f"  [{'CHECK' if check_only else 'APPLY'}] {label:28s} -> {status}")
            if not check_only and updated != orig:
                backups[path] = orig
                path.write_text(updated, encoding="utf-8")
                if path.suffix == ".py":
                    changed_py.append(path)
                if path.suffix.lower() not in NO_PREBUILT_EXTS:
                    needs_rebuild = True

        js_path = repo / "openpilot/selfdrive/carrot/web/js/patch_pull.js"
        if not check_only:
            js_path.parent.mkdir(parents=True, exist_ok=True)
            if not js_path.exists() or js_path.read_text(encoding="utf-8") != PATCH_PULL_JS:
                js_path.write_text(PATCH_PULL_JS, encoding="utf-8")
            print(f"  [APPLY] {'web:js/patch_pull.js':28s} -> written")
        else:
            print(f"  [CHECK] {'web:js/patch_pull.js':28s} -> ok")

        if not check_only and changed_py:
            for py_f in changed_py:
                py_compile.compile(str(py_f), doraise=True)
                print(f"  [VERIFY] py_compile ok -> {py_f.name}")

        prebuilt = repo / "prebuilt"
        if not check_only and needs_rebuild and prebuilt.exists():
            prebuilt.unlink()
            print("  [CLEAN] removed prebuilt marker (compiled files changed)")
        elif not check_only:
            print("  [SKIP] prebuilt preserved (web/Python-only patch)")

    except Exception as exc:
        errors.append(str(exc))
        print(f"  [ERROR] {exc}", file=sys.stderr)
        if backups:
            print("  [ROLLBACK] restoring modified files...", file=sys.stderr)
            for p, content in backups.items():
                p.write_text(content, encoding="utf-8")

    return 1 if errors else 0


def revert_all(repo: Path) -> int:
    print(f"[EV9 CarrotPilot Patch {PATCH_VERSION}] reverting UI hook on {repo}")
    ui_reverts = [
        (
            repo / "openpilot/selfdrive/carrot/server/features/tools/actions.py",
            lambda t: t.replace("\n" + ACTIONS_ADD, "") if ACTIONS_ADD in t else t,
        ),
        (
            repo / "openpilot/selfdrive/carrot/server/features/tools/dispatcher.py",
            lambda t: revert_replace(
                revert_replace(t, DISPATCHER_AFTER_GITPULL_NEW, DISPATCHER_AFTER_GITPULL_ANCHOR)[0],
                DISPATCHER_LOCK_V01, DISPATCHER_LOCK_OLD,
            )[0],
        ),
        (
            repo / "openpilot/selfdrive/carrot/web/index.html",
            lambda t: revert_replace(
                revert_replace(t, INDEX_SCRIPT_NEW, INDEX_SCRIPT_ANCHOR)[0],
                INDEX_BTN_NEW, INDEX_BTN_ANCHOR,
            )[0],
        ),
    ]
    for path, fn in ui_reverts:
        if path.exists():
            orig = path.read_text(encoding="utf-8")
            updated = fn(orig)
            if updated != orig:
                path.write_text(updated, encoding="utf-8")
                print(f"  [REVERT] {path.name} -> reverted")
            else:
                print(f"  [REVERT] {path.name} -> clean")
    js_path = repo / "openpilot/selfdrive/carrot/web/js/patch_pull.js"
    if js_path.exists():
        js_path.unlink()
        print("  [REVERT] patch_pull.js -> removed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="KIA EV9 (MV) CarrotPilot modular patcher")
    parser.add_argument("--repo", default="/data/openpilot", help="Path to openpilot repo")
    parser.add_argument("--check", action="store_true", help="Validate anchors without modifying files")
    parser.add_argument("--revert", action="store_true", help="Revert EV9 patch UI hook")
    parser.add_argument("--ui-only", action="store_true", help="Only install/keep the [패치 pull] UI hook")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if args.revert:
        return revert_all(repo)
    return apply_all(repo, ui_only=args.ui_only, check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
