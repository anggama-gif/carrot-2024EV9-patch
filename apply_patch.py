#!/usr/bin/env python3
"""Modular dual-git-pull patcher for KIA EV9 (2024, MV) on CarrotPilot (carrot-wip).

v0.2 includes:
  1. Dual-Git-Pull UI hook ([패치 pull] button next to [git pull] in Carrot Web :7000)
     - Does NOT hold /data/openpilot repo_lock (background git fetch never blocks).
     - Preserves `prebuilt` for pure Python/web patches (no unnecessary C++ rebuild).
     - Displays actual error detail in toast on failure.
  2. Tanh Nonlinear Friction & Center Softening (latcontrol_torque.py)
     - Ported from Golgory/carrot-ioniq5n-patch (v7.9.3), tuned for EV9.
     - Pure Python default config (no C++ params_keys.h rebuild required).
  3. 2nd-Order Critically Damped S-Curve Curvature Filter (controlsd.py)
     - Ported from Golgory/carrot-ioniq5n-patch (v7.9.3), adapted to latest carrot-wip.
     - Active in lane mode >= 30 km/h with bumpless sync and clip-rate clamping.
"""
from __future__ import annotations

import argparse
import os
import py_compile
import re
import sys
from pathlib import Path

PATCH_VERSION = "v0.3.1"
PATCH_MARKER = "EV9_CARROT_PATCH"
DEFAULT_PATCH_URL = "https://github.com/anggama-gif/carrot-2024EV9-patch.git"

# ---------------------------------------------------------------------------
# User-tunable EV9 v0.2 Steering Defaults (pure Python, zero C++ rebuild)
# ---------------------------------------------------------------------------
# Tanh nonlinear friction scale (x0.01 m/s^2). 0 = OFF (stock), 25 = 0.25 m/s^2 (default).
EV9_TANH_FRICTION_SCALE = 25
# 2nd-order S-curve curvature filter mode. 0 = OFF (stock), 1 = normal (default), 2 = soft.
EV9_SCURVE_MODE = 1

# File extensions that do NOT require removing `prebuilt` marker / C++ rebuild
NO_PREBUILT_EXTS = {".py", ".js", ".html", ".css", ".md", ".txt", ".json"}

# ---------------------------------------------------------------------------
# 1. CarrotPilot Web UI "[패치 pull]" button + backend action
# ---------------------------------------------------------------------------
ACTIONS_ANCHOR = '  "git_pull",'
ACTIONS_ADD = (
    f'  "patch_git_pull",  # [{PATCH_MARKER}]\n'
    f'  "tailscale_status",  # [{PATCH_MARKER}_TS]\n'
    f'  "tailscale_toggle",  # [{PATCH_MARKER}_TS]'
)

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
      return

    if action == "tailscale_status":  # [{PATCH_MARKER}_TS_STATUS]
      svc = "/data/tailscale/tailscale_service.sh"
      if not os.path.exists(svc):
        jobs.finish(job, ok=True, result={{"ok": True, "state": "NOT_INSTALLED", "ipv4": "-", "host": "-", "vpn_off": False}})
        return
      rc_ts, out_ts = await jobs.capture_exec(["bash", svc, "status"], cwd="/data", timeout=10)
      raw = (out_ts or "").strip()
      jobs.append(job, raw + "\\n")
      state, ipv4, host = "OFF", "-", "-"
      for tok in raw.split():
        if tok.startswith("state="):
          state = tok.split("=", 1)[1]
        elif tok.startswith("ipv4="):
          ipv4 = tok.split("=", 1)[1]
        elif tok.startswith("host="):
          host = tok.split("=", 1)[1]
      vpn_off = os.path.exists("/data/tailscale/vpn_off")
      jobs.finish(job, ok=rc_ts == 0, result={{"ok": rc_ts == 0, "state": state, "ipv4": ipv4, "host": host, "vpn_off": vpn_off, "out": raw}})
      return

    if action == "tailscale_toggle":  # [{PATCH_MARKER}_TS_TOGGLE]
      svc = "/data/tailscale/tailscale_service.sh"
      if not os.path.exists(svc):
        jobs.finish(job, ok=False, result={{"ok": False, "error": "Tailscale 미설치 (/data/tailscale 없음)"}})
        return
      mode = str(body.get("mode") or "").strip().lower()
      via_vpn = bool(body.get("via_vpn"))
      if mode == "off" and via_vpn:
        msg = "VPN 접속 중에는 끌 수 없습니다 (같은 Wi-Fi에서 변경)"
        jobs.finish(job, ok=False, result={{"ok": False, "error": msg}}, error=msg)
        return
      if mode == "off":
        rc_ts = await jobs.stream_exec(job, ["bash", svc, "stop"], cwd="/data", timeout=20)
      elif mode == "on":
        if os.path.exists("/data/tailscale/vpn_off"):
          try:
            os.remove("/data/tailscale/vpn_off")
          except OSError:
            pass
        rc_ts = await jobs.stream_exec(job, ["bash", svc, "start"], cwd="/data", timeout=25)
      else:
        jobs.finish(job, ok=False, result={{"ok": False, "error": f"invalid mode: {{mode}}"}})
        return
      rc_st, out_st = await jobs.capture_exec(["bash", svc, "status"], cwd="/data", timeout=10)
      raw = (out_st or "").strip()
      jobs.append(job, raw + "\\n")
      state, ipv4 = "OFF", "-"
      for tok in raw.split():
        if tok.startswith("state="):
          state = tok.split("=", 1)[1]
        elif tok.startswith("ipv4="):
          ipv4 = tok.split("=", 1)[1]
      jobs.finish(job, ok=rc_ts == 0, result={{"ok": rc_ts == 0, "state": state, "ipv4": ipv4, "out": raw}})
      return'''

# Legacy v0.1 lock line so upgrades cleanly remove it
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

INDEX_TS_BTN_ANCHOR = '              <button id="btnGitResetRepo" class="btn btn--danger">reset repo</button>'
INDEX_TS_BTN_NEW = INDEX_TS_BTN_ANCHOR + """
              <button id="btnTailscaleToggle" class="btn" type="button" title="Tailscale VPN ON/OFF">
                <span id="tailscaleBtnText">VPN 확인 중...</span>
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
  function isTailnetHost() {{
    const h = (window.location.hostname || "").toLowerCase();
    if (h.endsWith(".ts.net")) return true;
    const m = h.match(/^100\.(\d+)\.(\d+)\.(\d+)$/);
    if (m) {{
      const b = Number(m[1]);
      return b >= 64 && b <= 127;
    }}
    return false;
  }}

  function toastMsg(msg) {{
    if (typeof window.showAppToast === "function") {{
      window.showAppToast(msg);
    }} else {{
      alert(msg);
    }}
  }}

  async function runToolJob(action, payload) {{
    const res = await fetch("/api/tools/start", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify(Object.assign({{ action }}, payload || {{}})),
    }});
    const data = await res.json();
    if (!data.ok || !data.job_id) throw new Error(data.error || action + " failed");
    for (let i = 0; i < 60; i++) {{
      await new Promise((r) => setTimeout(r, 500));
      const jr = await fetch(`/api/tools/job?id=${{encodeURIComponent(data.job_id)}}`, {{ cache: "no-store" }});
      const job = await jr.json();
      if (job.done) return job;
    }}
    throw new Error(action + " timeout");
  }}

  function renderTailscaleBtn(btn, lbl, state, ipv4) {{
    const running = state === "Running";
    btn.dataset.tsRunning = running ? "1" : "0";
    if (state === "NOT_INSTALLED") {{
      lbl.textContent = "VPN 미설치";
      btn.style.borderColor = "";
    }} else if (running) {{
      lbl.textContent = `VPN ON (${{ipv4 && ipv4 !== "-" ? ipv4 : "연결됨"}})`;
      btn.style.borderColor = "#22c55e";
    }} else {{
      lbl.textContent = "VPN OFF";
      btn.style.borderColor = "#ef4444";
    }}
  }}

  function initTailscaleBtn() {{
    const btn = document.getElementById("btnTailscaleToggle");
    const lbl = document.getElementById("tailscaleBtnText");
    if (!btn || !lbl || btn.dataset.tsBound) return;
    btn.dataset.tsBound = "1";

    const refresh = async () => {{
      try {{
        const job = await runToolJob("tailscale_status");
        const r = job.result || {{}};
        renderTailscaleBtn(btn, lbl, r.state || "OFF", r.ipv4 || "-");
      }} catch (_) {{
        lbl.textContent = "VPN 상태오류";
      }}
    }};
    refresh();

    btn.addEventListener("click", async () => {{
      if (btn.disabled) return;
      const isOn = btn.dataset.tsRunning === "1";
      const targetMode = isOn ? "off" : "on";
      const viaVpn = isTailnetHost();
      if (targetMode === "off" && viaVpn) {{
        toastMsg("VPN 접속 중에는 끌 수 없습니다 (같은 Wi-Fi에서 변경)");
        return;
      }}
      btn.disabled = true;
      lbl.textContent = targetMode === "on" ? "VPN 켜는 중..." : "VPN 끄는 중...";
      try {{
        const job = await runToolJob("tailscale_toggle", {{ mode: targetMode, via_vpn: viaVpn }});
        const r = job.result || {{}};
        if (job.status === "done" && r.ok) {{
          renderTailscaleBtn(btn, lbl, r.state || (targetMode === "on" ? "Running" : "OFF"), r.ipv4 || "-");
          toastMsg(targetMode === "on" ? `Tailscale ON (${{r.ipv4 || "-"}})` : "Tailscale OFF (재부팅 후 유지)");
        }} else {{
          toastMsg("VPN 전환 실패: " + (job.error || r.error || "로그 확인"));
          await refresh();
        }}
      }} catch (err) {{
        toastMsg("VPN 오류: " + (err?.message || err));
        await refresh();
      }} finally {{
        btn.disabled = false;
      }}
    }});
  }}

  const initAll = () => {{
    initPatchPull();
    initTailscaleBtn();
  }};
  if (document.readyState === "loading") {{
    document.addEventListener("DOMContentLoaded", initAll);
  }} else {{
    initAll();
  }}
}})();
"""


# ---------------------------------------------------------------------------
# 2. EV9 v0.2 Steering Module A: Tanh Nonlinear Friction (latcontrol_torque.py)
# ---------------------------------------------------------------------------
LATTORQUE_INIT_ANCHOR = "    self.friction_default = self.torque_params.friction"
LATTORQUE_INIT_ADD = f"    self._tanh_fric_scale = {EV9_TANH_FRICTION_SCALE * 0.01:.4f}  # [{PATCH_MARKER}_V02_TANH_INIT]"

LATTORQUE_PARAM_ANCHOR = "      self.lateralTorqueCustom = lateralTorqueCustom"
LATTORQUE_PARAM_ADD = f"""      self._tanh_fric_scale = max(0.0, min(1.0, {EV9_TANH_FRICTION_SCALE} * 0.01))  # [{PATCH_MARKER}_V02_TANH_PARAM]"""

LATTORQUE_FF_OLD = """        ff = self.torque_from_lateral_accel(LatControlInputs(gravity_adjusted_lateral_accel, roll_compensation, CS.vEgo, CS.aEgo), self.torque_params,
                                            friction_input, lateral_accel_deadzone, friction_compensation=True,
                                            gravity_adjusted=True)"""
LATTORQUE_FF_NEW = f"""        if getattr(self, "_tanh_fric_scale", 0.0) > 0.0:  # [{PATCH_MARKER}_V02_TANH_FF]
          ff = self.torque_from_lateral_accel(LatControlInputs(gravity_adjusted_lateral_accel, roll_compensation, CS.vEgo, CS.aEgo), self.torque_params,
                                              0.0, 0.0, friction_compensation=False,
                                              gravity_adjusted=True)
          _e = float(friction_input) if math.isfinite(friction_input) else 0.0
          _v = max(0.0, float(CS.vEgo)) if math.isfinite(CS.vEgo) else 0.0
          _spd_frac = min(1.0, _v / 8.33)
          _s_base = float(self._tanh_fric_scale)
          _s = max(min(_s_base, 0.06), _s_base * _spd_frac, 1e-3)
          _dz_floor = 0.008 + 0.022 * _spd_frac
          _dz = max(float(lateral_accel_deadzone), _dz_floor) if math.isfinite(lateral_accel_deadzone) else _dz_floor
          _em = abs(_e)
          _soft_gate = (_em * _em) / (_em * _em + _dz * _dz)
          ff += float(self.torque_params.friction) * math.tanh(_e / _s) * _soft_gate
          # Speed-gated straight-road center P-noise attenuation ONLY above 43 km/h (12..18 m/s ramp, max -35%).
          # Zero attenuation below 43 km/h so low-speed traffic-jam steering authority is 100% preserved.
          _hi_w = 0.0 if _v <= 12.0 else (1.0 if _v >= 18.0 else (_v - 12.0) / 6.0)
          if _hi_w > 0.0:
            _pe_gate = (_em * _em) / (_em * _em + 0.0016)
            pid_log.error = float(pid_log.error * (1.0 - _hi_w * 0.35 * (1.0 - _pe_gate)))
        else:
          ff = self.torque_from_lateral_accel(LatControlInputs(gravity_adjusted_lateral_accel, roll_compensation, CS.vEgo, CS.aEgo), self.torque_params,
                                              friction_input, lateral_accel_deadzone, friction_compensation=True,
                                              gravity_adjusted=True)"""


# ---------------------------------------------------------------------------
# 3. EV9 v0.2 Steering Module B: 2nd-Order S-Curve Curvature Filter (controlsd.py)
# ---------------------------------------------------------------------------
CONTROLSD_SCURVE_INIT_ANCHOR = "    self.carrot_controls = CarrotControls(self.CP)"
CONTROLSD_SCURVE_INIT_ADD = f"""    self._scurve_curv = 0.0  # [{PATCH_MARKER}_V02_SCURVE_INIT]
    self._scurve_curv_rate = 0.0
    self._scurve_mode = {EV9_SCURVE_MODE}
    self._scurve_prev_lanefull = None"""

CONTROLSD_SCURVE_FN_RE = re.compile(
    r"(    def smooth_value\(val, prev_val, tau\):\n"
    r"      alpha = 1 - np\.exp\(-DT_CTRL / tau\) if tau > 0 else 1\n"
    r"      return alpha \* val \+ \(1 - alpha\) \* prev_val\n\n)"
    r"(    if not CC\.latActive:\n"
    r"      new_desired_curvature = self\.curvature\n)"
    r"(    elif [^\n]*parallax[^\n]*:\n"
    r"      new_desired_curvature = parallax\.parallaxCurvature\n)"
    r"(    elif self\.is_vw_meb:)"
)

CONTROLSD_SCURVE_FN_BODY = f"""    # [{PATCH_MARKER}_V02_SCURVE_FN] 2nd-order critically damped (zeta=1.0, 0% overshoot) S-curve filter
    _sc_mode = getattr(self, "_scurve_mode", {EV9_SCURVE_MODE})
    if getattr(self, "_scurve_prev_lanefull", None) != self.lanefull_mode_enabled:
      self._scurve_curv = float(getattr(self, "desired_curvature", 0.0))
      self._scurve_curv_rate = 0.0
      self._scurve_prev_lanefull = self.lanefull_mode_enabled

    def smooth_scurve(target, prev_val, tau, mode):
      if mode <= 0:
        out = smooth_value(target, prev_val, tau)
        self._scurve_curv = float(out)
        self._scurve_curv_rate = 0.0
        return out
      min_tau = 0.05 if mode == 1 else 0.06
      eff_tau = max(float(tau), min_tau) if (math.isfinite(tau) and float(tau) < 10.0) else min_tau
      omega = (2.0 if mode == 1 else 1.5) / eff_tau
      if omega * DT_CTRL > 0.5:
        omega = 0.5 / DT_CTRL
      _fb_curv = float(prev_val) if math.isfinite(prev_val) else (
        float(self.curvature) if math.isfinite(getattr(self, "curvature", 0.0)) else 0.0
      )
      _cur_x = getattr(self, "_scurve_curv", math.nan)
      x = _cur_x if math.isfinite(_cur_x) else _fb_curv
      _cur_v = getattr(self, "_scurve_curv_rate", 0.0)
      v = _cur_v if math.isfinite(_cur_v) else 0.0
      t_val = float(target) if math.isfinite(target) else x
      a = omega * omega * (t_val - x) - 2.0 * omega * v
      v = v + a * DT_CTRL
      x = x + v * DT_CTRL
      self._scurve_curv = x
      self._scurve_curv_rate = v
      return x

"""

CONTROLSD_SCURVE_RESET_CURV = """      self._scurve_curv = float(self.curvature) if math.isfinite(self.curvature) else 0.0
      self._scurve_curv_rate = 0.0
"""
CONTROLSD_SCURVE_RESET_PARALLAX = """      self._scurve_curv = float(parallax.parallaxCurvature) if math.isfinite(parallax.parallaxCurvature) else 0.0
      self._scurve_curv_rate = 0.0
"""


def apply_scurve_fn(text: str) -> tuple[str, str]:
    check_str = f"[{PATCH_MARKER}_V02_SCURVE_FN]"
    if check_str in text:
        return text, "already"
    m = CONTROLSD_SCURVE_FN_RE.search(text)
    if not m:
        raise ValueError("pattern not found: controlsd smooth_value/parallax block")
    new_chunk = (
        m.group(1)
        + CONTROLSD_SCURVE_FN_BODY
        + m.group(2)
        + CONTROLSD_SCURVE_RESET_CURV
        + m.group(3)
        + CONTROLSD_SCURVE_RESET_PARALLAX
        + m.group(4)
    )
    return text[:m.start()] + new_chunk + text[m.end():], "applied"


def revert_scurve_fn(text: str) -> str:
    rev_re = re.compile(
        r"(    def smooth_value\(val, prev_val, tau\):\n"
        r"      alpha = 1 - np\.exp\(-DT_CTRL / tau\) if tau > 0 else 1\n"
        r"      return alpha \* val \+ \(1 - alpha\) \* prev_val\n\n)"
        + re.escape(CONTROLSD_SCURVE_FN_BODY)
        + r"(    if not CC\.latActive:\n"
        r"      new_desired_curvature = self\.curvature\n)"
        + re.escape(CONTROLSD_SCURVE_RESET_CURV)
        + r"(    elif [^\n]*parallax[^\n]*:\n"
        r"      new_desired_curvature = parallax\.parallaxCurvature\n)"
        + re.escape(CONTROLSD_SCURVE_RESET_PARALLAX)
        + r"(    elif self\.is_vw_meb:)"
    )
    return rev_re.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + m.group(4), text, count=1)

CONTROLSD_SCURVE_USE_OLD = """      if len(lat_plan.curvatures) == 0:
        new_desired_curvature = self.curvature
      else:
        curvature = get_lag_adjusted_curvature(self.CP, CS.vEgo, lat_plan.psis, lat_plan.curvatures, steer_actuator_delay + lat_smooth_seconds, lat_plan.distances)
        new_desired_curvature = smooth_value(curvature, self.desired_curvature, lat_smooth_seconds)
    else:
      target_curvature = model_v2.action.desiredCurvature
      laneless_tau = laneless_curvature_smooth_tau(CS.vEgo, target_curvature, self.desired_curvature)
      new_desired_curvature = smooth_value(target_curvature, self.desired_curvature, laneless_tau)

    self.desired_curvature, curvature_limited = clip_curvature(CS.vEgo, self.desired_curvature, new_desired_curvature, lp.roll)"""

CONTROLSD_SCURVE_USE_NEW = f"""      if len(lat_plan.curvatures) == 0:  # [{PATCH_MARKER}_V02_SCURVE_USE]
        new_desired_curvature = self.curvature
        self._scurve_curv = float(self.curvature) if math.isfinite(self.curvature) else 0.0
        self._scurve_curv_rate = 0.0
      else:
        curvature = get_lag_adjusted_curvature(self.CP, CS.vEgo, lat_plan.psis, lat_plan.curvatures, steer_actuator_delay + lat_smooth_seconds, lat_plan.distances)
        _sc_v_ok = math.isfinite(CS.vEgo) and float(CS.vEgo) >= 8.33
        _sc_m_ln = getattr(self, "_scurve_mode", {EV9_SCURVE_MODE}) if _sc_v_ok else 0
        new_desired_curvature = smooth_scurve(curvature, self.desired_curvature, lat_smooth_seconds, _sc_m_ln)
    else:
      target_curvature = model_v2.action.desiredCurvature
      laneless_tau = laneless_curvature_smooth_tau(CS.vEgo, target_curvature, self.desired_curvature)
      # Keep stock 1st-order smooth_value in laneless mode with NaN/tau guards & bumpless sync.
      _ll_t = float(target_curvature) if math.isfinite(target_curvature) else (
        float(self.desired_curvature) if math.isfinite(getattr(self, "desired_curvature", 0.0)) else 0.0
      )
      _ll_tau = float(laneless_tau) if (math.isfinite(laneless_tau) and float(laneless_tau) >= 0.0) else 0.10
      new_desired_curvature = smooth_scurve(_ll_t, self.desired_curvature, _ll_tau, 0)

    self.desired_curvature, curvature_limited = clip_curvature(CS.vEgo, self.desired_curvature, new_desired_curvature, lp.roll)
    if getattr(self, "_scurve_mode", 0) > 0 and math.isfinite(self.desired_curvature) and math.isfinite(new_desired_curvature):
      if abs(self.desired_curvature - new_desired_curvature) > 1e-9:
        if (new_desired_curvature > self.desired_curvature and getattr(self, "_scurve_curv_rate", 0.0) > 0.0) or (
            new_desired_curvature < self.desired_curvature and getattr(self, "_scurve_curv_rate", 0.0) < 0.0):
          self._scurve_curv_rate = 0.0
        self._scurve_curv = float(self.desired_curvature)"""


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
                ("index:btnTailscaleToggle", lambda t: replace_once(t, INDEX_TS_BTN_ANCHOR, INDEX_TS_BTN_NEW, 'id="btnTailscaleToggle"')),
                ("index:patch_pull.js", lambda t: replace_once(t, INDEX_SCRIPT_ANCHOR, INDEX_SCRIPT_NEW, '/js/patch_pull.js')),
            ],
        ),
    ]


def build_ev9_modular_plan(repo: Path) -> list[tuple[Path, list]]:
    return [
        (
            repo / "openpilot/selfdrive/controls/lib/latcontrol_torque.py",
            [
                ("lattorque:tanh_init", lambda t: insert_after(t, LATTORQUE_INIT_ANCHOR, LATTORQUE_INIT_ADD, f"[{PATCH_MARKER}_V02_TANH_INIT]")),
                ("lattorque:tanh_param", lambda t: insert_after(t, LATTORQUE_PARAM_ANCHOR, LATTORQUE_PARAM_ADD, f"[{PATCH_MARKER}_V02_TANH_PARAM]")),
                ("lattorque:tanh_ff", lambda t: replace_once(t, LATTORQUE_FF_OLD, LATTORQUE_FF_NEW, f"[{PATCH_MARKER}_V02_TANH_FF]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/controls/controlsd.py",
            [
                ("controlsd:scurve_init", lambda t: insert_after(t, CONTROLSD_SCURVE_INIT_ANCHOR, CONTROLSD_SCURVE_INIT_ADD, f"[{PATCH_MARKER}_V02_SCURVE_INIT]")),
                ("controlsd:scurve_fn", apply_scurve_fn),
                ("controlsd:scurve_use", lambda t: replace_once(t, CONTROLSD_SCURVE_USE_OLD, CONTROLSD_SCURVE_USE_NEW, f"[{PATCH_MARKER}_V02_SCURVE_USE]")),
            ],
        ),
    ]


def apply_all(repo: Path, ui_only: bool, check_only: bool) -> int:
    print(f"[EV9 CarrotPilot Patch {PATCH_VERSION}] repo={repo} ui_only={ui_only} check_only={check_only}")
    plan = build_ui_plan(repo)
    if not ui_only:
        plan.extend(build_ev9_modular_plan(repo))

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
            print("  [SKIP] prebuilt preserved (pure Python/web patch)")

    except Exception as exc:
        errors.append(str(exc))
        print(f"  [ERROR] {exc}", file=sys.stderr)
        if backups:
            print("  [ROLLBACK] restoring modified files...", file=sys.stderr)
            for p, content in backups.items():
                p.write_text(content, encoding="utf-8")

    return 1 if errors else 0


def revert_all(repo: Path) -> int:
    print(f"[EV9 CarrotPilot Patch {PATCH_VERSION}] reverting all EV9 patches on {repo}")
    reverts = [
        (
            repo / "openpilot/selfdrive/carrot/server/features/tools/actions.py",
            lambda t: (
                t.replace("\n" + ACTIONS_ADD, "")
                .replace(f'\n  "patch_git_pull",  # [{PATCH_MARKER}]', "")
            ),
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
                revert_replace(
                    revert_replace(t, INDEX_SCRIPT_NEW, INDEX_SCRIPT_ANCHOR)[0],
                    INDEX_TS_BTN_NEW, INDEX_TS_BTN_ANCHOR,
                )[0],
                INDEX_BTN_NEW, INDEX_BTN_ANCHOR,
            )[0],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/latcontrol_torque.py",
            lambda t: revert_replace(
                t.replace("\n" + LATTORQUE_PARAM_ADD, "").replace("\n" + LATTORQUE_INIT_ADD, ""),
                LATTORQUE_FF_NEW, LATTORQUE_FF_OLD,
            )[0],
        ),
        (
            repo / "openpilot/selfdrive/controls/controlsd.py",
            lambda t: revert_scurve_fn(
                revert_replace(
                    t.replace("\n" + CONTROLSD_SCURVE_INIT_ADD, ""),
                    CONTROLSD_SCURVE_USE_NEW, CONTROLSD_SCURVE_USE_OLD,
                )[0]
            ),
        ),
    ]
    for path, fn in reverts:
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
    parser.add_argument("--revert", action="store_true", help="Revert EV9 patches and UI hook")
    parser.add_argument("--ui-only", action="store_true", help="Only install/keep the [패치 pull] UI hook")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if args.revert:
        return revert_all(repo)
    return apply_all(repo, ui_only=args.ui_only, check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
