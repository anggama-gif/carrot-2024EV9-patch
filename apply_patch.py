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

PATCH_VERSION = "v0.5.2.5.3"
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
            if (ok) {{
              const uiLang = (typeof window.LANG !== "undefined" && window.UI_STRINGS && window.UI_STRINGS[window.LANG]) ? window.UI_STRINGS[window.LANG] : null;
              const rebootPrompt = (uiLang && uiLang.confirm_reboot) || "지금 재부팅할까요?";
              const rebootTitle = (uiLang && uiLang.reboot) || "재부팅";
              const doReboot = (typeof window.appConfirm === "function")
                ? await window.appConfirm(rebootPrompt, {{ title: rebootTitle }})
                : window.confirm(rebootPrompt);
              if (doReboot) {{
                if (typeof window.runTool === "function") {{
                  await window.runTool("reboot");
                }} else {{
                  await fetch("/api/tools/start", {{
                    method: "POST",
                    headers: {{ "Content-Type": "application/json" }},
                    body: JSON.stringify({{ action: "reboot" }}),
                  }});
                }}
              }}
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
    const m = h.match(/^100\\.(\\d+)\\.(\\d+)\\.(\\d+)$/);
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
    r"(    elif (?:[^\n]*parallax|use_px_steering)[^\n]*:\n"
    r"      new_desired_curvature = [^\n]*parallax[^\n]*\n)"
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
        + r"(    elif (?:[^\n]*parallax|use_px_steering)[^\n]*:\n"
        r"      new_desired_curvature = [^\n]*parallax[^\n]*\n)"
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
# ---------------------------------------------------------------------------
# 4. EV9 v0.4.1 UI Module A: KovaPilot-Style DM Status Icon (driver_state.py)
#    Pure visual upgrade: green/orange awareness color feedback, pitch+10 deg /
#    natural yaw pose bias, and 0.1s smooth fade. Standard DM safety timers,
#    lockout, and warning sounds remain completely untouched.
# ---------------------------------------------------------------------------
ARV_HIDE_DM_OLD = "    self._driver_state_renderer.draw_onroad(self.rect, alert_to_render is not None)"
ARV_HIDE_DM_NEW = f"    pass  # [{PATCH_MARKER}_V04_HIDE_DM_ICON] DM icon hidden; background DM safety monitoring preserved"

DM_AWARENESS_OLD = "  AWARENESS_UNFULL_PERCENT = 100.0"
DM_AWARENESS_NEW = f"  AWARENESS_UNFULL_PERCENT = 95.0  # [{PATCH_MARKER}_V041_DM_KOVA_AWARE]"

DM_FILTERS_OLD = """    self._fade_filter = FirstOrderFilter(0.0, 0.05, 1 / gui_app.target_fps)
    self._color_fade_filter = FirstOrderFilter(1.0, 0.05, 1 / gui_app.target_fps) # 1.0 = full green, 0.0 = full orange"""
DM_FILTERS_NEW = f"""    self._fade_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)  # [{PATCH_MARKER}_V041_DM_KOVA_FILTER]
    self._color_fade_filter = FirstOrderFilter(1.0, 0.1, 1 / gui_app.target_fps)  # 1.0 = full green, 0.0 = full orange"""

DM_CONE_OLD = """      if not self._lines:
        rl.draw_texture_pro(
          self._dm_cone,
          source_rect,
          dest_rect,
          rl.Vector2(dest_rect.width / 2, dest_rect.height / 2),
          self._rotation_filter.x - 90,
          rl.Color(255, 255, 255, int(255 * self._fade_filter.x * (1 - self._looking_center_filter.x))),
        )

        rl.draw_texture_ex(
          self._dm_center,
          (int(self._rect.x + (self._rect.width - self._dm_center.width) / 2),
           int(self._rect.y + (self._rect.height - self._dm_center.height) / 2)),
          0,
          1.0,
          rl.Color(255, 255, 255, int(255 * self._fade_filter.x * self._looking_center_filter.x)),
        )"""
DM_CONE_NEW = f"""      if not self._lines:  # [{PATCH_MARKER}_V041_DM_KOVA_CONE]
        _g = self._color_fade_filter.update(0.0 if self._awareness_unfull else 1.0)
        _cr = int(255 * (1.0 - _g) + 0 * _g)
        _cg = int(115 * (1.0 - _g) + 255 * _g)
        _cb = int(0 * (1.0 - _g) + 64 * _g)
        rl.draw_texture_pro(
          self._dm_cone,
          source_rect,
          dest_rect,
          rl.Vector2(dest_rect.width / 2, dest_rect.height / 2),
          self._rotation_filter.x - 90,
          rl.Color(_cr, _cg, _cb, int(255 * self._fade_filter.x)),
        )"""

DM_POSE_OLD = """    self._face_pitch = dm_state.visionPolicyState.pose.pitch + math.radians(6) # calib or DM pose is not accurate, add a fake upward pitch to bias forward
    self._face_yaw = -dm_state.visionPolicyState.pose.yaw # undo sign flip in face_orientation_from_model to match UI convention"""
DM_POSE_NEW = f"""    self._face_pitch = dm_state.visionPolicyState.pose.pitch + math.radians(10)  # [{PATCH_MARKER}_V041_DM_KOVA_POSE]
    self._face_yaw = (dm_state.visionPolicyState.pose.yaw - 0.075) * (1 if self._is_rhd else -1)"""

DM_ROT_OLD = "    rotation = math.degrees(math.atan2(pitch, yaw))"
DM_ROT_NEW = f"    rotation = math.degrees(math.atan2(pitch * 2, yaw))  # [{PATCH_MARKER}_V041_DM_KOVA_ROT] reduce yaw sensitivity"


# ---------------------------------------------------------------------------
# 5. EV9 v0.4 UI Module B: KovaPilot-Style Steering Wheel Icon (hud_renderer.py)
#    Fixed 52x52 stock wheel.png, no CarrotMan cap / no torque 1.5x zoom,
#    green (0,255,64) iff actually steering (excl. preEnabled), orange (255,115,0)
#    on steerRequired, white/dimmed otherwise, 0.1s smooth transitions.
# ---------------------------------------------------------------------------
HUD_WHEEL_INIT_ANCHOR = "    self._wheel_y_filter = FirstOrderFilter(0, 0.1, 1 / gui_app.target_fps)"
HUD_WHEEL_INIT_ADD = f"""    self._txt_kova_wheel: rl.Texture = gui_app.texture('icons_mici/wheel.png', 52, 52)  # [{PATCH_MARKER}_V04_KOVA_WHEEL_INIT]
    self._kova_wheel_steers_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)
    self._kova_wheel_critical_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)
    self._kova_wheel_engaged_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)
    self._kova_wheel_angle_filter = FirstOrderFilter(0.0, 0.1, 1 / gui_app.target_fps)"""

HUD_WHEEL_ICON_OLD = """  def _draw_steering_wheel_icon(self, wheel_txt, pos_x: int, pos_y: int) -> None:
    rotation = -ui_state.sm['carState'].steeringAngleDeg

    torque_val = abs(self._torque_filter.x)
    # 토크가 0.5 넘어가면 휠 아이콘을 서서히 1.5배까지 키우기
    scale = float(np.interp(torque_val, [0.5, 1.0], [1.0, 1.5]))
    scaled_width = wheel_txt.width * scale
    scaled_height = wheel_txt.height * scale

    turn_intent_margin = 25 * scale
    self._turn_intent.render(rl.Rectangle(
      pos_x - scaled_width / 2 - turn_intent_margin,
      pos_y - scaled_height / 2 - turn_intent_margin,
      scaled_width + turn_intent_margin * 2,
      scaled_height + turn_intent_margin * 2,
    ))

    src_rect = rl.Rectangle(0, 0, wheel_txt.width, wheel_txt.height)
    dest_rect = rl.Rectangle(pos_x, pos_y, scaled_width, scaled_height)
    origin = (scaled_width / 2, scaled_height / 2)

    if ui_state.lat_active:
      # 토크 정도에 따라 녹색 -> 주황색 블렌딩
      green_color = rl.Color(0, 255, 0, int(self._wheel_alpha_filter.x))
      orange_color = rl.Color(255, 115, 0, int(self._wheel_alpha_filter.x))
      blend_factor = float(np.clip((torque_val - 0.75) * 4.0, 0.0, 1.0))
      wheel_color = blend_colors(green_color, orange_color, blend_factor)
    else:
      wheel_color = rl.Color(230, 230, 230, int(self._wheel_alpha_filter.x))

    rl.draw_texture_pro(wheel_txt, src_rect, dest_rect, origin, rotation, wheel_color)
    # 당근맨은 틴팅 없이 덧대서 그리기
    rl.draw_texture_pro(self._txt_wheel_cap, src_rect, dest_rect, origin, rotation, rl.WHITE)

    if self._show_wheel_critical:
      EXCLAMATION_POINT_SPACING = 10
      exclamation_pos_x = pos_x - self._txt_exclamation_point.width / 2 + wheel_txt.width / 2 + EXCLAMATION_POINT_SPACING
      exclamation_pos_y = pos_y - self._txt_exclamation_point.height / 2
      rl.draw_texture_ex(self._txt_exclamation_point, rl.Vector2(exclamation_pos_x, exclamation_pos_y), 0.0, 1.0, rl.WHITE)
    # 속도패널 디버깅 모드거나 레인모드일 때 차선 이미지 추가
    elif self._debug_speed_panel or bool(ui_state.sm['controlsState'].activeLaneLine):
      LANE_TOP_OFFSET = 3
      lane_pos_x = pos_x - self._txt_wheel_lane.width / 2
      lane_pos_y = pos_y - self._txt_wheel_lane.height / 2 - LANE_TOP_OFFSET
      rl.draw_texture_ex(self._txt_wheel_lane, rl.Vector2(lane_pos_x, lane_pos_y), 0.0, 1.0, wheel_color)"""

HUD_WHEEL_ICON_NEW = f"""  def _draw_steering_wheel_icon(self, wheel_txt, pos_x: int, pos_y: int) -> None:  # [{PATCH_MARKER}_V04_KOVA_WHEEL_DRAW]
    sm = ui_state.sm
    has_cc = ui_state.started and sm.recv_frame['carControl'] > ui_state.started_frame
    has_cs = ui_state.started and sm.recv_frame['carState'] > ui_state.started_frame
    steers = bool(has_cc and sm['carControl'].latActive and
                  sm['selfdriveState'].state != log.SelfdriveState.OpenpilotState.preEnabled)
    steers_w = self._kova_wheel_steers_filter.update(1.0 if steers else 0.0)
    crit_w = self._kova_wheel_critical_filter.update(1.0 if self._show_wheel_critical else 0.0)
    engaged_w = self._kova_wheel_engaged_filter.update(1.0 if ui_state.status == UIStatus.ENGAGED else 0.0)
    angle_w = self._kova_wheel_angle_filter.update(1.0 if has_cs else 0.0)

    wheel_white = rl.Color(255, 255, 255, 255)
    wheel_green = rl.Color(0, 255, 64, 255)
    wheel_orange = rl.Color(255, 115, 0, 255)
    # KovaPilot priority: ENGAGED => green(steering) > orange(steerRequired) > white
    #                     OVERRIDE/DISENGAGED => orange(steerRequired) > green(steering) > white
    col_others = blend_colors(blend_colors(wheel_white, wheel_green, steers_w), wheel_orange, crit_w)
    col_engaged = blend_colors(blend_colors(wheel_white, wheel_orange, crit_w), wheel_green, steers_w)
    wheel_color = blend_colors(col_others, col_engaged, engaged_w)

    active_vis = max(engaged_w, steers_w, crit_w)
    alpha = int(255 * (0.35 + 0.65 * active_vis))
    wheel_color = rl.Color(wheel_color.r, wheel_color.g, wheel_color.b, alpha)

    kova_txt = self._txt_kova_wheel
    rotation = -sm['carState'].steeringAngleDeg * angle_w
    src_rect = rl.Rectangle(0, 0, kova_txt.width, kova_txt.height)
    dest_rect = rl.Rectangle(pos_x, pos_y, kova_txt.width, kova_txt.height)
    origin = rl.Vector2(kova_txt.width / 2, kova_txt.height / 2)
    rl.draw_texture_pro(kova_txt, src_rect, dest_rect, origin, rotation, wheel_color)"""


# ---------------------------------------------------------------------------
# 6. EV9 v0.4.2 UI Module C: Remove Bottom Speed Curved Swoosh (hud_renderer.py)
#    Hides images/speed_bg.png white curve & oval border while keeping numbers.
# ---------------------------------------------------------------------------
HUD_SPEED_BG_OLD = "    rl.draw_texture(bg, panel_x, panel_y, rl.WHITE)"
HUD_SPEED_BG_NEW = f"    pass  # [{PATCH_MARKER}_V042_HIDE_SPEED_BG] speed_bg.png white curve removed"
HUD_GAP_OLD = """    draw_text_ui_style(gap_text, gap_center_x, gap_center_y, gap_font, rl.WHITE, font=self._font_display, border_width=1.0, shadow_offset=3.0, align="center", y_offset=0.0)"""
HUD_GAP_NEW = f"    pass  # [{PATCH_MARKER}_V042_HIDE_GAP] cruise gap number removed"

# ---------------------------------------------------------------------------
# 7. EV9 v0.4.3 UI Module D: Remove Green-Bordered Gear Box (hud_renderer.py)
#    Hides the P/D/R/N gear box on the bottom-right of the speed panel.
# ---------------------------------------------------------------------------
HUD_GEAR_BOX_OLD = """    # Fill (dark) + border (green)
    rl.draw_rectangle_rounded(rl.Rectangle(box_x, box_y, box_w, box_h), 0.2, 8, rl.Color(0, 0, 0, 120))
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(box_x, box_y, box_w, box_h), 0.2, 8, 3, rl.Color(0, 255, 0, 230))

    gear_font = 44
    gear_size = measure_text_cached(self._font_display, gear, gear_font)
    rl.draw_text_ex(
      self._font_display,
      gear,
      rl.Vector2(box_x + (box_w - gear_size.x) * 0.5, box_y + (box_h - gear_size.y) * 0.5),
      gear_font,
      0,
      rl.WHITE,
    )"""
HUD_GEAR_BOX_NEW = f"    pass  # [{PATCH_MARKER}_V043_HIDE_GEAR_BOX] green gear box removed"

# ---------------------------------------------------------------------------
# 8. EV9 v0.4.4 UI Module E: Remove Driving Mode Label (hud_renderer.py)
#    Hides '고속'/'안전'/'일반' above current speed; keeps vNAVI intact.
# ---------------------------------------------------------------------------
HUD_MODE_TEXT_OLD = """    if mode_text:
      mode_font = 21 if len(mode_text) > 4 else 25
      mode_size = measure_text_cached(self._font_display, mode_text, mode_font)

      mode_x = panel_x + 5
      mode_y = int(panel_y + panel_h * 0.05 - mode_size.y * 0.5 - 15)

      draw_text_ui_style(mode_text, mode_x, mode_y, mode_font, mode_color, font=self._font_display, border_width=1.0, shadow_offset=3.0, align="left_top", y_offset=0.0)"""
HUD_MODE_TEXT_NEW = f"    pass  # [{PATCH_MARKER}_V044_HIDE_MODE_TEXT] driving mode label removed"

# ---------------------------------------------------------------------------
# 9. EV9 v0.4.5 UI Module F: Remove eco/bump Decel Badges (hud_renderer.py)
#    Hides ov.active override badges (eco/bump/vturn); keeps vNAVI intact.
# ---------------------------------------------------------------------------
HUD_DECEL_BADGE_OLD = "      if ov.active and not ov_is_curve:"
HUD_DECEL_BADGE_NEW = f"      if False:  # [{PATCH_MARKER}_V045_HIDE_DECEL_BADGE] eco/bump decel badge removed"

# ---------------------------------------------------------------------------
# 9b. EV9 v0.5.0.7 UI Module F2: KovaPilot-Aligned Minimal Onroad Cleanup
#     Removes 5 non-Kova overlays while keeping core safety/navigation UI intact:
#       1) vturn (orange) / curve & ramp (lavender) slot below traffic light
#       2) center 96pt green set_speed change fly-in animation
#       3) center-right FORK / MERGE junction badge
#       4) top-center 2-line ATC/blinker indicator box
#       5) screen-edge vertical BSD bars + "BSD" text & VISION card (3D BSD barrier & AlertRenderer kept)
# ---------------------------------------------------------------------------
HUD_CURVE_BADGE_OLD = "      if curve_slot is not None:"
HUD_CURVE_BADGE_NEW = f"      if False:  # [{PATCH_MARKER}_V0507_HIDE_CURVE_BADGE] vturn/curve/ramp badge removed"

HUD_SPEED_ANIM_OLD = "    self._draw_cruise_speed_animation(rect)"
HUD_SPEED_ANIM_NEW = f"    pass  # [{PATCH_MARKER}_V0507_HIDE_SPEED_ANIM] center 96pt set_speed animation removed"

HUD_JUNCTION_BADGE_OLD = "      if junction_badge:"
HUD_JUNCTION_BADGE_NEW = f"      if False:  # [{PATCH_MARKER}_V0507_HIDE_JUNCTION_BADGE] FORK/MERGE junction badge removed"

HUD_INDICATOR_BADGE_OLD = """    from openpilot.common.indicator_display import draw as draw_indicator
    badge_width = min(500, rect.width * .62)
    draw_indicator(rect.x + (rect.width-badge_width)/2, rect.y+rect.height*.16,
                   badge_width, self._font_display, 26 if rect.width > 1200 else 19)"""
HUD_INDICATOR_BADGE_NEW = f"    pass  # [{PATCH_MARKER}_V0507_HIDE_INDICATOR_BADGE] top-center ATC/blinker 2-line badge removed"

ARV_HIDE_VISION_BSD_OLD = "      self._vision_renderer.render(self._content_rect)"
ARV_HIDE_VISION_BSD_NEW = f"      pass  # [{PATCH_MARKER}_V0507_HIDE_VISION_BSD] edge BSD bars/text & VISION card hidden (3D BSD barrier & AlertRenderer preserved)"

# ---------------------------------------------------------------------------
# 10. EV9 v0.4.6 UI Module G: Fix Alert 2-Line Overlap + Shorten Long Titles
#     (alert_renderer.py only; pure display tweak, no event/sound/timer change)
# ---------------------------------------------------------------------------
ALERT_LH_OLD = """    self._alert_text1_label = UnifiedLabel(text="", font_size=ALERT_FONT_BIG, font_weight=FontWeight.DISPLAY, line_height=0.86,
                                           letter_spacing=-0.02)
    self._alert_text2_label = UnifiedLabel(text="", font_size=ALERT_FONT_SMALL, font_weight=FontWeight.ROMAN, line_height=0.86,
                                           letter_spacing=0.025)"""
ALERT_LH_NEW = f"""    self._alert_text1_label = UnifiedLabel(text="", font_size=ALERT_FONT_BIG, font_weight=FontWeight.DISPLAY, line_height=1.12,  # [{PATCH_MARKER}_V046_ALERT_LH]
                                           letter_spacing=-0.02)
    self._alert_text2_label = UnifiedLabel(text="", font_size=ALERT_FONT_SMALL, font_weight=FontWeight.ROMAN, line_height=1.12,
                                           letter_spacing=0.025)"""

ALERT_TEXT1_OLD = "    alert_text1 = alert.text1.lower().replace('calibrating: ', 'calibrating:\\n')"
ALERT_TEXT1_NEW = f"""    alert_text1 = alert.text1.lower().replace('calibrating: ', 'calibrating:\\n')  # [{PATCH_MARKER}_V046_ALERT_SHORT]
    for _long, _short in (
      ('좌측 차선이 안전한지 확인하세요', '좌측 차선 확인'),
      ('우측 차선이 안전한지 확인하세요', '우측 차선 확인'),
      ('핸들을 잡아주세요 :', '핸들을 잡아주세요'),
      ('핸들을 잡아주세요:', '핸들을 잡아주세요'),
    ):
      alert_text1 = alert_text1.replace(_long, _short)"""

ALERT_GAP_OLD = "      last_line_h -= 4"
ALERT_GAP_NEW = f"      last_line_h += 6  # [{PATCH_MARKER}_V046_ALERT_GAP]"

# ---------------------------------------------------------------------------
# 10b. EV9 v0.5.0.8 UI Module G2: KovaPilot Takeover & Intervention Alert UI
#      - alert_renderer.py:
#          * Symmetric 20px horizontal margins (width - 2 * ALERT_MARGIN)
#          * KovaPilot bold 1-line auto-fitting title (82/70/54 -> min 42pt for KO)
#          * Always show secondary guidance text (alert_text2)
#          * Offroad transition callback to clear stale alert fade state
#      - augmented_road_view.py:
#          * KovaPilot DM_ALERTS / UNCOLORED_ALERTS split so userPrompt & critical
#            takeover alerts highlight the Kova steering wheel in orange.
#      (Pure display/highlight tweak; zero change to alert triggers, timers, or audio.)
# ---------------------------------------------------------------------------
ALERT_KOVA_MARGIN_OLD = "ALERT_MARGIN = 18"
ALERT_KOVA_MARGIN_NEW = f"ALERT_MARGIN = 20  # [{PATCH_MARKER}_V0508_ALERT_MARGIN] KovaPilot 20px alert margin"

ALERT_KOVA_WIDTH_OLD = """    text_x = self._rect.x + ALERT_MARGIN
    text_width = self._rect.width - ALERT_MARGIN"""
ALERT_KOVA_WIDTH_NEW = f"""    text_x = self._rect.x + ALERT_MARGIN
    text_width = self._rect.width - 2 * ALERT_MARGIN  # [{PATCH_MARKER}_V0508_ALERT_WIDTH] symmetric right margin"""

ALERT_KOVA_OFFROAD_OLD = "    self._load_icons()"
ALERT_KOVA_OFFROAD_NEW = f"""    self._load_icons()
    if hasattr(ui_state, 'add_offroad_transition_callback'):  # [{PATCH_MARKER}_V0508_OFFROAD_RESET]
      ui_state.add_offroad_transition_callback(self._ev9_offroad_transition)

  def _ev9_offroad_transition(self) -> None:
    self._prev_alert = None
    self._alpha_filter.x = 0
    self._alert_y_filter.x = self._rect.y - 50"""

ALERT_KOVA_TITLE_OLD = """    can_draw_second_line = False
    # TODO: there should be a common way to determine font size based on text length to maximize rect
    if len(alert_text1) <= 12:
      can_draw_second_line = True
      font_size = 60 # 92 - 10
    elif len(alert_text1) <= 16:
      can_draw_second_line = True
      font_size = 50 #70
    else:
      font_size = 40 #64 - 10

    if icon_side is not None:
      font_size -= 10"""

ALERT_KOVA_TITLE_NEW = f"""    can_draw_second_line = True  # [{PATCH_MARKER}_V0508_KOVA_ALERT_FIT] KovaPilot bold 1-line auto-fit + always show text2
    if len(alert_text1) <= 12:
      font_size = 82
    elif len(alert_text1) <= 16:
      font_size = 70
    else:
      font_size = 54

    if icon_side is not None:
      font_size -= 10

    if '\\n' not in alert_text1:
      _ev9_font = gui_app.font(FontWeight.DISPLAY)
      try:
        from openpilot.system.ui.lib.text_measure import measure_text_cached as _ev9_mtc
        while font_size > 42 and _ev9_mtc(_ev9_font, alert_text1, font_size, font_size * -0.02).x > alert_layout.text_rect.width:
          font_size -= 2
      except Exception:
        while font_size > 42 and rl.measure_text_ex(_ev9_font, alert_text1, font_size, font_size * -0.02).x > alert_layout.text_rect.width:
          font_size -= 2"""

ARV_KOVA_ALERT_WHEEL_OLD = """    self._hud_renderer.set_wheel_critical_icon(alert_to_render is not None and not not_animating_out and
                                               alert_to_render.visual_alert == car.CarControl.HUDControl.VisualAlert.steerRequired)"""
ARV_KOVA_ALERT_WHEEL_NEW = f"""    _ev9_showing = alert_to_render is not None and not not_animating_out  # [{PATCH_MARKER}_V0508_KOVA_ALERT_WHEEL]
    _ev9_event = (alert_to_render.alert_type.split('/')[0] if alert_to_render.alert_type else '') if _ev9_showing else ''
    _ev9_dm_alerts = ('driverDistracted2', 'driverDistracted3')
    _ev9_uncolored = ('brakeHold', 'resumeRequired', 'laneChangeBlocked', 'driverUnresponsive1', 'driverUnresponsive2', 'driverUnresponsive3')
    _ev9_warning = _ev9_showing and _ev9_event not in _ev9_uncolored and (
      int(alert_to_render.status) != 0 or
      alert_to_render.visual_alert == car.CarControl.HUDControl.VisualAlert.steerRequired
    )
    self._hud_renderer.set_wheel_critical_icon(_ev9_warning and _ev9_event not in _ev9_dm_alerts)"""

# ---------------------------------------------------------------------------
# 11. EV9 v0.4.7 -> v0.4.8.1 UI Module H: Minimalist Full-Screen Comma-Four Layout
#     - augmented_road_view.py: full-width road view (remove right 60px black side bar,
#       stretch onroad_fade.png to full width), hide DM EYES?/DM FACE? icon overlay only
#       (background DM safety monitoring & alerts stay active).
#     - hud_renderer.py: green Kova wheel back at top-left (stock margin_x=18, margin_y=18),
#       hide current speed & set speed (80), move vNAVI (sky blue) / NAVI (orange) to
#       bottom-right (DM slot) X-center-aligned with top-right traffic light (rect.width - 24).
#     - model_renderer.py: hide orange lead vehicle outline box.
# ---------------------------------------------------------------------------
# Legacy v0.4.7/v0.4.8 revert compatibility (for seamless [패치 pull] upgrade from v0.4.8)
HUD_WHEEL_POS_OLD = "    pos_y = int(rect.y + margin_y + wheel_txt.height / 2 + self._wheel_y_filter.x)"
HUD_WHEEL_POS_V047_NEW = f"    pos_y = int(rect.y + rect.height - 20 - wheel_txt.height / 2)  # [{PATCH_MARKER}_V047_WHEEL_BL]"

HUD_CUR_SPEED_OLD = '    draw_text_ui_style(cur_text, cur_x, cur_y, cur_font, rl.WHITE, font=self._font_display, border_width=2.0, shadow_offset=3.0, align="left_top", y_offset=0.0)'
HUD_CUR_SPEED_NEW = f"    pass  # [{PATCH_MARKER}_V047_HIDE_CUR_SPEED] current speed hidden"

HUD_SET_SPEED_OLD = '      draw_text_ui_style(set_text, set_x, set_y, set_font, set_color, font=self._font_display, border_width=1.0, shadow_offset=3.0, align="left_top", y_offset=0.0)'
HUD_SET_SPEED_NEW = f"      pass  # [{PATCH_MARKER}_V047_HIDE_SET_SPEED] center green set speed hidden"

HUD_NAVI_V047_OLD = """      x = int(panel_x + panel_w * 0.60 - 26)
      y = int(panel_y + panel_h * 0.82)
      navi_color = rl.Color(199, 125, 255, 230) if navi_color_mode == 3 else rl.Color(244, 172, 54, 230)"""
HUD_NAVI_V047_NEW = f"""      x = int(rect.x + 18)  # [{PATCH_MARKER}_V047_NAVI_TL] top-left (old wheel spot)
      y = int(rect.y + 18)
      navi_color = rl.Color(90, 200, 255, 230) if navi_color_mode == 3 else rl.Color(255, 145, 0, 230)  # vNAVI sky blue / NAVI orange"""

HUD_NAVI_POS_COLOR_OLD = """      x = int(panel_x + panel_w * 0.60 - 26)
      y = int(panel_y + panel_h * 0.82)
      navi_color = rl.Color(199, 125, 255, 230) if navi_color_mode == 3 else rl.Color(244, 172, 54, 230)
      draw_text_ui_style(navi_label, x, y, 26, navi_color, font=self._font_display, border_width=1.0, shadow_offset=8.0, align="left_top", y_offset=0.0)"""
HUD_NAVI_V0481_NEW = f"""      x = int(rect.x + rect.width - 24)  # [{PATCH_MARKER}_V0481_NAVI_BR] bottom-right (DM slot), X-center aligned with top-right traffic light
      y = int(rect.y + rect.height - 26)
      navi_color = rl.Color(90, 200, 255, 230) if navi_color_mode == 3 else rl.Color(255, 145, 0, 230)  # vNAVI sky blue / NAVI orange
      draw_text_ui_style(navi_label, x, y, 16, navi_color, font=self._font_display, border_width=1.5, shadow_offset=3.0, align="center", y_offset=0.0)"""

HUD_NAVI_V0482_NEW = f"""      cx = float(rect.x + rect.width - 24)  # [{PATCH_MARKER}_V0482_NAVI_ICON] 38x38 solid GPS arrow, X-center aligned with top-right traffic light
      cy = float(rect.y + rect.height - 26)
      navi_color = rl.Color(90, 200, 255, 235) if navi_color_mode == 3 else rl.Color(255, 145, 0, 235)  # vNAVI sky blue / NAVI orange
      _sh = rl.Color(0, 0, 0, 175)
      _ol = rl.Color(0, 0, 0, 200)
      _t = rl.Vector2(cx + 16.0, cy - 16.0)
      _l = rl.Vector2(cx - 17.0, cy - 2.0)
      _n = rl.Vector2(cx - 2.0, cy + 2.0)
      _b = rl.Vector2(cx + 2.0, cy + 17.0)
      _st = rl.Vector2(_t.x + 2.0, _t.y + 2.0)
      _sl = rl.Vector2(_l.x + 2.0, _l.y + 2.0)
      _sn = rl.Vector2(_n.x + 2.0, _n.y + 2.0)
      _sb = rl.Vector2(_b.x + 2.0, _b.y + 2.0)
      rl.draw_triangle(_st, _sl, _sn, _sh)
      rl.draw_triangle(_st, _sn, _sb, _sh)
      rl.draw_line_ex(_t, _l, 3.5, _ol)
      rl.draw_line_ex(_l, _n, 3.5, _ol)
      rl.draw_line_ex(_n, _b, 3.5, _ol)
      rl.draw_line_ex(_b, _t, 3.5, _ol)
      rl.draw_triangle(_t, _l, _n, navi_color)
      rl.draw_triangle(_t, _n, _b, navi_color)
      rl.draw_line_ex(_t, _l, 1.5, navi_color)
      rl.draw_line_ex(_l, _n, 1.5, navi_color)
      rl.draw_line_ex(_n, _b, 1.5, navi_color)
      rl.draw_line_ex(_b, _t, 1.5, navi_color)"""

HUD_NAVI_POS_COLOR_NEW = f"""      cx = float(rect.x + rect.width - 42)  # [{PATCH_MARKER}_V0491_NAVI_ICON] 38x38 solid GPS arrow, 18px margin aligned with top-right traffic light
      cy = float(rect.y + rect.height - 42)
      navi_color = rl.Color(90, 200, 255, 170) if navi_color_mode == 3 else rl.Color(255, 145, 0, 170)  # vNAVI sky blue / NAVI orange (~67% alpha)
      _sh = rl.Color(0, 0, 0, 95)
      _ol = rl.Color(0, 0, 0, 115)
      _t = rl.Vector2(cx + 16.0, cy - 16.0)
      _l = rl.Vector2(cx - 17.0, cy - 2.0)
      _n = rl.Vector2(cx - 2.0, cy + 2.0)
      _b = rl.Vector2(cx + 2.0, cy + 17.0)
      _st = rl.Vector2(_t.x + 2.0, _t.y + 2.0)
      _sl = rl.Vector2(_l.x + 2.0, _l.y + 2.0)
      _sn = rl.Vector2(_n.x + 2.0, _n.y + 2.0)
      _sb = rl.Vector2(_b.x + 2.0, _b.y + 2.0)
      rl.draw_triangle(_st, _sl, _sn, _sh)
      rl.draw_triangle(_st, _sn, _sb, _sh)
      rl.draw_line_ex(_t, _l, 3.5, _ol)
      rl.draw_line_ex(_l, _n, 3.5, _ol)
      rl.draw_line_ex(_n, _b, 3.5, _ol)
      rl.draw_line_ex(_b, _t, 3.5, _ol)
      rl.draw_triangle(_t, _l, _n, navi_color)
      rl.draw_triangle(_t, _n, _b, navi_color)
      rl.draw_line_ex(_t, _l, 1.5, navi_color)
      rl.draw_line_ex(_l, _n, 1.5, navi_color)
      rl.draw_line_ex(_n, _b, 1.5, navi_color)
      rl.draw_line_ex(_b, _t, 1.5, navi_color)"""

ARV_FULLSCREEN_OLD = """    self._content_rect = rl.Rectangle(
      self.rect.x,
      self.rect.y,
      self.rect.width - SIDE_PANEL_WIDTH,
      self.rect.height,
    )"""
ARV_FULLSCREEN_NEW = f"""    self._content_rect = rl.Rectangle(  # [{PATCH_MARKER}_V0481_FULLSCREEN] full-width OLED road view
      self.rect.x,
      self.rect.y,
      self.rect.width,
      self.rect.height,
    )"""

ARV_FADE_FULL_OLD = "      rl.draw_texture_ex(self._fade_texture, rl.Vector2(self._content_rect.x, self._content_rect.y), 0.0, 1.0, rl.WHITE)"
ARV_FADE_FULL_NEW = f"      rl.draw_texture_pro(self._fade_texture, rl.Rectangle(0, 0, self._fade_texture.width, self._fade_texture.height), self._content_rect, rl.Vector2(0, 0), 0.0, rl.WHITE)  # [{PATCH_MARKER}_V0481_FADE_FULL]"

# ---------------------------------------------------------------------------
# 13. EV9 v0.4.9 UI Module J: Onroad 0.6s Long-Press Clock Mode (augmented_road_view.py)
#     - Hold onroad screen >= 0.6s (movement <= 18 px) to toggle Driving <-> Clock Mode.
#     - Persists state in /data/ev9_clock_mode (zero C++ Params key rebuild).
#     - Pure black OLED background + fixed-width HH:MM:SS / YYYY.MM.DD DAY clock.
#     - Keeps top-left green steering wheel, top-right traffic light, bottom-right GPS arrow.
#     - 10-min safe-area burn-in drift; auto-hides clock whenever an alert is active.
# ---------------------------------------------------------------------------
ARV_CLOCK_INIT_ANCHOR = "    self._plot_mode = 0\n    self._plot_mode_next_t = 0.0"
ARV_CLOCK_INIT_ADD = f"""    # [{PATCH_MARKER}_V049_CLOCK_INIT] 0.6s long-press Clock Mode state
    self._ev9_clock_file = "/data/ev9_clock_mode"
    self._ev9_clock_mode = False
    try:
      with open(self._ev9_clock_file, "r", encoding="utf-8") as _f:
        self._ev9_clock_mode = (_f.read().strip() == "1")
    except Exception:
      self._ev9_clock_mode = False
    self._ev9_lp_start_t = 0.0
    self._ev9_lp_pos = (0.0, 0.0)
    self._ev9_lp_fired = False
    self._ev9_lp_suppress_release = False
    self._ev9_clock_font_time = gui_app.font(FontWeight.DISPLAY)
    self._ev9_clock_font_date = gui_app.font(FontWeight.MEDIUM)
    self._ev9_clock_offset = (0, 0)
    self._ev9_clock_next_move = 0.0
    self._ev9_clock_digit_cell = 0.0"""

ARV_CLOCK_MOUSE_OLD = """  def _handle_mouse_release(self, mouse_pos: MousePos):
    # Don't trigger click callback if bookmark was triggered
    if self._bookmark_icon.interacting():
      return"""

ARV_CLOCK_MOUSE_V049_NEW = f"""  def _ev9_toggle_clock_mode(self) -> None:  # [{PATCH_MARKER}_V049_CLOCK_MOUSE]
    self._ev9_clock_mode = not self._ev9_clock_mode
    self._ev9_clock_offset = (0, 0)
    self._ev9_clock_next_move = time.monotonic() + 600.0
    try:
      with open(self._ev9_clock_file, "w", encoding="utf-8") as _f:
        _f.write("1" if self._ev9_clock_mode else "0")
    except Exception:
      pass

  def _ev9_draw_clock(self, rect: rl.Rectangle) -> None:
    import random as _rand
    now_m = time.monotonic()
    lt = time.localtime()
    _wdays = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    time_str = f"{{lt.tm_hour:02d}}:{{lt.tm_min:02d}}:{{lt.tm_sec:02d}}"
    date_str = f"{{lt.tm_year:04d}}.{{lt.tm_mon:02d}}.{{lt.tm_mday:02d}} {{_wdays[lt.tm_wday]}}"
    t_size = 76.0
    d_size = 32.0
    if self._ev9_clock_digit_cell <= 0.0:
      self._ev9_clock_digit_cell = max(
        rl.measure_text_ex(self._ev9_clock_font_time, _d, t_size, 0).x for _d in "0123456789"
      )
    cell = self._ev9_clock_digit_cell
    colon_w = rl.measure_text_ex(self._ev9_clock_font_time, ":", t_size, 0).x
    time_w = cell * 6.0 + colon_w * 2.0
    date_sz = rl.measure_text_ex(self._ev9_clock_font_date, date_str, d_size, 0)
    block_w = max(time_w, date_sz.x)
    block_h = t_size + 4.0 + d_size
    if self._ev9_clock_next_move == 0.0:
      self._ev9_clock_offset = (0, 0)
      self._ev9_clock_next_move = now_m + 600.0
    elif now_m >= self._ev9_clock_next_move:
      safe_w = max(0.0, rect.width - 164.0 - block_w)
      safe_h = max(0.0, rect.height - 40.0 - block_h)
      max_dx = int(min(24.0, safe_w * 0.5))
      max_dy = int(min(20.0, safe_h * 0.5))
      self._ev9_clock_offset = (
        _rand.randint(-max_dx, max_dx) if max_dx > 0 else 0,
        _rand.randint(-max_dy, max_dy) if max_dy > 0 else 0,
      )
      self._ev9_clock_next_move = now_m + 600.0
    cx = rect.x + rect.width * 0.5 + self._ev9_clock_offset[0]
    cy = rect.y + rect.height * 0.5 + self._ev9_clock_offset[1]
    top_y = cy - block_h * 0.5
    cur_x = cx - time_w * 0.5
    t_col = rl.Color(220, 220, 220, 255)
    for _ch in time_str:
      if _ch in "0123456789":
        _cw = rl.measure_text_ex(self._ev9_clock_font_time, _ch, t_size, 0).x
        rl.draw_text_ex(self._ev9_clock_font_time, _ch, rl.Vector2(cur_x + (cell - _cw) * 0.5, top_y), t_size, 0, t_col)
        cur_x += cell
      else:
        rl.draw_text_ex(self._ev9_clock_font_time, _ch, rl.Vector2(cur_x, top_y), t_size, 0, t_col)
        cur_x += colon_w
    d_col = rl.Color(150, 150, 150, 255)
    rl.draw_text_ex(
      self._ev9_clock_font_date,
      date_str,
      rl.Vector2(cx - date_sz.x * 0.5, top_y + t_size + 4.0),
      d_size,
      0,
      d_col,
    )

  def _handle_mouse_event(self, mouse_event: MouseEvent):
    if ui_state.started:
      if mouse_event.left_pressed:
        if (self.rect.x <= mouse_event.pos.x <= self.rect.x + self.rect.width and
            self.rect.y <= mouse_event.pos.y <= self.rect.y + self.rect.height):
          self._ev9_lp_start_t = time.monotonic()
          self._ev9_lp_pos = (mouse_event.pos.x, mouse_event.pos.y)
          self._ev9_lp_fired = False
      elif mouse_event.left_down and self._ev9_lp_start_t > 0.0 and not self._ev9_lp_fired:
        if (abs(mouse_event.pos.x - self._ev9_lp_pos[0]) > 18.0 or
            abs(mouse_event.pos.y - self._ev9_lp_pos[1]) > 18.0):
          self._ev9_lp_start_t = 0.0
        elif time.monotonic() - self._ev9_lp_start_t >= 0.6:
          self._ev9_toggle_clock_mode()
          self._ev9_lp_fired = True
          self._ev9_lp_suppress_release = True
      elif mouse_event.left_released:
        self._ev9_lp_start_t = 0.0
    else:
      self._ev9_lp_start_t = 0.0
    super()._handle_mouse_event(mouse_event)

  def _handle_mouse_release(self, mouse_pos: MousePos):
    if self._ev9_lp_suppress_release:
      self._ev9_lp_suppress_release = False
      return
    # Don't trigger click callback if bookmark was triggered
    if self._bookmark_icon.interacting():
      return"""

ARV_CLOCK_MOUSE_NEW = f"""  def _ev9_toggle_clock_mode(self) -> None:  # [{PATCH_MARKER}_V049_CLOCK_MOUSE]
    self._ev9_clock_mode = not self._ev9_clock_mode
    self._ev9_clock_offset = (0, 0)
    self._ev9_clock_next_move = time.monotonic() + 600.0
    try:
      with open(self._ev9_clock_file, "w", encoding="utf-8") as _f:
        _f.write("1" if self._ev9_clock_mode else "0")
    except Exception:
      pass

  def _ev9_draw_clock(self, rect: rl.Rectangle) -> None:
    import random as _rand
    now_m = time.monotonic()
    lt = time.localtime()
    _wdays = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    time_str = f"{{lt.tm_hour:02d}}:{{lt.tm_min:02d}}:{{lt.tm_sec:02d}}"
    date_str = f"{{lt.tm_year:04d}}.{{lt.tm_mon:02d}}.{{lt.tm_mday:02d}} {{_wdays[lt.tm_wday]}}"
    t_size = 76.0
    d_size = 32.0
    if self._ev9_clock_digit_cell <= 0.0:
      self._ev9_clock_digit_cell = max(
        rl.measure_text_ex(self._ev9_clock_font_time, _d, t_size, 0).x for _d in "0123456789"
      )
    cell = self._ev9_clock_digit_cell
    colon_w = rl.measure_text_ex(self._ev9_clock_font_time, ":", t_size, 0).x
    time_w = cell * 6.0 + colon_w * 2.0
    date_sz = rl.measure_text_ex(self._ev9_clock_font_date, date_str, d_size, 0)
    block_w = max(time_w, date_sz.x)
    block_h = t_size + 4.0 + d_size
    if self._ev9_clock_next_move == 0.0:
      self._ev9_clock_offset = (0, 0)
      self._ev9_clock_next_move = now_m + 600.0
    elif now_m >= self._ev9_clock_next_move:
      safe_w = max(0.0, rect.width - 180.0 - block_w)
      safe_h = max(0.0, rect.height - 40.0 - block_h)
      max_dx = int(min(24.0, safe_w * 0.5))
      max_dy = int(min(20.0, safe_h * 0.5))
      self._ev9_clock_offset = (
        _rand.randint(-max_dx, max_dx) if max_dx > 0 else 0,
        _rand.randint(-max_dy, max_dy) if max_dy > 0 else 0,
      )
      self._ev9_clock_next_move = now_m + 600.0
    cx = rect.x + rect.width * 0.5 + self._ev9_clock_offset[0]
    cy = rect.y + rect.height * 0.5 + self._ev9_clock_offset[1]
    top_y = cy - block_h * 0.5
    cur_x = cx - time_w * 0.5
    t_col = rl.Color(220, 220, 220, 255)
    for _ch in time_str:
      if _ch in "0123456789":
        _cw = rl.measure_text_ex(self._ev9_clock_font_time, _ch, t_size, 0).x
        rl.draw_text_ex(self._ev9_clock_font_time, _ch, rl.Vector2(cur_x + (cell - _cw) * 0.5, top_y), t_size, 0, t_col)
        cur_x += cell
      else:
        rl.draw_text_ex(self._ev9_clock_font_time, _ch, rl.Vector2(cur_x, top_y), t_size, 0, t_col)
        cur_x += colon_w
    d_col = rl.Color(150, 150, 150, 255)
    rl.draw_text_ex(
      self._ev9_clock_font_date,
      date_str,
      rl.Vector2(cx - date_sz.x * 0.5, top_y + t_size + 4.0),
      d_size,
      0,
      d_col,
    )

  def _handle_mouse_event(self, mouse_event: MouseEvent):
    if ui_state.started:
      if mouse_event.left_pressed:
        if (self.rect.x <= mouse_event.pos.x <= self.rect.x + self.rect.width and
            self.rect.y <= mouse_event.pos.y <= self.rect.y + self.rect.height):
          self._ev9_lp_start_t = time.monotonic()
          self._ev9_lp_pos = (mouse_event.pos.x, mouse_event.pos.y)
          self._ev9_lp_fired = False
      elif mouse_event.left_down and self._ev9_lp_start_t > 0.0 and not self._ev9_lp_fired:
        if (abs(mouse_event.pos.x - self._ev9_lp_pos[0]) > 18.0 or
            abs(mouse_event.pos.y - self._ev9_lp_pos[1]) > 18.0):
          self._ev9_lp_start_t = 0.0
        elif time.monotonic() - self._ev9_lp_start_t >= 0.6:
          self._ev9_toggle_clock_mode()
          self._ev9_lp_fired = True
          self._ev9_lp_suppress_release = True
      elif mouse_event.left_released:
        self._ev9_lp_start_t = 0.0
    else:
      self._ev9_lp_start_t = 0.0
    super()._handle_mouse_event(mouse_event)

  def _handle_mouse_release(self, mouse_pos: MousePos):
    if self._ev9_lp_suppress_release:
      self._ev9_lp_suppress_release = False
      return
    # Don't trigger click callback if bookmark was triggered
    if self._bookmark_icon.interacting():
      return"""

ARV_CLOCK_RENDER_OLD = f"""    road_view_mode = self._road_view_mode()
    _t = time.monotonic()
    if self._suppress_camera_for_cluster or road_view_mode in (2, 3):
      rl.draw_rectangle_rec(self._content_rect, rl.BLACK)
    else:
      # Render the base camera view
      super()._render(self._content_rect)
    cam_ms = (time.monotonic() - _t) * 1000.0

    self._overlay_state.update(ui_state, self.client, self.stream_type, (self._suppress_camera_for_cluster, road_view_mode))

    if not self._suppress_camera_for_cluster and road_view_mode in (0, 2):
      # Draw all UI overlays
      _t = time.monotonic()
      timing.call('model', self._model_renderer.render, self._content_rect)
      model_ms = (time.monotonic() - _t) * 1000.0

    if not self._suppress_camera_for_cluster:
      # Fade out bottom of overlays for looks
      _t = time.monotonic()
      rl.draw_texture_pro(self._fade_texture, rl.Rectangle(0, 0, self._fade_texture.width, self._fade_texture.height), self._content_rect, rl.Vector2(0, 0), 0.0, rl.WHITE)  # [{PATCH_MARKER}_V0481_FADE_FULL]
      extras_ms += (time.monotonic() - _t) * 1000.0

    _t = time.monotonic()
    alert_to_render, not_animating_out = self._alert_renderer.will_render()
    alert_ms += (time.monotonic() - _t) * 1000.0

    self._hud_renderer.set_can_draw_top_icons(alert_to_render is None)
    self._hud_renderer.set_wheel_critical_icon(alert_to_render is not None and not not_animating_out and
                                               alert_to_render.visual_alert == car.CarControl.HUDControl.VisualAlert.steerRequired)
    # TODO: have alert renderer draw offroad mici label below
    _t = time.monotonic()
    self._hud_renderer.render(self._content_rect)
    self._vision_renderer.render(self._content_rect)
    hud_ms = (time.monotonic() - _t) * 1000.0"""

ARV_CLOCK_RENDER_NEW = f"""    if ui_state.started and self._ev9_lp_start_t > 0.0 and not self._ev9_lp_fired:  # [{PATCH_MARKER}_V049_CLOCK_RENDER]
      if rl.is_mouse_button_down(rl.MouseButton.MOUSE_BUTTON_LEFT):
        if time.monotonic() - self._ev9_lp_start_t >= 0.6:
          self._ev9_toggle_clock_mode()
          self._ev9_lp_fired = True
          self._ev9_lp_suppress_release = True
      else:
        self._ev9_lp_start_t = 0.0

    _ev9_clock_active = bool(ui_state.started and self._ev9_clock_mode)
    road_view_mode = self._road_view_mode()
    _t = time.monotonic()
    if _ev9_clock_active or self._suppress_camera_for_cluster or road_view_mode in (2, 3):
      rl.draw_rectangle_rec(self._content_rect, rl.BLACK)
    else:
      # Render the base camera view
      super()._render(self._content_rect)
    cam_ms = (time.monotonic() - _t) * 1000.0

    self._overlay_state.update(ui_state, self.client, self.stream_type, (self._suppress_camera_for_cluster, road_view_mode))

    if not _ev9_clock_active and not self._suppress_camera_for_cluster and road_view_mode in (0, 2):
      # Draw all UI overlays
      _t = time.monotonic()
      timing.call('model', self._model_renderer.render, self._content_rect)
      model_ms = (time.monotonic() - _t) * 1000.0

    if not _ev9_clock_active and not self._suppress_camera_for_cluster:
      # Fade out bottom of overlays for looks
      _t = time.monotonic()
      rl.draw_texture_pro(self._fade_texture, rl.Rectangle(0, 0, self._fade_texture.width, self._fade_texture.height), self._content_rect, rl.Vector2(0, 0), 0.0, rl.WHITE)  # [{PATCH_MARKER}_V0481_FADE_FULL]
      extras_ms += (time.monotonic() - _t) * 1000.0

    _t = time.monotonic()
    alert_to_render, not_animating_out = self._alert_renderer.will_render()
    alert_ms += (time.monotonic() - _t) * 1000.0

    self._hud_renderer.set_can_draw_top_icons(alert_to_render is None)
    self._hud_renderer.set_wheel_critical_icon(alert_to_render is not None and not not_animating_out and
                                               alert_to_render.visual_alert == car.CarControl.HUDControl.VisualAlert.steerRequired)
    # TODO: have alert renderer draw offroad mici label below
    _t = time.monotonic()
    self._hud_renderer.render(self._content_rect)
    if _ev9_clock_active:
      if alert_to_render is None:
        self._ev9_draw_clock(self._content_rect)
    else:
      self._vision_renderer.render(self._content_rect)
    hud_ms = (time.monotonic() - _t) * 1000.0"""

ARV_CLOCK_OBD_OLD = "    self._hud_renderer.draw_obd_tires_side(self.rect)  # side column, under the traffic light / confidence ball"
ARV_CLOCK_OBD_NEW = f"""    if not _ev9_clock_active:  # [{PATCH_MARKER}_V049_CLOCK_HIDE_OBD]
      self._hud_renderer.draw_obd_tires_side(self.rect)  # side column, under the traffic light / confidence ball"""

# ---------------------------------------------------------------------------
# 14. EV9 v0.4.9.1 UI Module K: Top-Right TrafficLight & ConfidenceBall 18px Margin
#     Matches left wheel margin_x=18, margin_y=18 for symmetric corner framing.
# ---------------------------------------------------------------------------
TL_POS_OLD = """    center_x = content_rect.x + content_rect.width - self._radius
    center_y = self.rect.y + self._radius"""
TL_POS_NEW = f"""    center_x = content_rect.x + content_rect.width - self._radius - 18  # [{PATCH_MARKER}_V0491_TL_MARGIN] 18px right/top margin matching wheel
    center_y = self.rect.y + self._radius + 18"""

CB_GRAD_OLD = """  # Draw a square with the gradient
  rl.draw_rectangle_gradient_v(int(center_x - radius), int(center_y - radius),
                               radius * 2, radius * 2,
                               top, bottom)

  # Paint over square with a ring
  outer_radius = math.ceil(radius * math.sqrt(2)) + 1
  rl.draw_ring(rl.Vector2(int(center_x), int(center_y)), radius, outer_radius,
               0.0, 360.0,
               20, rl.BLACK)"""
CB_GRAD_V0491_NEW = f"""  # [{PATCH_MARKER}_V0491_CB_ALPHA] true translucent circle gradient (~68% alpha, no black masking ring)
  _top = rl.Color(top.r, top.g, top.b, int(top.a * 0.68))
  _bot = rl.Color(bottom.r, bottom.g, bottom.b, int(bottom.a * 0.68))
  rl.draw_circle_gradient(int(center_x), int(center_y), float(radius), _top, _bot)"""

CB_GRAD_NEW = f"""  # [{PATCH_MARKER}_V0492_CB_ALPHA] true translucent circle (~68% alpha, verified rl.draw_circle, no black ring)
  _bot = rl.Color(bottom.r, bottom.g, bottom.b, int(bottom.a * 0.68))
  _top = rl.Color(top.r, top.g, top.b, int(top.a * 0.35))
  rl.draw_circle(int(center_x), int(center_y), int(radius), _bot)
  rl.draw_circle(int(center_x), int(center_y - radius * 0.12), int(radius * 0.72), _top)"""

CB_Y_OLD = "    dot_height = (1 - self._confidence_filter.x) * (content_rect.height - 2 * status_dot_radius) + status_dot_radius"
CB_Y_V0491_NEW = f"    dot_height = (1 - self._confidence_filter.x) * (content_rect.height - 2 * status_dot_radius - 36) + status_dot_radius + 18  # [{PATCH_MARKER}_V0491_CB_Y]"
CB_Y_NEW = f"    return  # [{PATCH_MARKER}_V0503_HIDE_CB] hide moving confidence ball (traffic_light.py keeps draw_circle_gradient)"

CB_X_OLD = "    draw_circle_gradient(content_rect.x + content_rect.width - status_dot_radius,"
CB_X_NEW = f"    draw_circle_gradient(content_rect.x + content_rect.width - status_dot_radius - 18,  # [{PATCH_MARKER}_V0491_CB_X]"


MODEL_LEAD_BOX_OLD = """    if render_lead_indicator and radar_state:
      self._draw_lead_indicator()"""
MODEL_LEAD_BOX_NEW = f"""    if False:  # [{PATCH_MARKER}_V047_HIDE_LEAD_BOX] lead vehicle orange box hidden
      self._draw_lead_indicator()"""

# ---------------------------------------------------------------------------
# 12. EV9 v0.4.8 UI Module I: Soft Coral Road Edges + Dimmed Lane Alpha/Width
#     (model_renderer.py)
# ---------------------------------------------------------------------------
MODEL_LL_WIDTH_OLD = """    line_width_factor = 0.12
    self._lane_marking_codes = [-1, car_state.leftLaneLine if car_state else -1, car_state.rightLaneLine if car_state else -1, -1]
    for i, lane_line in enumerate(self._lane_lines):
      if i in (1, 2):
        line_width_factor = 0.16
      lane_line.projected_points = self._map_line_to_polygon(
        lane_line.raw_points, line_width_factor * self._lane_line_probs[i], 0.0, max_idx
      )
      self._lane_marking_segments[i] = []
      code = self._lane_marking_codes[i]
      if code >= 0 and self._lane_line_probs[i] > 0.3:
        dashed = code % 10 == 0
        segments = lane_dash_segments(lane_line.raw_points, float(max_distance)) if dashed else [lane_line.raw_points]
        for segment in segments:
          points = self._map_line_to_polygon(segment, 0.05, 0.0, len(segment) - 1 if dashed else max_idx)
          if points.size:
            self._lane_marking_segments[i].append(points)
        if i == 1 and code % 10 == 4:
          points = self._map_line_to_polygon(lane_line.raw_points + np.array([0, -0.3, 0], dtype=np.float32), 0.05, 0.0, max_idx)
          if points.size:
            self._lane_marking_segments[i].append(points)

    # Update road edges using raw points
    for road_edge in self._road_edges:
      road_edge.projected_points = self._map_line_to_polygon(road_edge.raw_points, line_width_factor, 0.0, max_idx)"""

MODEL_LL_WIDTH_NEW = f"""    # [{PATCH_MARKER}_V048_LL_WIDTH] slimmer lane lines & road edges
    self._lane_marking_codes = [-1, car_state.leftLaneLine if car_state else -1, car_state.rightLaneLine if car_state else -1, -1]
    for i, lane_line in enumerate(self._lane_lines):
      line_width_factor = 0.10 if i in (1, 2) else 0.08
      lane_line.projected_points = self._map_line_to_polygon(
        lane_line.raw_points, line_width_factor * self._lane_line_probs[i], 0.0, max_idx
      )
      self._lane_marking_segments[i] = []
      code = self._lane_marking_codes[i]
      if code >= 0 and self._lane_line_probs[i] > 0.3:
        dashed = code % 10 == 0
        segments = lane_dash_segments(lane_line.raw_points, float(max_distance)) if dashed else [lane_line.raw_points]
        for segment in segments:
          points = self._map_line_to_polygon(segment, 0.035, 0.0, len(segment) - 1 if dashed else max_idx)
          if points.size:
            self._lane_marking_segments[i].append(points)
        if i == 1 and code % 10 == 4:
          points = self._map_line_to_polygon(lane_line.raw_points + np.array([0, -0.3, 0], dtype=np.float32), 0.035, 0.0, max_idx)
          if points.size:
            self._lane_marking_segments[i].append(points)

    # Update road edges using raw points
    for road_edge in self._road_edges:
      road_edge.projected_points = self._map_line_to_polygon(road_edge.raw_points, 0.09, 0.0, max_idx)"""

MODEL_LL_ALPHA_OLD = "    alpha = np.clip(prob, 0.0, 0.7)"
MODEL_LL_ALPHA_NEW = f"    alpha = np.clip(prob, 0.0, 0.45)  # [{PATCH_MARKER}_V048_LL_ALPHA] softer glare"

MODEL_CAN_ALPHA_OLD = "        color = rl.Color(218, 202, 37, 220) if code >= 20 else rl.Color(255, 255, 255, 220)"
MODEL_CAN_ALPHA_NEW = f"        color = rl.Color(218, 202, 37, 145) if code >= 20 else rl.Color(255, 255, 255, 145)  # [{PATCH_MARKER}_V048_CAN_ALPHA] softer CAN marking"

MODEL_RE_CORAL_OLD = "      color = self._get_ll_color(float(1.0 - self._road_edge_stds[i]), float(self._lane_line_probs[i + 1]) < 0.25, i == 0)"
MODEL_RE_CORAL_NEW = f"""      # [{PATCH_MARKER}_V048_ROAD_EDGE_CORAL] soft coral road edges (guardrails/walls/curbs)
      re_alpha = float(np.clip(1.0 - self._road_edge_stds[i], 0.0, 0.50))
      color = rl.Color(0, 0, 0, int(re_alpha * 255)) if (ui_state.status == UIStatus.DISENGAGED and not ui_state.lat_active) else rl.Color(220, 90, 90, int(re_alpha * 255))"""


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



# ---------------------------------------------------------------------------
# 5. EV9 v0.5 M-CAN HS Read-Only Bridge (isolated IPC -> carrot_serv.py)
# ---------------------------------------------------------------------------
PROC_MCAN_OLD = '  PythonProcess("carrot_navi", "openpilot.selfdrive.carrot.carrot_navi", always_run, restart_if_crash=True),'
PROC_MCAN_NEW = (
    '  PythonProcess("carrot_navi", "openpilot.selfdrive.carrot.carrot_navi", always_run, restart_if_crash=True),\n'
    f'  PythonProcess("ev9_mcan_bridge", "openpilot.selfdrive.carrot.ev9_mcan_bridge", always_run, enabled=TICI, restart_if_crash=True, spawn=True),  # [{PATCH_MARKER}_V05_MCAN]'
)

CSERV_MCAN_OLD = """    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2"""

CSERV_MCAN_LEGACY_V05 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    if turn_info < 0:  # [{PATCH_MARKER}_V05_MCAN_TBT]
      try:
        with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
          _md = json.load(_mf)
        if (_md.get("alive") is True and _md.get("ql_verified") is True
            and _md.get("gate_active") is True and _md.get("sync_ok") is True
            and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
            and int(_md.get("turn_info", -1)) > 0):
          turn_info = int(_md["turn_info"])
          turn_dist = float(_md.get("turn_dist_m", 0.0))
          display_type = int(_md.get("display_type", 0))
          horizon_turn = False
      except Exception:
        pass"""

CSERV_MCAN_LEGACY_V0506 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V0506_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _mti = int(_md.get("turn_info", -1))
      _mdist = float(_md.get("turn_dist_m", 0.0))
      if (_md.get("alive") is True and _md.get("ql_verified") is True
          and _md.get("gate_active") is True and _md.get("sync_ok") is True
          and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
          and _mti > 0):
        _use_mcan = (turn_info < 0)
        if (not _use_mcan and _mti in (1, 2, 3, 4)
            and 0.0 < _mdist <= 600.0
            and (turn_dist <= 0.0 or turn_dist > (_mdist + 200.0))):
          _use_mcan = True
        if _use_mcan:
          turn_info = _mti
          turn_dist = _mdist
          display_type = int(_md.get("display_type", 0))
          horizon_turn = False
    except Exception:
      pass"""

CSERV_MCAN_LEGACY_V05010 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V05010_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _mti = int(_md.get("turn_info", -1))
      _mdist = float(_md.get("turn_dist_m", 0.0))
      _mdisp = int(_md.get("display_type", 0))
      _gate_ok = (_md.get("gate_active") is True or (_md.get("gate_ok") is True and _mdisp == 0x11))
      if (_md.get("alive") is True and _md.get("ql_verified") is True
          and _gate_ok and _md.get("sync_ok") is True
          and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
          and _mti > 0):
        _use_mcan = (turn_info < 0)
        _p1_margin = 40.0 if turn_info != _mti else 200.0
        if (not _use_mcan and _mti in (1, 2, 3, 4)
            and 0.0 <= _mdist <= 600.0
            and (turn_dist <= 0.0 or turn_dist > (_mdist + _p1_margin))):
          _use_mcan = True
        if _use_mcan:
          turn_info = _mti
          turn_dist = _mdist
          display_type = _mdisp
          horizon_turn = False
    except Exception:
      pass"""

CSERV_MCAN_LEGACY_V0510 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V0510_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _mti = int(_md.get("turn_info", -1))
      _mdist = float(_md.get("turn_dist_m", 0.0))
      _mdisp = int(_md.get("display_type", 0))
      _gate_ok = (_md.get("gate_active") is True or (_md.get("gate_ok") is True and _mdisp == 0x11))
      if (_md.get("alive") is True and _md.get("ql_verified") is True
          and _gate_ok and _md.get("sync_ok") is True
          and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
          and _mti > 0):
        _use_mcan = (turn_info < 0)
        _p1_margin = 40.0 if turn_info != _mti else 200.0
        if (not _use_mcan and _mti in (1, 2, 3, 4)
            and 0.0 <= _mdist <= 600.0
            and (turn_dist <= 0.0 or turn_dist > (_mdist + _p1_margin))):
          _use_mcan = True
        if _use_mcan:
          turn_info = _mti
          turn_dist = _mdist
          display_type = _mdisp
          horizon_turn = False
    except Exception:
      pass
    try:  # [{PATCH_MARKER}_V0510_MERGE_LOG_ONLY] (ZERO control impact)
      _m_now = time.monotonic()
      _m_vkph = float(getattr(CS, "vEgo", 0.0)) * 3.6
      _m_ll = int(getattr(CS, "leftLaneLine", -1))
      _m_rl = int(getattr(CS, "rightLaneLine", -1))
      _m_lanes = int(getattr(CS, "vehicleNaviLaneCount", 0))
      _m_mw = bool(getattr(CS, "naviMotorway", False))
      _m_ra = bool(getattr(CS, "vehicleNaviCurveRoadAllowed", False))
      _m_tier = 1 if _m_mw else (2 if _m_ra else 0)
      _m_prev_lanes = getattr(self, "_ev9_mg_prev_lanes", -1)
      _m_prev_tier = getattr(self, "_ev9_mg_prev_tier", -1)
      _m_linc_ts = getattr(self, "_ev9_mg_linc_ts", -999.0)
      _m_tchg_ts = getattr(self, "_ev9_mg_tchg_ts", -999.0)
      _m_ttrans = getattr(self, "_ev9_mg_ttrans", "")
      if _m_vkph >= 15.0:
        if _m_prev_lanes == 1 and _m_lanes >= 2:
          _m_linc_ts = _m_now
          self._ev9_mg_linc_ts = _m_linc_ts
        if _m_prev_tier >= 0 and _m_tier != _m_prev_tier and (_m_prev_tier, _m_tier) in ((2, 1), (2, 0), (0, 2)):
          _m_tchg_ts = _m_now
          _m_ttrans = f"{{_m_prev_tier}}->{{_m_tier}}"
          self._ev9_mg_tchg_ts = _m_tchg_ts
          self._ev9_mg_ttrans = _m_ttrans
        _m_strict = (_m_now - _m_linc_ts) <= 8.0 and (_m_now - _m_tchg_ts) <= 8.0 and _m_ll == 10
        _m_exthwy = (_m_now - _m_tchg_ts) <= 8.0 and _m_ttrans in ("2->1", "2->0", "0->2") and _m_ll == 10
        _m_rule = "strict_3way" if _m_strict else ("ext_hwy" if _m_exthwy else "")
        _m_last_log = getattr(self, "_ev9_mg_last_log", -999.0)
        if _m_rule and (_m_now - _m_last_log) >= 5.0:
          self._ev9_mg_last_log = _m_now
          _m_dir = "/data/ev9_mcan_logs"
          os.makedirs(_m_dir, exist_ok=True)
          _m_wall = time.time()
          _m_kst = time.gmtime(_m_wall + 9 * 3600)
          _m_fp = f"{{_m_dir}}/merge_detect_{{time.strftime('%Y%m%d', _m_kst)}}.jsonl"
          if not os.path.exists(_m_fp) or os.path.getsize(_m_fp) < 1048576:
            _m_rec = {{
              "kst": time.strftime("%Y-%m-%d %H:%M:%S", _m_kst),
              "ts": round(_m_wall, 3),
              "ver": "v0.5.1.0",
              "rule": _m_rule,
              "tier_trans": _m_ttrans,
              "lanes_prev": _m_prev_lanes,
              "lanes": _m_lanes,
              "ll": _m_ll,
              "rl": _m_rl,
              "ca": 1 if bool(getattr(CS, "vehicleNaviControlledAccessRoad", False)) else 0,
              "v_kph": round(_m_vkph, 1),
              "lb": 1 if bool(getattr(CS, "leftBlinker", False)) else 0,
              "rb": 1 if bool(getattr(CS, "rightBlinker", False)) else 0,
              "ti": turn_info,
              "jtype": int(getattr(CS, "vehicleNaviJunctionType", 0)),
              "jdist": round(float(getattr(CS, "vehicleNaviJunctionDistance", 0.0)), 1),
            }}
            with open(_m_fp, "a", encoding="utf-8") as _mgf:
              _mgf.write(json.dumps(_m_rec, separators=(",", ":")) + chr(10))
      self._ev9_mg_prev_lanes = _m_lanes
      self._ev9_mg_prev_tier = _m_tier
    except Exception:
      pass"""


CSERV_MCAN_LEGACY_V0511 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V0511_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _mti = int(_md.get("turn_info", -1))
      _mdist = float(_md.get("turn_dist_m", 0.0))
      _mdisp = int(_md.get("display_type", 0))
      _gate_ok = (_md.get("gate_active") is True or (_md.get("gate_ok") is True and _mdisp == 0x11))
      if (_md.get("alive") is True and _md.get("ql_verified") is True
          and _gate_ok and _md.get("sync_ok") is True
          and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
          and _mti > 0):
        _use_mcan = (turn_info < 0)
        _p1_margin = 40.0 if turn_info != _mti else 200.0
        if (not _use_mcan and _mti in (1, 2, 3, 4, 7)
            and 0.0 <= _mdist <= 600.0
            and (turn_dist <= 0.0 or turn_dist > (_mdist + _p1_margin))):
          _use_mcan = True
        if _use_mcan:
          turn_info = _mti
          turn_dist = _mdist
          display_type = _mdisp
          horizon_turn = False
    except Exception:
      pass"""

CSERV_MCAN_LEGACY_V0512 = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V0512_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _mti = int(_md.get("turn_info", -1))
      _mdist = float(_md.get("turn_dist_m", 0.0))
      _mdisp = int(_md.get("display_type", 0))
      _m_hwy = bool(getattr(CS, "naviMotorway", False)) or bool(getattr(CS, "vehicleNaviControlledAccessRoad", False))
      if _mti == 7 and _m_hwy:
        _mti = -1
      _gate_ok = (_md.get("gate_active") is True or (_md.get("gate_ok") is True and _mdisp == 0x11))
      if (_md.get("alive") is True and _md.get("ql_verified") is True
          and _gate_ok and _md.get("sync_ok") is True
          and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5
          and _mti > 0):
        _use_mcan = (turn_info < 0)
        _p1_margin = 40.0 if turn_info != _mti else 200.0
        if (not _use_mcan and _mti in (1, 2, 3, 4, 7)
            and 0.0 <= _mdist <= 600.0
            and (turn_dist <= 0.0 or turn_dist > (_mdist + _p1_margin))):
          _use_mcan = True
        if _use_mcan:
          turn_info = _mti
          turn_dist = _mdist
          display_type = _mdisp
          horizon_turn = False
    except Exception:
      pass"""

CSERV_MCAN_NEW = f"""    turn_info = int(getattr(CS, "vehicleNaviTurnInfo", -1))
    turn_dist = float(getattr(CS, "vehicleNaviTurnDistance", 0.0))
    display_type = int(getattr(CS, "vehicleNaviTurnDisplayType", 0))
    horizon_turn = int(getattr(CS, "vehicleNaviTurnSource", 0)) == 2
    try:  # [{PATCH_MARKER}_V0522_MCAN_TBT]
      with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
        _md = json.load(_mf)
      _now_m = time.monotonic()
      _m_fresh = (_md.get("alive") is True and _md.get("ql_verified") is True
                  and _md.get("sync_ok") is True
                  and 0.0 <= (_now_m - float(_md.get("ts_mono", -999.0))) <= 1.5)
      if _m_fresh:
        _mti = int(_md.get("turn_info", -1))
        _mdist = float(_md.get("turn_dist_m", 0.0))
        _mdisp = int(_md.get("display_type", 0))
        _m_hwy = bool(getattr(CS, "naviMotorway", False)) or bool(getattr(CS, "vehicleNaviControlledAccessRoad", False))
        if _mti == 7 and _m_hwy:
          _mti = -1
        _gate_ok = (_md.get("gate_active") is True or (_md.get("gate_ok") is True and _mdisp == 0x11))
        _m_active = (_gate_ok and _mti > 0)
        _prev_m = getattr(self, "_ev9_mcan_prev_turn", None)
        _passed_m = getattr(self, "_ev9_mcan_passed_turn", None)
        if _m_active and _mti in (1, 2, 3, 4):
          if _mdist <= 15.0:
            self._ev9_mcan_prev_turn = (_mti, _mdist)
          elif _prev_m is not None and (_prev_m[0] != _mti or _mdist > 45.0):
            self._ev9_mcan_passed_turn = (_prev_m[0], _now_m, True)
            self._ev9_mcan_prev_turn = None
          if _mdist <= 0.0:
            self._ev9_mcan_passed_turn = (_mti, _now_m, False)
        elif _prev_m is not None:
          self._ev9_mcan_passed_turn = (_prev_m[0], _now_m, True)
          self._ev9_mcan_prev_turn = None
        # P2(B): Post-turn stale C-CAN release with mandatory steering guard (|str| <= 20 deg)
        _stale_cleared = False
        _passed_m = getattr(self, "_ev9_mcan_passed_turn", None)
        if _passed_m is not None:
          _p_ti, _p_ts, _p_left = _passed_m
          if (_now_m - _p_ts) > 10.0 or turn_info != _p_ti or turn_dist > 25.0:
            self._ev9_mcan_passed_turn = None
          else:
            _str_abs = abs(float(getattr(CS, "steeringAngleDeg", 0.0)))
            _clear_stale = ((_str_abs <= 20.0 and turn_dist <= 0.0)
                            or (_p_left and _str_abs <= 15.0 and turn_dist <= 5.0))
            if _clear_stale:
              turn_info = -1
              turn_dist = 0.0
              display_type = 0
              horizon_turn = False
              self.vehicle_navi_tbt_hold = None
              self._ev9_mcan_passed_turn = None
              _stale_cleared = True
        _use_mcan = False
        if _m_active and not (_stale_cleared and _mdist <= 0.0):
          _use_mcan = (turn_info < 0)
          _p1_margin = 40.0 if turn_info != _mti else 200.0
          if (not _use_mcan and _mti in (1, 2, 3, 4, 7)
              and 0.0 <= _mdist <= 600.0
              and (turn_dist <= 0.0 or turn_dist > (_mdist + _p1_margin))):
            _use_mcan = True
          # P2(A): C-CAN +15m+ delay near intersection (mdist <= 60m)
          if (not _use_mcan and turn_info == _mti and _mti in (1, 2, 3, 4)
              and 0.0 < _mdist <= 60.0 and (turn_dist - _mdist) >= 15.0):
            _use_mcan = True
          if _use_mcan:
            turn_info = _mti
            turn_dist = _mdist
            display_type = _mdisp
            horizon_turn = False
    except Exception:
      pass"""

CSERV_UTURN_OLD = '''      if atc_type in ["turn left", "turn right"] and x_dist_to_turn > start_turn_dist:
        atc_type = "atc left" if atc_type == "turn left" else "atc right"'''

CSERV_UTURN_NEW = f"""      if atc_type in ["turn left", "turn right"] and x_dist_to_turn > start_turn_dist:
        atc_type = "atc left" if atc_type == "turn left" else "atc right"
      if x_turn_info == 7 and not controlled_access:  # [{PATCH_MARKER}_V0512_UTURN_POCKET]
        if 43.0 < x_dist_to_turn <= 150.0:
          atc_type = "atc left"
        elif 0.0 <= x_dist_to_turn <= 43.0:
          atc_type = "turn left"
"""[:-1]

CSERV_FORK_SPEED_OLD = """    road_speed = self.nRoadLimitSpeed
    fork_speed = road_speed
    controlled_access = highway if controlled_access is None else (controlled_access or highway)"""

CSERV_FORK_SPEED_LEGACY_V05011 = f"""    road_speed = self.nRoadLimitSpeed
    fork_speed = road_speed
    controlled_access = highway if controlled_access is None else (controlled_access or highway)
    if not controlled_access and x_turn_info in (3, 4) and 0.0 < fork_speed < 50.0:  # [{PATCH_MARKER}_V05011_FORK_SPEED]
      try:
        _ev9_protected = False
        _ev9_mcan_lim = 0.0
        with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
          _md = json.load(_mf)
        if (_md.get("alive") is True and _md.get("ql_verified") is True
            and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5):
          _ev9_cam = str(_md.get("cam_type", "0x00")).upper()
          if _ev9_cam in ("0X10", "0X20", "0X30", "0X50", "0X60", "0XB0"):
            _ev9_protected = True
          _ev9_mcan_lim = float(_md.get("spd_limit", 0) or 0)
        if not _ev9_protected:
          if _ev9_mcan_lim > fork_speed:
            fork_speed = min(_ev9_mcan_lim, 60.0)
          elif v_ego_kph >= 45.0:
            fork_speed = max(fork_speed, min(v_ego_kph * 0.8, 50.0))
      except Exception:
        pass"""

CSERV_FORK_SPEED_LEGACY_V05012 = f"""    road_speed = self.nRoadLimitSpeed
    fork_speed = road_speed
    controlled_access = highway if controlled_access is None else (controlled_access or highway)
    if not controlled_access and x_turn_info in (3, 4):  # [{PATCH_MARKER}_V05012_FORK_SPEED]
      if 0.0 < fork_speed < 50.0:
        try:
          _ev9_protected = False
          _ev9_mcan_lim = 0.0
          with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
            _md = json.load(_mf)
          if (_md.get("alive") is True and _md.get("ql_verified") is True
              and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5):
            _ev9_cam = str(_md.get("cam_type", "0x00")).upper()
            if _ev9_cam in ("0X10", "0X20", "0X30", "0X50", "0X60", "0XB0"):
              _ev9_protected = True
            _ev9_mcan_lim = float(_md.get("spd_limit", 0) or 0)
          if not _ev9_protected:
            if _ev9_mcan_lim > fork_speed:
              fork_speed = min(_ev9_mcan_lim, 60.0)
            elif v_ego_kph >= 45.0:
              fork_speed = max(fork_speed, min(v_ego_kph * 0.8, 50.0))
        except Exception:
          pass
      elif fork_speed >= 70.0:
        fork_speed = min(fork_speed, 60.0)"""

CSERV_FORK_SPEED_NEW = f"""    road_speed = self.nRoadLimitSpeed
    fork_speed = road_speed
    controlled_access = highway if controlled_access is None else (controlled_access or highway)
    if not controlled_access and x_turn_info in (3, 4):  # [{PATCH_MARKER}_V0511_FORK_SPEED]
      if 0.0 < fork_speed < 55.0:
        try:
          _ev9_protected = False
          _ev9_mcan_lim = 0.0
          with open("/dev/shm/ev9_mcan_tbt.json", "r", encoding="utf-8") as _mf:
            _md = json.load(_mf)
          if (_md.get("alive") is True and _md.get("ql_verified") is True
              and 0.0 <= (time.monotonic() - float(_md.get("ts_mono", -999.0))) <= 1.5):
            _ev9_cam = str(_md.get("cam_type", "0x00")).upper()
            if _ev9_cam in ("0X10", "0X20", "0X30", "0X50", "0X60", "0XB0"):
              _ev9_protected = True
            _ev9_mcan_lim = float(_md.get("spd_limit", 0) or 0)
          if not _ev9_protected:
            _ev9_floor = min(_ev9_mcan_lim, 60.0) if _ev9_mcan_lim > fork_speed else fork_speed
            if v_ego_kph >= 50.0:
              _ev9_floor = max(_ev9_floor, 55.0)
            elif v_ego_kph >= 45.0:
              _ev9_floor = max(_ev9_floor, min(v_ego_kph * 0.8, 50.0))
            fork_speed = max(fork_speed, _ev9_floor)
        except Exception:
          pass
      elif fork_speed >= 70.0:
        fork_speed = min(fork_speed, 60.0)"""


def apply_cserv_fork_speed(text: str) -> tuple[str, str]:
    marker = f"[{PATCH_MARKER}_V0511_FORK_SPEED]"
    if marker in text:
        return text, "already"
    if CSERV_FORK_SPEED_LEGACY_V05012 in text:
        return text.replace(CSERV_FORK_SPEED_LEGACY_V05012, CSERV_FORK_SPEED_NEW, 1), "applied"
    if CSERV_FORK_SPEED_LEGACY_V05011 in text:
        return text.replace(CSERV_FORK_SPEED_LEGACY_V05011, CSERV_FORK_SPEED_NEW, 1), "applied"
    return replace_once(text, CSERV_FORK_SPEED_OLD, CSERV_FORK_SPEED_NEW, marker)


def apply_cserv_mcan(text: str) -> tuple[str, str]:
    marker = f"[{PATCH_MARKER}_V0522_MCAN_TBT]"
    if marker in text:
        return text, "already"
    if CSERV_MCAN_LEGACY_V0512 in text:
        return text.replace(CSERV_MCAN_LEGACY_V0512, CSERV_MCAN_NEW, 1), "applied"
    if CSERV_MCAN_LEGACY_V0511 in text:
        return text.replace(CSERV_MCAN_LEGACY_V0511, CSERV_MCAN_NEW, 1), "applied"
    if CSERV_MCAN_LEGACY_V0510 in text:
        return text.replace(CSERV_MCAN_LEGACY_V0510, CSERV_MCAN_NEW, 1), "applied"
    if CSERV_MCAN_LEGACY_V05010 in text:
        return text.replace(CSERV_MCAN_LEGACY_V05010, CSERV_MCAN_NEW, 1), "applied"
    if CSERV_MCAN_LEGACY_V0506 in text:
        return text.replace(CSERV_MCAN_LEGACY_V0506, CSERV_MCAN_NEW, 1), "applied"
    if CSERV_MCAN_LEGACY_V05 in text:
        return text.replace(CSERV_MCAN_LEGACY_V05, CSERV_MCAN_NEW, 1), "applied"
    return replace_once(text, CSERV_MCAN_OLD, CSERV_MCAN_NEW, marker)


# ---------------------------------------------------------------------------
# 6. EV9 v0.5.1.2 W2 Consecutive Opposite-Turn Blinker + Bus 0 0x4DC Ramp
# ---------------------------------------------------------------------------
SD_DIRECT_TURN_OLD = '        elif "turn" in atc_type and "turn" not in self.atc_type_last:   # fork left/right -> turn left/right'
SD_DIRECT_TURN_NEW = f'        elif atc_type in ("turn left", "turn right"):   # [{PATCH_MARKER}_V0512_DIRECT_TURN] allow direct turn left <-> turn right'

BSRC_LAMPS_OLD = "                              pressed=getattr(cs, 'steeringPressed', False), torque=getattr(cs, 'steeringTorque', 0.))"
BSRC_LAMPS_NEW = (
    "                              pressed=getattr(cs, 'steeringPressed', False), torque=getattr(cs, 'steeringTorque', 0.),\n"
    f"                              lamps_dark=not (cs.leftBlinker or cs.rightBlinker))  # [{PATCH_MARKER}_V0512_LAMPS_DARK]"
)

BPOL_LAMPS_OLD = """  def update(self, now, mode, valid, cue, direction, atc_type, desire, lane=None, *, speed=0., angle=0., heading=0., distance=None, position=None, target=None,
             travel=None, use_travel=False, pressed=False, torque=0.):
    if use_travel:
      result = self.journey.update(now, mode, valid, cue, direction, atc_type,
        travel=travel, distance=distance, speed=speed, angle=angle, heading=heading,
        pressed=pressed, torque=torque, target=target)"""

BPOL_LAMPS_NEW = f"""  def update(self, now, mode, valid, cue, direction, atc_type, desire, lane=None, *, speed=0., angle=0., heading=0., distance=None, position=None, target=None,
             travel=None, use_travel=False, pressed=False, torque=0., lamps_dark=True):  # [{PATCH_MARKER}_V0512_LAMPS_DARK]
    if use_travel:
      result = self.journey.update(now, mode, valid, cue, direction, atc_type,
        travel=travel, distance=distance, speed=speed, angle=angle, heading=heading,
        pressed=pressed, torque=torque, target=target, lamps_dark=lamps_dark)"""

BTJ_INIT_OLD = """class TurnJourney:
  def __init__(self):
    self.cue = None
    self.mode = None
    self.active = None
    self.pending = None
    self.reason = 'idle'
    self.cancelled_until = 0."""

BTJ_INIT_NEW = f"""PENDING_LAMP_WAIT_S = 3.5  # [{PATCH_MARKER}_V0512_PENDING_WAIT] EV9 BCM afterglow wait cap

class TurnJourney:
  def __init__(self):
    self.cue = None
    self.mode = None
    self.active = None
    self.pending = None
    self.pending_wait_since = None
    self.reason = 'idle'
    self.cancelled_until = 0."""

BTJ_UPD_OLD = """  def update(self, now, mode, valid, cue, direction, atc_type, *, travel, distance, speed, angle,
             heading, pressed, torque, target=None, cancelled=False):
    previous, self.cue = self.cue, cue
    changed, self.mode = self.mode != mode, mode
    if (not valid or not mode or changed or travel is None or heading is None or cancelled or
        not all(math.isfinite(v) for v in (now, cue, speed, angle, heading, torque, travel[1]))):
      self.active, self.pending, self.reason = None, None, 'inputs'
      return None
    fresh = (previous is not None and cue != previous and 0 <= now-cue < .35 and
             direction in ('left', 'right') and atc_type == 'turn '+direction and
             distance is not None and math.isfinite(distance) and 0 <= distance <= 250 and
             now >= self.cancelled_until)
    if fresh:
      if self.active is None:
        self.start(now, direction, distance, travel, heading, target)
      else:
        a = self.active
        next_turn = travel[1]+distance
        same_target = (a['target'] is not None and target is not None and a['target'] == target)
        # Repeated audio for the same approach must not keep pushing the end away.
        if not same_target and next_turn > a['turn']+10:
          # Preserve a separate next cue, including consecutive same-side turns.
          # Returning the wheel completes this turn, then hands over without
          # replaying a tap for a same-direction continuation.
          self.pending = (direction, next_turn, target)"""

BTJ_UPD_NEW = f"""  def update(self, now, mode, valid, cue, direction, atc_type, *, travel, distance, speed, angle,
             heading, pressed, torque, target=None, cancelled=False, lamps_dark=True):  # [{PATCH_MARKER}_V0512_WAIT_LAMP_DARK]
    previous, self.cue = self.cue, cue
    changed, self.mode = self.mode != mode, mode
    if (not valid or not mode or changed or travel is None or heading is None or cancelled or
        not all(math.isfinite(v) for v in (now, cue, speed, angle, heading, torque, travel[1]))):
      self.active, self.pending, self.pending_wait_since, self.reason = None, None, None, 'inputs'
      return None
    fresh = (previous is not None and cue != previous and 0 <= now-cue < .35 and
             direction in ('left', 'right') and atc_type == 'turn '+direction and
             distance is not None and math.isfinite(distance) and 0 <= distance <= 250 and
             now >= self.cancelled_until)
    if fresh:
      if self.active is None and lamps_dark:
        self.start(now, direction, distance, travel, heading, target)
        self.pending_wait_since = None
      elif self.active is None:
        self.pending = (direction, travel[1]+distance, target)
        self.pending_wait_since = now
      else:
        a = self.active
        next_turn = travel[1]+distance
        same_target = (a['target'] is not None and target is not None and a['target'] == target)
        # Repeated audio for the same approach must not keep pushing the end away.
        if not same_target and next_turn > a['turn']+10:
          # Preserve a separate next cue, including consecutive same-side turns.
          # Returning the wheel completes this turn, then hands over without
          # replaying a tap for a same-direction continuation.
          self.pending = (direction, next_turn, target)
          self.pending_wait_since = None
    if self.active is None and self.pending is not None:
      next_direction, next_turn, next_target = self.pending
      if self.pending_wait_since is None:
        self.pending_wait_since = now
      rem = next_turn - travel[1]
      if (now - self.pending_wait_since > PENDING_LAMP_WAIT_S or
          atc_type != 'turn ' + next_direction or now < self.cancelled_until or not (-30 < rem <= 250)):
        self.pending, self.pending_wait_since, self.reason = None, None, 'pending_expired'
      elif lamps_dark:
        self.pending, self.pending_wait_since = None, None
        self.start(now, next_direction, rem, travel, heading, next_target)
      else:
        self.reason = 'waiting_lamp_dark'
        return None"""

BTJ_RET_OLD = """    if returned or expired:
      self.active, self.reason = None, 'completed'
      if self.pending:
        next_direction, next_turn, next_target = self.pending
        self.pending = None
        if -30 < next_turn-travel[1] <= 250:
          self.start(now, next_direction, next_turn-travel[1], travel, heading, next_target)"""

BTJ_RET_NEW = f"""    if returned or expired:  # [{PATCH_MARKER}_V0512_RET_LAMP_DARK]
      self.active, self.reason = None, 'completed'
      if self.pending:
        next_direction, next_turn, next_target = self.pending
        rem = next_turn - travel[1]
        if -30 < rem <= 250 and atc_type == 'turn ' + next_direction:
          if lamps_dark:
            self.pending, self.pending_wait_since = None, None
            self.start(now, next_direction, rem, travel, heading, next_target)
          else:
            self.pending_wait_since = now
            self.reason = 'waiting_lamp_dark'
        else:
          self.pending, self.pending_wait_since = None, None"""

CARSTATE_4DC_INIT_OLD = """    if CP.carFingerprint == CAR.GENESIS_GV80_PE:
      self.navi_ramp_msg = LEGACY_NAVI_RAMP_4DC_MSG"""
CARSTATE_4DC_INIT_NEW = f"""    if CP.carFingerprint in (CAR.GENESIS_GV80_PE, CAR.KIA_EV9):  # [{PATCH_MARKER}_V0512_4DC_INIT]
      self.navi_ramp_msg = LEGACY_NAVI_RAMP_4DC_MSG"""

CARSTATE_4DC_MSGS_OLD = """      if CP.carFingerprint == CAR.GENESIS_GV80_PE:
        msgs.append((LEGACY_NAVI_RAMP_4DC_MSG, math.nan))
        alt_msgs.append((CANFD_NAVI_STATUS_MSG, math.nan))"""
CARSTATE_4DC_MSGS_NEW = f"""      if CP.carFingerprint == CAR.GENESIS_GV80_PE:
        msgs.append((LEGACY_NAVI_RAMP_4DC_MSG, math.nan))
        alt_msgs.append((CANFD_NAVI_STATUS_MSG, math.nan))
      elif CP.carFingerprint == CAR.KIA_EV9:  # [{PATCH_MARKER}_V0512_4DC_MSGS]
        msgs.append((LEGACY_NAVI_RAMP_4DC_MSG, math.nan))"""

CARSTATE_4DC_ADDR_OLD = """    if CP.carFingerprint == CAR.GENESIS_GV80_PE:
      nav_addresses += (0x4DC,)"""
CARSTATE_4DC_ADDR_NEW = f"""    if CP.carFingerprint in (CAR.GENESIS_GV80_PE, CAR.KIA_EV9):  # [{PATCH_MARKER}_V0512_4DC_ADDR]
      nav_addresses += (0x4DC,)"""

# ---------------------------------------------------------------------------
# 6. EV9 v0.5.2.0 Driving Stability Patches (486-seg + KovaPilot audited)
#    (a) W6: carrot_serv.py _apply_speed_source_gas_floor Fix A+B
#    (b) 0x1FA: carstate.py Bus 0 CLUSTER_SPEED_LIMIT.SPEED_LIMIT_1 fallback
#    (c) W7: radar_motion/controller.py Strict Cut-out Guard G3+ (v_lead>=4.0)
# ---------------------------------------------------------------------------
CSERV_W6_OLD = """    elif source == "bump":
      if self.gas_override_speed <= 0:
        if speed_event_gas_rising and desired_speed < v_ego_kph:
          self.gas_override_speed = v_ego_kph
      elif CS.gasPressed:
        self.gas_override_speed = max(v_ego_kph, self.gas_override_speed)
    elif CS.gasPressed and not self.gas_pressed_state:"""

CSERV_W6_NEW = f"""    elif source in ("bump", "hda_atc", "atc"):  # [{PATCH_MARKER}_V0520_W6_GAS_FLOOR]
      if self.gas_override_speed <= 0:
        if speed_event_gas_rising and desired_speed < v_ego_kph:
          self.gas_override_speed = v_ego_kph
      elif CS.gasPressed:
        self.gas_override_speed = max(v_ego_kph, self.gas_override_speed)
      elif (source in ("hda_atc", "atc") and self.xTurnInfo in (1, 2) and
            0 < self.xDistToTurn <= 100):
        self.gas_override_speed = 0
    elif CS.gasPressed and not self.gas_pressed_state:"""

CARSTATE_4DC_MSGS_V0520 = f"""      if CP.carFingerprint == CAR.GENESIS_GV80_PE:
        msgs.append((LEGACY_NAVI_RAMP_4DC_MSG, math.nan))
        alt_msgs.append((CANFD_NAVI_STATUS_MSG, math.nan))
      elif CP.carFingerprint == CAR.KIA_EV9:  # [{PATCH_MARKER}_V0520_4DC_ISLW_MSGS]
        msgs.append((LEGACY_NAVI_RAMP_4DC_MSG, math.nan))
        msgs.append(("CLUSTER_SPEED_LIMIT", math.nan))"""

def apply_carstate_ev9_msgs(text: str) -> tuple[str, str]:
    marker = f"[{PATCH_MARKER}_V0520_4DC_ISLW_MSGS]"
    if marker in text:
        return text, "already"
    if CARSTATE_4DC_MSGS_NEW in text:
        return text.replace(CARSTATE_4DC_MSGS_NEW, CARSTATE_4DC_MSGS_V0520, 1), "applied"
    if CARSTATE_4DC_MSGS_OLD in text:
        return text.replace(CARSTATE_4DC_MSGS_OLD, CARSTATE_4DC_MSGS_V0520, 1), "applied"
    raise RuntimeError("Anchor not found for navi:carstate_4dc_islw_msgs")

CARSTATE_ISLW_OLD = """    elif (self.CP.carFingerprint == CAR.GENESIS_GV80_PE and self.is_metric and ret.speedLimit == 0 and
          self._pv5_navi_message_fresh(cp, cp_alt, CANFD_NAVI_STATUS_MSG, 0x380, 24)):
      # A-CAN 0x380/24B byte 12 carries cluster speed limit (km/h) as fallback when 0x4A3 reports 0.
      status_limit = cp_alt.dat.get(0x380, b"")[12]
      if 0 < status_limit < 255:
        ret.speedLimit = status_limit"""

CARSTATE_ISLW_NEW = f"""    elif (self.CP.carFingerprint == CAR.GENESIS_GV80_PE and self.is_metric and ret.speedLimit == 0 and
          self._pv5_navi_message_fresh(cp, cp_alt, CANFD_NAVI_STATUS_MSG, 0x380, 24)):
      # A-CAN 0x380/24B byte 12 carries cluster speed limit (km/h) as fallback when 0x4A3 reports 0.
      status_limit = cp_alt.dat.get(0x380, b"")[12]
      if 0 < status_limit < 255:
        ret.speedLimit = status_limit
    elif (self.CP.carFingerprint == CAR.KIA_EV9 and self.is_metric and ret.speedLimit == 0 and
          "CLUSTER_SPEED_LIMIT" in cp.vl):  # [{PATCH_MARKER}_V0520_ISLW_1FA]
      islw_limit = int(cp.vl["CLUSTER_SPEED_LIMIT"]["SPEED_LIMIT_1"])
      if 0 < islw_limit < 127:
        ret.speedLimit = islw_limit"""

RADAR_W7_REJECT_OLD = """    self._forced_scc_previous = (time_s, scc)
    beside, in_lane = _forced_scc_lateral_evidence(scc, points, path, vision, model)"""

RADAR_W7_REJECT_NEW = f"""    self._forced_scc_previous = (time_s, scc)
    # [{PATCH_MARKER}_V0520_W7_CUTOUT_SCC_GUARD] Strict G3+ (d>=20m, v_lead>=4.0m/s, 1.5s cutout, vis_clear, fr_beside)
    _recent_co = getattr(self, "_recent_cutout", None)
    if scc.d_rel >= 20.0 and not _lane_change_active(model) and _recent_co is not None:
      _scc_v_lead = getattr(scc, "v_lead", None)
      if _scc_v_lead is None:
        _vel = getattr(model, "velocity", None) if model is not None else None
        _vx = getattr(_vel, "x", None) if _vel is not None else None
        _scc_v_lead = (float(_vx[0]) + scc.v_rel) if (_vx is not None and len(_vx) > 0) else 0.0
      co_t, co_d, co_y, co_dp = _recent_co
      if (_scc_v_lead >= 4.0 and 0.0 <= time_s - co_t <= 1.5 and abs(scc.d_rel - co_d) <= 4.0 and
          abs(co_y) >= 1.8 and abs(co_dp) >= 2.0):
        vis_clear = not (
          vision is not None and vision.probability >= 0.35 and
          abs(vision.d_rel - scc.d_rel) <= max(5.0, scc.d_rel * 0.25) and
          abs(vision.y_rel) <= 2.2
        )
        fr_supp = _scc_physical_support(
          scc, (p for p in points if p.source == "frontRadar"), path, require_path=False,
        )
        fr_beside = (
          fr_supp is None or (
            abs(fr_supp.y_rel) >= 1.75 and
            abs(project_to_model_path(path, fr_supp.d_rel, fr_supp.y_rel).d_path) >= 1.75
          )
        )
        if vis_clear and fr_beside and not any(
          p.source == "frontRadar" and abs(p.d_rel - scc.d_rel) <= 4.0 and abs(p.y_rel) < 1.75
          for p in points
        ):
          self.forced_scc_rejected_s = time_s
          return True
    beside, in_lane = _forced_scc_lateral_evidence(scc, points, path, vision, model)"""

RADAR_W7_UPDATE_OLD = """    if primary_match is None and self.enable_radar_tracks == 3:
      # Mode 3 tries front-radar/vision first, then SCC unless physical lateral
      # evidence identifies an adjacent car. Vision remains the final fallback.
      primary_match = unconditional_scc_match(points)
      if primary_match is not None and self._reject_forced_scc(primary_match.point, points, path, vision, model, time_s):
        primary_match = None
      elif primary_match is None:
        self.forced_scc_rejected_s = None
        self._forced_scc_previous = None
    else:
      self.forced_scc_rejected_s = None
      self._forced_scc_previous = None"""

RADAR_W7_UPDATE_NEW = f"""    if primary_match is None and self.enable_radar_tracks == 3:
      # [{PATCH_MARKER}_V0520_W7_CUTOUT_TRACK] Catch cutout from just-dropped frontRadar primary lead
      _last_fl = getattr(self, "_last_front_lead", None)
      if _last_fl is not None and 0.0 <= time_s - _last_fl[0] <= 0.5:
        _fl_tid = _last_fl[1]
        for _p in points:
          if _p.source == "frontRadar" and _p.track_id == _fl_tid:
            _p_dp = project_to_model_path(path, _p.d_rel, _p.y_rel).d_path
            if abs(_p.y_rel) >= 1.8 and abs(_p_dp) >= 2.0:
              self._recent_cutout = (time_s, _p.d_rel, _p.y_rel, _p_dp)
            break
      # Mode 3 tries front-radar/vision first, then SCC unless physical lateral
      # evidence identifies an adjacent car. Vision remains the final fallback.
      primary_match = unconditional_scc_match(points)
      if primary_match is not None and self._reject_forced_scc(primary_match.point, points, path, vision, model, time_s):
        primary_match = None
      elif primary_match is None:
        self.forced_scc_rejected_s = None
        self._forced_scc_previous = None
    else:
      if primary_match is not None and primary_match.point.source == "frontRadar":
        _pt = primary_match.point
        _pt_dp = project_to_model_path(path, _pt.d_rel, _pt.y_rel).d_path
        self._last_front_lead = (time_s, _pt.track_id, _pt.d_rel, _pt.y_rel, _pt_dp)
        if abs(_pt.y_rel) >= 1.8 and abs(_pt_dp) >= 2.0:
          self._recent_cutout = (time_s, _pt.d_rel, _pt.y_rel, _pt_dp)
      self.forced_scc_rejected_s = None
      self._forced_scc_previous = None"""

RADAR_W7_REJECT_V0521 = f"""    self._forced_scc_previous = (time_s, scc)
    # [{PATCH_MARKER}_V0521_W7_CUTOUT_SCC_GUARD] Strict G3+ (2.0s track + direct fr_beside>=1.50/1.60, d>=20m, v_lead>=4.0)
    if scc.d_rel >= 20.0 and not _lane_change_active(model):
      _scc_v_lead = getattr(scc, "v_lead", None)
      if _scc_v_lead is None:
        _vel = getattr(model, "velocity", None) if model is not None else None
        _vx = getattr(_vel, "x", None) if _vel is not None else None
        _scc_v_lead = (float(_vx[0]) + scc.v_rel) if (_vx is not None and len(_vx) > 0) else 0.0
      if _scc_v_lead >= 4.0:
        vis_clear = not (
          vision is not None and vision.probability >= 0.35 and
          abs(vision.d_rel - scc.d_rel) <= max(5.0, scc.d_rel * 0.25) and
          abs(vision.y_rel) <= 2.2
        )
        if vis_clear:
          fr_supp = _scc_physical_support(
            scc, (p for p in points if p.source == "frontRadar"), path, require_path=False,
          )
          _fr_dp = abs(project_to_model_path(path, fr_supp.d_rel, fr_supp.y_rel).d_path) if fr_supp is not None else None
          _recent_co = getattr(self, "_recent_cutout", None)
          _co_hit = False
          if _recent_co is not None:
            co_t, co_d, co_y, co_dp = _recent_co
            if (0.0 <= time_s - co_t <= 1.5 and abs(scc.d_rel - co_d) <= 4.0 and
                abs(co_y) >= 1.8 and abs(co_dp) >= 2.0):
              _co_beside = (fr_supp is None or (abs(fr_supp.y_rel) >= 1.75 and _fr_dp >= 1.75))
              if _co_beside and not any(
                p.source == "frontRadar" and abs(p.d_rel - scc.d_rel) <= 4.0 and abs(p.y_rel) < 1.75
                for p in points
              ):
                _co_hit = True
          _direct_beside = (
            fr_supp is not None and
            abs(fr_supp.y_rel) >= 1.50 and _fr_dp >= 1.60 and
            not any(
              p.source == "frontRadar" and abs(p.d_rel - scc.d_rel) <= 4.0 and abs(p.y_rel) < 1.50
              for p in points
            )
          )
          if _co_hit or _direct_beside:
            self.forced_scc_rejected_s = time_s
            return True
    beside, in_lane = _forced_scc_lateral_evidence(scc, points, path, vision, model)"""

RADAR_W7_UPDATE_V0521 = f"""    if primary_match is None and self.enable_radar_tracks == 3:
      # [{PATCH_MARKER}_V0521_W7_CUTOUT_TRACK] Catch cutout from just-dropped frontRadar primary lead (2.0s window)
      _last_fl = getattr(self, "_last_front_lead", None)
      if _last_fl is not None and 0.0 <= time_s - _last_fl[0] <= 2.0:
        _fl_tid = _last_fl[1]
        for _p in points:
          if _p.source == "frontRadar" and _p.track_id == _fl_tid:
            _p_dp = project_to_model_path(path, _p.d_rel, _p.y_rel).d_path
            if abs(_p.y_rel) >= 1.8 and abs(_p_dp) >= 2.0:
              self._recent_cutout = (time_s, _p.d_rel, _p.y_rel, _p_dp)
            break
      # Mode 3 tries front-radar/vision first, then SCC unless physical lateral
      # evidence identifies an adjacent car. Vision remains the final fallback.
      primary_match = unconditional_scc_match(points)
      if primary_match is not None and self._reject_forced_scc(primary_match.point, points, path, vision, model, time_s):
        primary_match = None
      elif primary_match is None:
        self.forced_scc_rejected_s = None
        self._forced_scc_previous = None
    else:
      if primary_match is not None and primary_match.point.source == "frontRadar":
        _pt = primary_match.point
        _pt_dp = project_to_model_path(path, _pt.d_rel, _pt.y_rel).d_path
        self._last_front_lead = (time_s, _pt.track_id, _pt.d_rel, _pt.y_rel, _pt_dp)
        if abs(_pt.y_rel) >= 1.8 and abs(_pt_dp) >= 2.0:
          self._recent_cutout = (time_s, _pt.d_rel, _pt.y_rel, _pt_dp)
      self.forced_scc_rejected_s = None
      self._forced_scc_previous = None"""

def apply_radar_w7_reject(text: str) -> tuple[str, str]:
    marker = f"[{PATCH_MARKER}_V0521_W7_CUTOUT_SCC_GUARD]"
    if marker in text:
        return text, "already"
    if RADAR_W7_REJECT_NEW in text:
        return text.replace(RADAR_W7_REJECT_NEW, RADAR_W7_REJECT_V0521, 1), "applied"
    if RADAR_W7_REJECT_OLD in text:
        return text.replace(RADAR_W7_REJECT_OLD, RADAR_W7_REJECT_V0521, 1), "applied"
    raise RuntimeError("Anchor not found for radar:w7_cutout_scc_guard")

def apply_radar_w7_update(text: str) -> tuple[str, str]:
    marker = f"[{PATCH_MARKER}_V0521_W7_CUTOUT_TRACK]"
    if marker in text:
        return text, "already"
    if RADAR_W7_UPDATE_NEW in text:
        return text.replace(RADAR_W7_UPDATE_NEW, RADAR_W7_UPDATE_V0521, 1), "applied"
    if RADAR_W7_UPDATE_OLD in text:
        return text.replace(RADAR_W7_UPDATE_OLD, RADAR_W7_UPDATE_V0521, 1), "applied"
    raise RuntimeError("Anchor not found for radar:w7_cutout_track")



DBC_4DC_BLOCK = """
BO_ 1244 NEW_MSG_4DC: 8 XXX
 SG_ PROSHORT_OFFSET : 0|13@1+ (1,0) [0|8191] "m" XXX
 SG_ PROSHORT_PATH_INDEX : 13|6@1+ (1,0) [0|63] "" XXX
 SG_ PROSHORT_CYCLIC_COUNTER : 19|2@1+ (1,0) [0|3] "" XXX
 SG_ PROSHORT_ACCURACY : 21|2@1+ (1,0) [0|3] "" XXX
 SG_ PROSHORT_DISTANCE : 23|10@1+ (1,0) [0|1023] "" XXX
 SG_ PROSHORT_VALUE_0 : 33|10@1+ (1,0) [0|1023] "" XXX
 SG_ PROSHORT_VALUE_1 : 43|10@1+ (1,0) [0|1023] "" XXX
 SG_ PROSHORT_PROFILE_TYPE : 53|5@1+ (1,0) [0|31] "" XXX
"""


def apply_dbc_4dc(text: str) -> tuple[str, str]:
    if "BO_ 1244 NEW_MSG_4DC:" in text:
        return text, "already"
    sep = "" if text.endswith("\n") else "\n"
    return text + sep + DBC_4DC_BLOCK, "applied"

# ---------------------------------------------------------------------------
# 9. EV9 v0.5.2.2: P1 Consecutive Turn Double-Kill + P4-A Left Turn +5 + P4-B Corner-Exit Accel
# ---------------------------------------------------------------------------
DESIRE_P1_OLD = """    # 충돌 시 ATC 무효
    self.atc_lamp_conflict = BLINKER_NONE
    if driver_blinker_state != BLINKER_NONE and atc_blinker_state != BLINKER_NONE and driver_blinker_state != atc_blinker_state:
      atc_blinker_state = BLINKER_NONE
      self.atc_active = 2
      if self.carrot_lane_change_count == 0 and not self._auto_app_direction:
        self.atc_lamp_conflict = driver_blinker_state

    atc_desire_enabled = atc_blinker_state in (BLINKER_LEFT, BLINKER_RIGHT)
    if self.tesla_auto_signals and self._auto_app_direction and self.lane_change_state not in (
      LaneChangeState.off, LaneChangeState.preLaneChange
    ):
      # The FSM now owns execution. Keep the side for torque cancellation, not a second request.
      atc_desire_enabled = False

    # blinker_ignore
    if driver_blinker_state == BLINKER_NONE:
      self.blinker_ignore = False
    if self.blinker_ignore:
      atc_blinker_state = BLINKER_NONE
      atc_desire_enabled = False

    # 타입 변경 1프레임 무시
    if self.atc_type != atc_type and not (self.tesla_auto_signals and self._auto_app_direction):
      atc_desire_enabled = False
    self.atc_type = atc_type"""

DESIRE_P1_NEW = f"""    # 충돌 시 ATC 무효  # [{PATCH_MARKER}_V0522_P1_STALE_CONFLICT]
    _ev9_prev_drv = getattr(self, "_ev9_prev_driver_blinker", BLINKER_NONE)
    _ev9_stale_blk = getattr(self, "_ev9_stale_conflict_blinker", BLINKER_NONE)
    if driver_blinker_state == BLINKER_NONE or driver_blinker_state != _ev9_stale_blk:
      _ev9_stale_blk = BLINKER_NONE
    self.atc_lamp_conflict = BLINKER_NONE
    if driver_blinker_state != BLINKER_NONE and atc_blinker_state != BLINKER_NONE and driver_blinker_state != atc_blinker_state:
      if _ev9_stale_blk == driver_blinker_state or (self.atc_type != atc_type and _ev9_prev_drv == driver_blinker_state):
        _ev9_stale_blk = driver_blinker_state
        atc_blinker_state = BLINKER_NONE
      else:
        atc_blinker_state = BLINKER_NONE
        self.atc_active = 2
        if self.carrot_lane_change_count == 0 and not self._auto_app_direction:
          self.atc_lamp_conflict = driver_blinker_state
    self._ev9_prev_driver_blinker = driver_blinker_state
    self._ev9_stale_conflict_blinker = _ev9_stale_blk

    atc_desire_enabled = atc_blinker_state in (BLINKER_LEFT, BLINKER_RIGHT)
    if self.tesla_auto_signals and self._auto_app_direction and self.lane_change_state not in (
      LaneChangeState.off, LaneChangeState.preLaneChange
    ):
      # The FSM now owns execution. Keep the side for torque cancellation, not a second request.
      atc_desire_enabled = False

    # blinker_ignore
    if driver_blinker_state == BLINKER_NONE:
      self.blinker_ignore = False
    if self.blinker_ignore:
      atc_blinker_state = BLINKER_NONE
      atc_desire_enabled = False

    # 타입 변경 1프레임 무시
    if self.atc_type != atc_type and not (self.tesla_auto_signals and self._auto_app_direction):
      atc_desire_enabled = False
    self.atc_type = atc_type"""

BLINK_TBT_P1_OLD = """    if str(getattr(model.meta, 'desire', 'none')) in ('turnLeft', 'turnRight'):
      return self.cancel('turn_started')"""

BLINK_TBT_P1_NEW = f"""    if str(getattr(model.meta, 'desire', 'none')) == 'turnRight':  # [{PATCH_MARKER}_V0522_P1_TBT_DIR]
      return self.cancel('turn_started')"""

CSERV_P4A_LEFT_OLD = """    turn_info_mapping = {
        1: {"type": "turn left", "speed": turn_speed, "dist": turn_dist_for_speed, "start": start_fork_dist},
        2: {"type": "turn right", "speed": turn_speed, "dist": turn_dist_for_speed, "start": start_fork_dist},"""

CSERV_P4A_LEFT_NEW = f"""    left_turn_speed = min(turn_speed + 5, 35) if (x_turn_info == 1 and not controlled_access and turn_speed > 0) else turn_speed  # [{PATCH_MARKER}_V0522_P4A_LEFT_TURN_SPD]
    turn_info_mapping = {{
        1: {{"type": "turn left", "speed": left_turn_speed, "dist": turn_dist_for_speed, "start": start_fork_dist}},
        2: {{"type": "turn right", "speed": turn_speed, "dist": turn_dist_for_speed, "start": start_fork_dist}},"""

TURN_ACCEL_P4B_OLD = """def limit_accel_in_turns(v_ego, curvature, a_target, a_lat_max, safety_ratio=0.70, min_v=0.1,
                         *, model_msg=None, v_cruise=None, current_curvature=0.0):
  \"\"\"Cap positive acceleration using current and upcoming combined acceleration.

  At each upcoming road distance s, a candidate constant acceleration a gives
  v(s)^2 = v_ego^2 + 2*a*s, capped at cruise speed (never below current speed).
  Require a^2 + (v(s)^2 * curvature(s))^2 <= (a_lat_max*safety_ratio)^2.
  Solving for a avoids the launch deadlock caused by assuming full acceleration
  first and then forbidding all acceleration because of its predicted speed.
  Also taper the normal acceleration allowance by the fraction of the squared
  lateral budget remaining. This reserves comfort margin before the circular
  combined-acceleration boundary becomes binding.
  Braking and jerk/actuator response remain the longitudinal planner's job.
  \"\"\"
  if v_ego < min_v or a_lat_max <= 0.0 or a_target[1] <= 0.0:
    return list(a_target)

  total_accel = abs(a_lat_max) * safety_ratio
  curvatures = [abs(c) for c in (curvature, current_curvature) if math.isfinite(c)]
  lateral_accel = v_ego**2 * max(curvatures, default=0.0)
  maximum = min(a_target[1], math.sqrt(max(0.0, total_accel**2 - lateral_accel**2)))
  if model_msg is not None and total_accel > 0.0:
    maximum = min(maximum, a_target[1] * max(0.0, 1.0 - (lateral_accel / total_accel)**2))
  # Future geometry can only tighten this ceiling. Avoid decoding/interpolating
  # the full path when the current curve already forbids positive acceleration.
  if maximum <= 0.0:
    return [a_target[0], maximum]
  preview = _preview_curvatures(model_msg, v_ego, a_target[1]) if model_msg is not None else None
  if preview is None:
    return [a_target[0], maximum]

  distance, curve = preview
  cruise_squared = max(v_ego, v_cruise)**2 if v_cruise is not None and math.isfinite(v_cruise) else math.inf
  ego_squared = v_ego**2
  total_squared = total_accel**2

  def feasible(accel):
    speed_squared = np.minimum(ego_squared + 2.0 * accel * distance, cruise_squared)
    # Both limits tighten monotonically with lateral acceleration, so checking
    # its largest value covers every path point without two boolean arrays.
    peak_lateral = float(np.max(speed_squared * curve))
    lateral_squared = peak_lateral * peak_lateral
    return (accel**2 + lateral_squared <= total_squared and
            accel <= a_target[1] * (1.0 - lateral_squared / total_squared))"""

TURN_ACCEL_P4B_NEW = f"""def limit_accel_in_turns(v_ego, curvature, a_target, a_lat_max, safety_ratio=0.70, min_v=0.1,
                         *, model_msg=None, v_cruise=None, current_curvature=0.0, corner_exit=False):  # [{PATCH_MARKER}_V0522_P4B_CORNER_EXIT]
  \"\"\"Cap positive acceleration using current and upcoming combined acceleration.

  At each upcoming road distance s, a candidate constant acceleration a gives
  v(s)^2 = v_ego^2 + 2*a*s, capped at cruise speed (never below current speed).
  Require a^2 + (v(s)^2 * curvature(s))^2 <= (a_lat_max*safety_ratio)^2.
  Solving for a avoids the launch deadlock caused by assuming full acceleration
  first and then forbidding all acceleration because of its predicted speed.
  Also taper the normal acceleration allowance by the fraction of the squared
  lateral budget remaining. This reserves comfort margin before the circular
  combined-acceleration boundary becomes binding.
  Braking and jerk/actuator response remain the longitudinal planner's job.
  \"\"\"
  if v_ego < min_v or a_lat_max <= 0.0 or a_target[1] <= 0.0:
    return list(a_target)

  preview = _preview_curvatures(model_msg, v_ego, a_target[1]) if model_msg is not None else None
  _exit_active = False
  if corner_exit and preview is not None and math.isfinite(current_curvature) and abs(current_curvature) >= 0.004:
    _p_dist, _p_curve = preview
    _far = _p_curve[_p_dist >= 5.0]
    if _far.size == 0 or float(np.max(_far)) < abs(current_curvature) * 0.90:
      _exit_active = True

  _eff_ratio = max(safety_ratio, 0.85) if _exit_active else safety_ratio
  total_accel = abs(a_lat_max) * _eff_ratio
  curvatures = [abs(c) for c in (curvature, current_curvature) if math.isfinite(c)]
  lateral_accel = v_ego**2 * max(curvatures, default=0.0)
  maximum = min(a_target[1], math.sqrt(max(0.0, total_accel**2 - lateral_accel**2)))
  if model_msg is not None and total_accel > 0.0 and not _exit_active:
    maximum = min(maximum, a_target[1] * max(0.0, 1.0 - (lateral_accel / total_accel)**2))
  # Future geometry can only tighten this ceiling. Avoid decoding/interpolating
  # the full path when the current curve already forbids positive acceleration.
  if maximum <= 0.0:
    return [a_target[0], maximum]
  if preview is None:
    return [a_target[0], maximum]

  distance, curve = preview
  cruise_squared = max(v_ego, v_cruise)**2 if v_cruise is not None and math.isfinite(v_cruise) else math.inf
  ego_squared = v_ego**2
  total_squared = total_accel**2

  def feasible(accel):
    speed_squared = np.minimum(ego_squared + 2.0 * accel * distance, cruise_squared)
    # Both limits tighten monotonically with lateral acceleration, so checking
    # its largest value covers every path point without two boolean arrays.
    peak_lateral = float(np.max(speed_squared * curve))
    lateral_squared = peak_lateral * peak_lateral
    if _exit_active:
      return accel**2 + lateral_squared <= total_squared
    return (accel**2 + lateral_squared <= total_squared and
            accel <= a_target[1] * (1.0 - lateral_squared / total_squared))"""

LP_P4B_OLD = """      accel_limits_turns = limit_accel_in_turns(
        v_ego, curvature_future, accel_limits, a_lat_max,
        model_msg=sm['modelV2'], v_cruise=v_cruise,
        current_curvature=sm['controlsState'].curvature,
      )"""

LP_P4B_NEW = f"""      _ev9_cs = sm['carState']  # [{PATCH_MARKER}_V0522_P4B_CORNER_EXIT]
      _ev9_ctrl = sm['controlsState']
      _ev9_cc = float(_ev9_ctrl.curvature)
      _ev9_str = float(_ev9_cs.steeringAngleDeg)
      _ev9_sr = float(_ev9_cs.steeringRateDeg)
      _ev9_ls = _ev9_ctrl.lateralControlState
      _ev9_sat = bool(getattr(getattr(_ev9_ls, _ev9_ls.which(), None), 'saturated', False))
      _ev9_corner_exit = (
        bool(_ev9_cs.cruiseState.enabled) and not bool(_ev9_cs.brakePressed) and not bool(_ev9_cs.gasPressed)
        and 15.0 <= abs(_ev9_str) <= 180.0
        and (_ev9_str * _ev9_sr) < 0.0 and abs(_ev9_sr) >= 8.0
        and abs(_ev9_cc) >= 0.004 and abs(curvature_future) < abs(_ev9_cc) * 0.85
        and not _ev9_sat and (v_ego * v_ego * abs(_ev9_cc)) <= 1.80
      )
      accel_limits_turns = limit_accel_in_turns(
        v_ego, curvature_future, accel_limits, a_lat_max,
        model_msg=sm['modelV2'], v_cruise=v_cruise,
        current_curvature=_ev9_cc,
        corner_exit=_ev9_corner_exit,
      )"""




# ==============================================================================
# v0.5.2.3: Q2 (Opposite-dir turn_disable_count 10s -> 3.0s + |str|<45deg)
#           Q3 (School zone 200m flat 30 -> distance-proportional ramp)
# ==============================================================================

DESIRE_Q2_INIT_OLD = """    self.desire_disable_count = 0
    self.turn_disable_count = 0
    self.turn_sequence = TurnSequence()"""

DESIRE_Q2_INIT_NEW = f"""    self.desire_disable_count = 0
    self.turn_disable_count = 0
    self.turn_disable_dir = 0  # [{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT_INIT]
    self.turn_sequence = TurnSequence()"""

DESIRE_Q2_CHECK_OLD = """    if maneuver_type == "turn" and abs(carstate.steeringAngleDeg) > 80 and orientation_rate_future < orientation_rate:
      self.turn_disable_count = int(10.0 / DT_MDL)
    else:
      self.turn_disable_count = max(0, self.turn_disable_count - 1)"""

DESIRE_Q2_CHECK_NEW = f"""    if maneuver_type == "turn" and abs(carstate.steeringAngleDeg) > 80 and orientation_rate_future < orientation_rate:
      self.turn_disable_count = int(10.0 / DT_MDL)
      self.turn_disable_dir = 1 if carstate.steeringAngleDeg > 0 else -1  # [{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT_CHK]
    else:
      self.turn_disable_count = max(0, self.turn_disable_count - 1)
      if self.turn_disable_count == 0:
        self.turn_disable_dir = 0"""

DESIRE_Q2_TURN_OLD = """        confirmed = (successor and atc_enabled and atc_st == blinker_state and
                     blinker_state == (BLINKER_LEFT if successor == 'left' else BLINKER_RIGHT) and
                     carrotMan.atcType == 'turn ' + successor)
        if self.turn_disable_count > 0 and not confirmed:
          self.turn_direction = TurnDirection.none
          self.lane_change_direction = LaneChangeDirection.none
        else:
          self.turn_direction = TurnDirection.turnLeft if blinker_state == BLINKER_LEFT else TurnDirection.turnRight
          self.lane_change_direction = self.turn_direction"""

DESIRE_Q2_TURN_NEW = f"""        confirmed = (successor and atc_enabled and atc_st == blinker_state and
                     blinker_state == (BLINKER_LEFT if successor == 'left' else BLINKER_RIGHT) and
                     carrotMan.atcType == 'turn ' + successor)
        _ev9_opp_dir = 1 if blinker_state == BLINKER_LEFT else (-1 if blinker_state == BLINKER_RIGHT else 0)  # [{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT]
        _ev9_opp_atc = ("turn left" if _ev9_opp_dir == 1 else "turn right") if _ev9_opp_dir != 0 else ""
        _ev9_opp_confirmed = (
          (not confirmed) and atc_enabled and atc_st == blinker_state and
          carrotMan.atcType == _ev9_opp_atc and
          getattr(self, "turn_disable_dir", 0) != 0 and
          _ev9_opp_dir == -self.turn_disable_dir and
          self.turn_disable_count <= int(7.0 / DT_MDL) and
          abs(carstate.steeringAngleDeg) < 45.0
        )
        if _ev9_opp_confirmed:
          self.turn_disable_count = 0
          self.turn_disable_dir = 0
        if self.turn_disable_count > 0 and not (confirmed or _ev9_opp_confirmed):
          self.turn_direction = TurnDirection.none
          self.lane_change_direction = LaneChangeDirection.none
        else:
          self.turn_direction = TurnDirection.turnLeft if blinker_state == BLINKER_LEFT else TurnDirection.turnRight
          self.lane_change_direction = self.turn_direction"""

CSERV_Q3_SCHOOL_OLD = """  def _vehicle_school_zone_speed(self, CS):
    return 30 if self._vehicle_school_zone_enabled(CS) else 250"""

CSERV_Q3_SCHOOL_NEW = f"""  def _vehicle_school_zone_speed(self, CS):  # [{PATCH_MARKER}_V0523_Q3_SCHOOL_RAMP]
    if not self._vehicle_school_zone_enabled(CS):
      return 250
    _lm_dist = float(getattr(CS, "speedLimitDistance", 0.0) or 0.0)
    if 50.0 < _lm_dist <= 250.0:
      return self.calculate_current_speed(_lm_dist, 30, self.autoNaviSpeedCtrlEnd, self.autoNaviSpeedDecelRate)
    return 30"""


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
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/hud_renderer.py",
            [
                ("hud:kova_wheel_init", lambda t: insert_after(t, HUD_WHEEL_INIT_ANCHOR, HUD_WHEEL_INIT_ADD, f"[{PATCH_MARKER}_V04_KOVA_WHEEL_INIT]")),
                ("hud:kova_wheel_draw", lambda t: replace_once(t, HUD_WHEEL_ICON_OLD, HUD_WHEEL_ICON_NEW, f"[{PATCH_MARKER}_V04_KOVA_WHEEL_DRAW]")),
                ("hud:hide_speed_bg", lambda t: replace_once(t, HUD_SPEED_BG_OLD, HUD_SPEED_BG_NEW, f"[{PATCH_MARKER}_V042_HIDE_SPEED_BG]")),
                ("hud:hide_gap", lambda t: replace_once(t, HUD_GAP_OLD, HUD_GAP_NEW, f"[{PATCH_MARKER}_V042_HIDE_GAP]")),
                ("hud:hide_gear_box", lambda t: replace_once(t, HUD_GEAR_BOX_OLD, HUD_GEAR_BOX_NEW, f"[{PATCH_MARKER}_V043_HIDE_GEAR_BOX]")),
                ("hud:hide_mode_text", lambda t: replace_once(t, HUD_MODE_TEXT_OLD, HUD_MODE_TEXT_NEW, f"[{PATCH_MARKER}_V044_HIDE_MODE_TEXT]")),
                ("hud:hide_decel_badge", lambda t: replace_once(t, HUD_DECEL_BADGE_OLD, HUD_DECEL_BADGE_NEW, f"[{PATCH_MARKER}_V045_HIDE_DECEL_BADGE]")),
                ("hud:hide_curve_badge", lambda t: replace_once(t, HUD_CURVE_BADGE_OLD, HUD_CURVE_BADGE_NEW, f"[{PATCH_MARKER}_V0507_HIDE_CURVE_BADGE]")),
                ("hud:hide_speed_anim", lambda t: replace_once(t, HUD_SPEED_ANIM_OLD, HUD_SPEED_ANIM_NEW, f"[{PATCH_MARKER}_V0507_HIDE_SPEED_ANIM]")),
                ("hud:hide_junction_badge", lambda t: replace_once(t, HUD_JUNCTION_BADGE_OLD, HUD_JUNCTION_BADGE_NEW, f"[{PATCH_MARKER}_V0507_HIDE_JUNCTION_BADGE]")),
                ("hud:hide_indicator_badge", lambda t: replace_once(t, HUD_INDICATOR_BADGE_OLD, HUD_INDICATOR_BADGE_NEW, f"[{PATCH_MARKER}_V0507_HIDE_INDICATOR_BADGE]")),
                ("hud:hide_cur_speed", lambda t: replace_once(t, HUD_CUR_SPEED_OLD, HUD_CUR_SPEED_NEW, f"[{PATCH_MARKER}_V047_HIDE_CUR_SPEED]")),
                ("hud:hide_set_speed", lambda t: replace_once(t, HUD_SET_SPEED_OLD, HUD_SET_SPEED_NEW, f"[{PATCH_MARKER}_V047_HIDE_SET_SPEED]")),
                ("hud:navi_icon_br", lambda t: replace_once(t, HUD_NAVI_POS_COLOR_OLD, HUD_NAVI_POS_COLOR_NEW, f"[{PATCH_MARKER}_V0491_NAVI_ICON]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/alert_renderer.py",
            [
                ("alert:line_height", lambda t: replace_once(t, ALERT_LH_OLD, ALERT_LH_NEW, f"[{PATCH_MARKER}_V046_ALERT_LH]")),
                ("alert:shorten_text1", lambda t: replace_once(t, ALERT_TEXT1_OLD, ALERT_TEXT1_NEW, f"[{PATCH_MARKER}_V046_ALERT_SHORT]")),
                ("alert:line_gap", lambda t: replace_once(t, ALERT_GAP_OLD, ALERT_GAP_NEW, f"[{PATCH_MARKER}_V046_ALERT_GAP]")),
                ("alert:kova_margin", lambda t: replace_once(t, ALERT_KOVA_MARGIN_OLD, ALERT_KOVA_MARGIN_NEW, f"[{PATCH_MARKER}_V0508_ALERT_MARGIN]")),
                ("alert:kova_width", lambda t: replace_once(t, ALERT_KOVA_WIDTH_OLD, ALERT_KOVA_WIDTH_NEW, f"[{PATCH_MARKER}_V0508_ALERT_WIDTH]")),
                ("alert:kova_offroad_reset", lambda t: replace_once(t, ALERT_KOVA_OFFROAD_OLD, ALERT_KOVA_OFFROAD_NEW, f"[{PATCH_MARKER}_V0508_OFFROAD_RESET]")),
                ("alert:kova_title_fit", lambda t: replace_once(t, ALERT_KOVA_TITLE_OLD, ALERT_KOVA_TITLE_NEW, f"[{PATCH_MARKER}_V0508_KOVA_ALERT_FIT]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py",
            [
                ("ui:fullscreen_road", lambda t: replace_once(t, ARV_FULLSCREEN_OLD, ARV_FULLSCREEN_NEW, f"[{PATCH_MARKER}_V0481_FULLSCREEN]")),
                ("ui:fade_full_width", lambda t: replace_once(t, ARV_FADE_FULL_OLD, ARV_FADE_FULL_NEW, f"[{PATCH_MARKER}_V0481_FADE_FULL]")),
                ("ui:hide_dm_icon", lambda t: replace_once(t, ARV_HIDE_DM_OLD, ARV_HIDE_DM_NEW, f"[{PATCH_MARKER}_V04_HIDE_DM_ICON]")),
                ("ui:clock_init", lambda t: insert_after(t, ARV_CLOCK_INIT_ANCHOR, ARV_CLOCK_INIT_ADD, f"[{PATCH_MARKER}_V049_CLOCK_INIT]")),
                ("ui:clock_mouse", lambda t: replace_once(t, ARV_CLOCK_MOUSE_OLD, ARV_CLOCK_MOUSE_NEW, f"[{PATCH_MARKER}_V049_CLOCK_MOUSE]")),
                ("ui:clock_render", lambda t: replace_once(t, ARV_CLOCK_RENDER_OLD, ARV_CLOCK_RENDER_NEW, f"[{PATCH_MARKER}_V049_CLOCK_RENDER]")),
                ("ui:hide_vision_bsd", lambda t: replace_once(t, ARV_HIDE_VISION_BSD_OLD, ARV_HIDE_VISION_BSD_NEW, f"[{PATCH_MARKER}_V0507_HIDE_VISION_BSD]")),
                ("ui:kova_alert_wheel", lambda t: replace_once(t, ARV_KOVA_ALERT_WHEEL_OLD, ARV_KOVA_ALERT_WHEEL_NEW, f"[{PATCH_MARKER}_V0508_KOVA_ALERT_WHEEL]")),
                ("ui:clock_hide_obd", lambda t: replace_once(t, ARV_CLOCK_OBD_OLD, ARV_CLOCK_OBD_NEW, f"[{PATCH_MARKER}_V049_CLOCK_HIDE_OBD]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/traffic_light.py",
            [
                ("tl:margin_18", lambda t: replace_once(t, TL_POS_OLD, TL_POS_NEW, f"[{PATCH_MARKER}_V0491_TL_MARGIN]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/confidence_ball.py",
            [
                ("cb:translucent_circle", lambda t: replace_once(t, CB_GRAD_OLD, CB_GRAD_NEW, f"[{PATCH_MARKER}_V0492_CB_ALPHA]")),
                ("cb:hide_confidence_ball", lambda t: replace_once(t, CB_Y_OLD, CB_Y_NEW, f"[{PATCH_MARKER}_V0503_HIDE_CB]")),
                ("cb:margin_x_18", lambda t: replace_once(t, CB_X_OLD, CB_X_NEW, f"[{PATCH_MARKER}_V0491_CB_X]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/model_renderer.py",
            [
                ("model:hide_lead_box", lambda t: replace_once(t, MODEL_LEAD_BOX_OLD, MODEL_LEAD_BOX_NEW, f"[{PATCH_MARKER}_V047_HIDE_LEAD_BOX]")),
                ("model:ll_width", lambda t: replace_once(t, MODEL_LL_WIDTH_OLD, MODEL_LL_WIDTH_NEW, f"[{PATCH_MARKER}_V048_LL_WIDTH]")),
                ("model:ll_alpha", lambda t: replace_once(t, MODEL_LL_ALPHA_OLD, MODEL_LL_ALPHA_NEW, f"[{PATCH_MARKER}_V048_LL_ALPHA]")),
                ("model:can_alpha", lambda t: replace_once(t, MODEL_CAN_ALPHA_OLD, MODEL_CAN_ALPHA_NEW, f"[{PATCH_MARKER}_V048_CAN_ALPHA]")),
                ("model:road_edge_coral", lambda t: replace_once(t, MODEL_RE_CORAL_OLD, MODEL_RE_CORAL_NEW, f"[{PATCH_MARKER}_V048_ROAD_EDGE_CORAL]")),
            ],
        ),
        (
            repo / "openpilot/system/manager/process_config.py",
            [
                ("mcan:process_config", lambda t: replace_once(t, PROC_MCAN_OLD, PROC_MCAN_NEW, f"[{PATCH_MARKER}_V05_MCAN]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/carrot/carrot_serv.py",
            [
                ("mcan:carrot_serv_tbt", apply_cserv_mcan),
                ("mcan:carrot_serv_fork_speed", apply_cserv_fork_speed),
                ("mcan:carrot_serv_uturn_pocket", lambda t: replace_once(t, CSERV_UTURN_OLD, CSERV_UTURN_NEW, f"[{PATCH_MARKER}_V0512_UTURN_POCKET]")),
                ("atc:carrot_serv_w6_gas_floor", lambda t: replace_once(t, CSERV_W6_OLD, CSERV_W6_NEW, f"[{PATCH_MARKER}_V0520_W6_GAS_FLOOR]")),
                ("atc:carrot_serv_p4a_left_spd", lambda t: replace_once(t, CSERV_P4A_LEFT_OLD, CSERV_P4A_LEFT_NEW, f"[{PATCH_MARKER}_V0522_P4A_LEFT_TURN_SPD]")),
                ("long:carrot_serv_q3_school", lambda t: replace_once(t, CSERV_Q3_SCHOOL_OLD, CSERV_Q3_SCHOOL_NEW, f"[{PATCH_MARKER}_V0523_Q3_SCHOOL_RAMP]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/selfdrived/selfdrived.py",
            [
                ("blinker:direct_turn", lambda t: replace_once(t, SD_DIRECT_TURN_OLD, SD_DIRECT_TURN_NEW, f"[{PATCH_MARKER}_V0512_DIRECT_TURN]")),
            ],
        ),
        (
            repo / "tools/jetlink/blink_source.py",
            [
                ("blinker:source_lamps_dark", lambda t: replace_once(t, BSRC_LAMPS_OLD, BSRC_LAMPS_NEW, f"[{PATCH_MARKER}_V0512_LAMPS_DARK]")),
            ],
        ),
        (
            repo / "tools/jetlink/blink_policy.py",
            [
                ("blinker:policy_lamps_dark", lambda t: replace_once(t, BPOL_LAMPS_OLD, BPOL_LAMPS_NEW, f"[{PATCH_MARKER}_V0512_LAMPS_DARK]")),
            ],
        ),
        (
            repo / "tools/jetlink/blink_turn_journey.py",
            [
                ("blinker:journey_init", lambda t: replace_once(t, BTJ_INIT_OLD, BTJ_INIT_NEW, f"[{PATCH_MARKER}_V0512_PENDING_WAIT]")),
                ("blinker:journey_wait", lambda t: replace_once(t, BTJ_UPD_OLD, BTJ_UPD_NEW, f"[{PATCH_MARKER}_V0512_WAIT_LAMP_DARK]")),
                ("blinker:journey_ret", lambda t: replace_once(t, BTJ_RET_OLD, BTJ_RET_NEW, f"[{PATCH_MARKER}_V0512_RET_LAMP_DARK]")),
            ],
        ),
        (
            repo / "opendbc_repo/opendbc/dbc/hyundai_canfd_generated.dbc",
            [
                ("navi:dbc_4dc", apply_dbc_4dc),
            ],
        ),
        (
            repo / "opendbc_repo/opendbc/car/hyundai/carstate.py",
            [
                ("navi:carstate_4dc_init", lambda t: replace_once(t, CARSTATE_4DC_INIT_OLD, CARSTATE_4DC_INIT_NEW, f"[{PATCH_MARKER}_V0512_4DC_INIT]")),
                ("navi:carstate_4dc_islw_msgs", apply_carstate_ev9_msgs),
                ("navi:carstate_4dc_addr", lambda t: replace_once(t, CARSTATE_4DC_ADDR_OLD, CARSTATE_4DC_ADDR_NEW, f"[{PATCH_MARKER}_V0512_4DC_ADDR]")),
                ("navi:carstate_islw_1fa", lambda t: replace_once(t, CARSTATE_ISLW_OLD, CARSTATE_ISLW_NEW, f"[{PATCH_MARKER}_V0520_ISLW_1FA]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/carrot/radar_motion/controller.py",
            [
                ("radar:w7_cutout_scc_guard", apply_radar_w7_reject),
                ("radar:w7_cutout_track", apply_radar_w7_update),
            ],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/desire_helper.py",
            [
                ("atc:desire_p1_stale_conflict", lambda t: replace_once(t, DESIRE_P1_OLD, DESIRE_P1_NEW, f"[{PATCH_MARKER}_V0522_P1_STALE_CONFLICT]")),
                ("atc:desire_q2_lockout_init", lambda t: replace_once(t, DESIRE_Q2_INIT_OLD, DESIRE_Q2_INIT_NEW, f"[{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT_INIT]")),
                ("atc:desire_q2_lockout_chk", lambda t: replace_once(t, DESIRE_Q2_CHECK_OLD, DESIRE_Q2_CHECK_NEW, f"[{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT_CHK]")),
                ("atc:desire_q2_lockout_rel", lambda t: replace_once(t, DESIRE_Q2_TURN_OLD, DESIRE_Q2_TURN_NEW, f"[{PATCH_MARKER}_V0523_Q2_TURN_LOCKOUT]")),
            ],
        ),
        (
            repo / "tools/jetlink/blink_tbt.py",
            [
                ("blinker:tbt_p1_right_only", lambda t: replace_once(t, BLINK_TBT_P1_OLD, BLINK_TBT_P1_NEW, f"[{PATCH_MARKER}_V0522_P1_TBT_DIR]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/turn_accel.py",
            [
                ("long:turn_accel_p4b_exit", lambda t: replace_once(t, TURN_ACCEL_P4B_OLD, TURN_ACCEL_P4B_NEW, f"[{PATCH_MARKER}_V0522_P4B_CORNER_EXIT]")),
            ],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/longitudinal_planner.py",
            [
                ("long:lp_p4b_corner_exit", lambda t: replace_once(t, LP_P4B_OLD, LP_P4B_NEW, f"[{PATCH_MARKER}_V0522_P4B_CORNER_EXIT]")),
            ],
        ),
    ]



# ---------------------------------------------------------------------------
# EV9 Custom Boot Spinner (536x240 OLED, pure UI, auto-fallback to stock)
# ---------------------------------------------------------------------------
EV9_BOOT_MARKER = '# [EV9_BOOT_SPINNER_V4]'
EV9_BOOT_V5_MARKER = '# [EV9_BOOT_SPINNER_V5]'
EV9_BOOT_V3_MARKER = '# [EV9_BOOT_SPINNER_V3]'
EV9_BOOT_V2_MARKER = '# [EV9_BOOT_SPINNER_V2]'
EV9_BOOT_V1_MARKER = '# [EV9_BOOT_SPINNER_V1]'
EV9_SPINNER_IMPORT_OLD = 'import pyray as rl\nimport select\nimport sys'
EV9_SPINNER_IMPORT_NEW = 'import os\nimport pyray as rl\nimport select\nimport sys'
EV9_SPINNER_INIT_OLD = 'class Spinner(Widget):\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    start_ip_monitor()'
EV9_SPINNER_INIT_NEW = 'class Spinner(Widget):\n  # [EV9_BOOT_SPINNER_V4]\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    self._ev9_frames: list[bytes] = []\n    self._ev9_durations: list[float] = []\n    self._ev9_tex = None\n    self._ev9_idx = 0\n    self._ev9_elapsed = 0.0\n    self._ev9_display_prog = 0.0\n    self._ev9_breathe_t = 0.0\n    self._ev9_peak_idx = 54\n    self._ev9_start_idx = 6\n    self._init_ev9_boot_anim()\n    start_ip_monitor()\n\n  def _log_ev9_boot(self, msg: str):\n    try:\n      with open("/tmp/ev9_boot_spinner.log", "a", encoding="utf-8") as f:\n        f.write(msg + "\\n")\n    except Exception:\n      pass\n\n  def _upload_ev9_frame(self, data: bytes):\n    buf = rl.ffi.from_buffer("unsigned char[]", data)\n    rl.update_texture(self._ev9_tex, rl.ffi.cast("void *", buf))\n\n  def _init_ev9_boot_anim(self):\n    if gui_app.big_ui():\n      self._log_ev9_boot("skip: big_ui=True")\n      return\n    here = os.path.dirname(os.path.abspath(__file__))\n    candidates = [\n      os.path.normpath(os.path.join(here, "..", "..", "selfdrive", "assets", "ev9_boot_spinner.gif")),\n      os.path.join(BASEDIR, "openpilot", "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      os.path.join(BASEDIR, "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      "/data/carrot_patch/ev9_boot_spinner.gif",\n    ]\n    gif_path = next((p for p in candidates if os.path.exists(p)), None)\n    if not gif_path:\n      self._log_ev9_boot(f"skip: gif not found in {candidates}")\n      return\n    try:\n      from PIL import Image\n      im = Image.open(gif_path)\n      frames = []\n      durations = []\n      n = getattr(im, "n_frames", 1)\n      for i in range(n):\n        im.seek(i)\n        rgba = im.convert("RGBA")\n        if rgba.size != (536, 240):\n          rgba = rgba.resize((536, 240), Image.Resampling.LANCZOS)\n        frames.append(rgba.tobytes())\n        durations.append(max(0.02, im.info.get("duration", 50) / 1000.0))\n      if frames:\n        img = rl.gen_image_color(536, 240, rl.BLACK)\n        rl.image_format(img, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)\n        self._ev9_tex = rl.load_texture_from_image(img)\n        rl.unload_image(img)\n        self._upload_ev9_frame(frames[0])\n        self._ev9_frames = frames\n        self._ev9_durations = durations\n        self._ev9_start_idx = min(6, max(0, len(frames) - 1))\n        self._ev9_peak_idx = min(max(self._ev9_start_idx, int(round(len(frames) * 0.64))), len(frames) - 1)\n        self._log_ev9_boot(f"ok: loaded {len(frames)} frames (sync {self._ev9_start_idx}..{self._ev9_peak_idx}) from {gif_path}")\n    except Exception as exc:\n      self._log_ev9_boot(f"error: {type(exc).__name__}: {exc}")\n      self._ev9_frames = []\n      self._ev9_durations = []\n      self._ev9_tex = None'
EV9_SPINNER_INIT_V5 = 'class Spinner(Widget):\n  # [EV9_BOOT_SPINNER_V5]\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    self._ev9_frames: list[bytes] = []\n    self._ev9_durations: list[float] = []\n    self._ev9_tex = None\n    self._ev9_idx = 0\n    self._ev9_elapsed = 0.0\n    self._ev9_display_prog = 0.0\n    self._ev9_boot_t = 0.0\n    self._ev9_breathe_t = 0.0\n    self._ev9_peak_idx = 54\n    self._ev9_start_idx = 6\n    self._init_ev9_boot_anim()\n    start_ip_monitor()\n\n  def _log_ev9_boot(self, msg: str):\n    try:\n      with open("/tmp/ev9_boot_spinner.log", "a", encoding="utf-8") as f:\n        f.write(msg + "\\n")\n    except Exception:\n      pass\n\n  def _upload_ev9_frame(self, data: bytes):\n    buf = rl.ffi.from_buffer("unsigned char[]", data)\n    rl.update_texture(self._ev9_tex, rl.ffi.cast("void *", buf))\n\n  def _init_ev9_boot_anim(self):\n    if gui_app.big_ui():\n      self._log_ev9_boot("skip: big_ui=True")\n      return\n    here = os.path.dirname(os.path.abspath(__file__))\n    candidates = [\n      os.path.normpath(os.path.join(here, "..", "..", "selfdrive", "assets", "ev9_boot_spinner.gif")),\n      os.path.join(BASEDIR, "openpilot", "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      os.path.join(BASEDIR, "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      "/data/carrot_patch/ev9_boot_spinner.gif",\n    ]\n    gif_path = next((p for p in candidates if os.path.exists(p)), None)\n    if not gif_path:\n      self._log_ev9_boot(f"skip: gif not found in {candidates}")\n      return\n    try:\n      from PIL import Image\n      im = Image.open(gif_path)\n      frames = []\n      durations = []\n      n = getattr(im, "n_frames", 1)\n      for i in range(n):\n        im.seek(i)\n        rgba = im.convert("RGBA")\n        if rgba.size != (536, 240):\n          rgba = rgba.resize((536, 240), Image.Resampling.LANCZOS)\n        frames.append(rgba.tobytes())\n        durations.append(max(0.02, im.info.get("duration", 50) / 1000.0))\n      if frames:\n        img = rl.gen_image_color(536, 240, rl.BLACK)\n        rl.image_format(img, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)\n        self._ev9_tex = rl.load_texture_from_image(img)\n        rl.unload_image(img)\n        self._upload_ev9_frame(frames[0])\n        self._ev9_frames = frames\n        self._ev9_durations = durations\n        self._ev9_start_idx = min(6, max(0, len(frames) - 1))\n        self._ev9_peak_idx = min(max(self._ev9_start_idx, int(round(len(frames) * 0.64))), len(frames) - 1)\n        self._log_ev9_boot(f"ok: loaded {len(frames)} frames (sync {self._ev9_start_idx}..{self._ev9_peak_idx}) from {gif_path}")\n    except Exception as exc:\n      self._log_ev9_boot(f"error: {type(exc).__name__}: {exc}")\n      self._ev9_frames = []\n      self._ev9_durations = []\n      self._ev9_tex = None'
EV9_SPINNER_INIT_V3 = 'class Spinner(Widget):\n  # [EV9_BOOT_SPINNER_V3]\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    self._ev9_frames: list[bytes] = []\n    self._ev9_durations: list[float] = []\n    self._ev9_tex = None\n    self._ev9_idx = 0\n    self._ev9_elapsed = 0.0\n    self._init_ev9_boot_anim()\n    start_ip_monitor()\n\n  def _log_ev9_boot(self, msg: str):\n    try:\n      with open("/tmp/ev9_boot_spinner.log", "a", encoding="utf-8") as f:\n        f.write(msg + "\\n")\n    except Exception:\n      pass\n\n  def _upload_ev9_frame(self, data: bytes):\n    buf = rl.ffi.from_buffer("unsigned char[]", data)\n    rl.update_texture(self._ev9_tex, rl.ffi.cast("void *", buf))\n\n  def _init_ev9_boot_anim(self):\n    if gui_app.big_ui():\n      self._log_ev9_boot("skip: big_ui=True")\n      return\n    here = os.path.dirname(os.path.abspath(__file__))\n    candidates = [\n      os.path.normpath(os.path.join(here, "..", "..", "selfdrive", "assets", "ev9_boot_spinner.gif")),\n      os.path.join(BASEDIR, "openpilot", "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      os.path.join(BASEDIR, "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      "/data/carrot_patch/ev9_boot_spinner.gif",\n    ]\n    gif_path = next((p for p in candidates if os.path.exists(p)), None)\n    if not gif_path:\n      self._log_ev9_boot(f"skip: gif not found in {candidates}")\n      return\n    try:\n      from PIL import Image\n      im = Image.open(gif_path)\n      frames = []\n      durations = []\n      n = getattr(im, "n_frames", 1)\n      for i in range(n):\n        im.seek(i)\n        rgba = im.convert("RGBA")\n        if rgba.size != (536, 240):\n          rgba = rgba.resize((536, 240), Image.Resampling.LANCZOS)\n        frames.append(rgba.tobytes())\n        durations.append(max(0.02, im.info.get("duration", 50) / 1000.0))\n      if frames:\n        img = rl.gen_image_color(536, 240, rl.BLACK)\n        rl.image_format(img, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)\n        self._ev9_tex = rl.load_texture_from_image(img)\n        rl.unload_image(img)\n        self._upload_ev9_frame(frames[0])\n        self._ev9_frames = frames\n        self._ev9_durations = durations\n        self._log_ev9_boot(f"ok: loaded {len(frames)} frames from {gif_path}")\n    except Exception as exc:\n      self._log_ev9_boot(f"error: {type(exc).__name__}: {exc}")\n      self._ev9_frames = []\n      self._ev9_durations = []\n      self._ev9_tex = None'
EV9_SPINNER_INIT_V2 = 'class Spinner(Widget):\n  # [EV9_BOOT_SPINNER_V2]\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    self._ev9_frames: list[bytes] = []\n    self._ev9_durations: list[float] = []\n    self._ev9_tex = None\n    self._ev9_idx = 0\n    self._ev9_elapsed = 0.0\n    self._init_ev9_boot_anim()\n    start_ip_monitor()\n\n  def _log_ev9_boot(self, msg: str):\n    try:\n      with open("/tmp/ev9_boot_spinner.log", "a", encoding="utf-8") as f:\n        f.write(msg + "\\n")\n    except Exception:\n      pass\n\n  def _upload_ev9_frame(self, data: bytes):\n    try:\n      rl.update_texture(self._ev9_tex, data)\n    except Exception:\n      rl.update_texture(self._ev9_tex, rl.ffi.from_buffer("unsigned char[]", data))\n\n  def _init_ev9_boot_anim(self):\n    if gui_app.big_ui():\n      self._log_ev9_boot("skip: big_ui=True")\n      return\n    here = os.path.dirname(os.path.abspath(__file__))\n    candidates = [\n      os.path.normpath(os.path.join(here, "..", "..", "selfdrive", "assets", "ev9_boot_spinner.gif")),\n      os.path.join(BASEDIR, "openpilot", "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      os.path.join(BASEDIR, "selfdrive", "assets", "ev9_boot_spinner.gif"),\n      "/data/carrot_patch/ev9_boot_spinner.gif",\n    ]\n    gif_path = next((p for p in candidates if os.path.exists(p)), None)\n    if not gif_path:\n      self._log_ev9_boot(f"skip: gif not found in {candidates}")\n      return\n    try:\n      from PIL import Image\n      im = Image.open(gif_path)\n      frames = []\n      durations = []\n      n = getattr(im, "n_frames", 1)\n      for i in range(n):\n        im.seek(i)\n        rgba = im.convert("RGBA")\n        if rgba.size != (536, 240):\n          rgba = rgba.resize((536, 240), Image.Resampling.LANCZOS)\n        frames.append(rgba.tobytes())\n        durations.append(max(0.02, im.info.get("duration", 50) / 1000.0))\n      if frames:\n        img = rl.gen_image_color(536, 240, rl.BLACK)\n        rl.image_format(img, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)\n        self._ev9_tex = rl.load_texture_from_image(img)\n        rl.unload_image(img)\n        self._upload_ev9_frame(frames[0])\n        self._ev9_frames = frames\n        self._ev9_durations = durations\n        self._log_ev9_boot(f"ok: loaded {len(frames)} frames from {gif_path}")\n    except Exception as exc:\n      self._log_ev9_boot(f"error: {type(exc).__name__}: {exc}")\n      self._ev9_frames = []\n      self._ev9_durations = []\n      self._ev9_tex = None'
EV9_SPINNER_INIT_V1 = 'class Spinner(Widget):\n  # [EV9_BOOT_SPINNER_V1]\n  def __init__(self):\n    super().__init__()\n    self._comma_texture = gui_app.texture("img_spinner_comma.png", TEXTURE_SIZE, TEXTURE_SIZE)\n    self._spinner_texture = gui_app.texture("img_spinner_track.png", TEXTURE_SIZE, TEXTURE_SIZE, alpha_premultiply=True)\n    self._rotation = 0.0\n    self._progress: int | None = None\n    self._status_line = ""\n    self._wrapped_lines: list[str] = []\n    self._ev9_frames: list[bytes] = []\n    self._ev9_durations: list[float] = []\n    self._ev9_tex = None\n    self._ev9_idx = 0\n    self._ev9_elapsed = 0.0\n    self._init_ev9_boot_anim()\n    start_ip_monitor()\n\n  def _init_ev9_boot_anim(self):\n    if gui_app.big_ui():\n      return\n    gif_path = os.path.join(BASEDIR, "selfdrive", "assets", "ev9_boot_spinner.gif")\n    if not os.path.exists(gif_path):\n      return\n    try:\n      from PIL import Image\n      im = Image.open(gif_path)\n      frames = []\n      durations = []\n      n = getattr(im, "n_frames", 1)\n      for i in range(n):\n        im.seek(i)\n        rgba = im.convert("RGBA")\n        if rgba.size != (536, 240):\n          rgba = rgba.resize((536, 240), Image.Resampling.LANCZOS)\n        frames.append(rgba.tobytes())\n        durations.append(max(0.02, im.info.get("duration", 50) / 1000.0))\n      if frames:\n        img = rl.gen_image_color(536, 240, rl.BLACK)\n        rl.image_format(img, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)\n        self._ev9_tex = rl.load_texture_from_image(img)\n        rl.unload_image(img)\n        rl.update_texture(self._ev9_tex, frames[0])\n        self._ev9_frames = frames\n        self._ev9_durations = durations\n    except Exception:\n      self._ev9_frames = []\n      self._ev9_durations = []\n      self._ev9_tex = None'
EV9_SPINNER_RENDER_OLD = '  def _render(self, rect: rl.Rectangle):\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'
EV9_SPINNER_RENDER_NEW = '  def _render_ev9_boot(self, rect: rl.Rectangle):\n    dt = rl.get_frame_time()\n    n = len(self._ev9_frames)\n    if n > 1:\n      if self._progress is not None:\n        # Smoothly glide display progress toward actual boot progress (0..100)\n        target_p = float(clamp(self._progress, 0, 100))\n        if target_p > self._ev9_display_prog:\n          self._ev9_display_prog += (target_p - self._ev9_display_prog) * min(1.0, dt * 3.5)\n        else:\n          self._ev9_display_prog = target_p\n        if abs(target_p - self._ev9_display_prog) < 0.25:\n          self._ev9_display_prog = target_p\n\n        if self._ev9_display_prog < 96.0:\n          frac = self._ev9_display_prog / 96.0\n          new_idx = int(round(self._ev9_start_idx + frac * (self._ev9_peak_idx - self._ev9_start_idx)))\n        else:\n          # Near completion: hold full-bright with subtle glow breathe (no fade-out to black)\n          self._ev9_breathe_t += dt\n          lo = max(self._ev9_start_idx, self._ev9_peak_idx - 2)\n          hi = min(n - 1, self._ev9_peak_idx + 12)\n          span = max(1, hi - lo)\n          pos = (self._ev9_breathe_t * 10.0) % (2 * span)\n          new_idx = lo + int(pos if pos <= span else 2 * span - pos)\n\n        new_idx = max(0, min(n - 1, new_idx))\n        if new_idx != self._ev9_idx:\n          self._ev9_idx = new_idx\n          self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n      else:\n        # No progress bar yet: loop animation normally\n        self._ev9_elapsed += dt\n        dur = self._ev9_durations[self._ev9_idx]\n        while self._ev9_elapsed >= dur:\n          self._ev9_elapsed -= dur\n          self._ev9_idx = (self._ev9_idx + 1) % n\n          dur = self._ev9_durations[self._ev9_idx]\n        self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n\n    rl.draw_texture_pro(\n      self._ev9_tex,\n      rl.Rectangle(0, 0, 536, 240),\n      rl.Rectangle(rect.x, rect.y, rect.width, rect.height),\n      rl.Vector2(0, 0),\n      0.0,\n      rl.WHITE,\n    )\n\n    # Pure EV9 OLED look: no top "no network"/IP label and no status line above progress bar.\n    if self._progress is not None:\n      bar_w = 180.0\n      bar_h = 3.0\n      bar_x = rect.x + (rect.width - bar_w) / 2.0\n      bar_y = rect.y + 218.0\n      rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, bar_w, bar_h), 1.0, 6, rl.Color(58, 58, 58, 255))\n      fill_w = bar_w * (self._ev9_display_prog / 100.0)\n      if fill_w >= 2.0:\n        rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, fill_w, bar_h), 1.0, 6, rl.WHITE)\n    elif self._wrapped_lines:\n      # Keep wrapped fatal error messages visible when no progress bar is shown\n      total_h = len(self._wrapped_lines) * LINE_HEIGHT\n      start_y = rect.y + rect.height - total_h - 14.0\n      rl.draw_rectangle(int(rect.x), int(start_y - 6), int(rect.width), int(total_h + 12), rl.Color(0, 0, 0, 190))\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line,\n                        rl.Vector2(rect.x + rect.width / 2.0 - text_size.x / 2.0, start_y + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)\n\n  def _render(self, rect: rl.Rectangle):\n    if self._ev9_tex is not None and self._ev9_frames:\n      self._render_ev9_boot(rect)\n      return\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'
EV9_SPINNER_RENDER_V5 = '  def _render_ev9_boot(self, rect: rl.Rectangle):\n    dt = rl.get_frame_time()\n    n = len(self._ev9_frames)\n    if n > 1:\n      if self._progress is not None:\n        # Smoothly glide display progress using max(real_progress, eased time progress capped at 88%)\n        self._ev9_boot_t += dt\n        real_p = float(clamp(self._progress, 0, 100))\n        if real_p >= 98.0:\n          target_p = real_p\n        else:\n          ease_p = 88.0 * (self._ev9_boot_t / (self._ev9_boot_t + 3.2))\n          target_p = max(real_p, ease_p)\n        if target_p > self._ev9_display_prog:\n          self._ev9_display_prog += (target_p - self._ev9_display_prog) * min(1.0, dt * 3.5)\n        if abs(target_p - self._ev9_display_prog) < 0.25:\n          self._ev9_display_prog = max(self._ev9_display_prog, target_p)\n        self._ev9_display_prog = min(100.0, self._ev9_display_prog)\n\n        if self._ev9_display_prog < 96.0:\n          frac = self._ev9_display_prog / 96.0\n          new_idx = int(round(self._ev9_start_idx + frac * (self._ev9_peak_idx - self._ev9_start_idx)))\n        else:\n          # Near completion: hold full-bright with subtle glow breathe (no fade-out to black)\n          self._ev9_breathe_t += dt\n          lo = max(self._ev9_start_idx, self._ev9_peak_idx - 2)\n          hi = min(n - 1, self._ev9_peak_idx + 12)\n          span = max(1, hi - lo)\n          pos = (self._ev9_breathe_t * 10.0) % (2 * span)\n          new_idx = lo + int(pos if pos <= span else 2 * span - pos)\n\n        new_idx = max(0, min(n - 1, new_idx))\n        if new_idx != self._ev9_idx:\n          self._ev9_idx = new_idx\n          self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n      else:\n        # No progress bar yet: loop animation normally\n        self._ev9_elapsed += dt\n        dur = self._ev9_durations[self._ev9_idx]\n        while self._ev9_elapsed >= dur:\n          self._ev9_elapsed -= dur\n          self._ev9_idx = (self._ev9_idx + 1) % n\n          dur = self._ev9_durations[self._ev9_idx]\n        self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n\n    rl.draw_texture_pro(\n      self._ev9_tex,\n      rl.Rectangle(0, 0, 536, 240),\n      rl.Rectangle(rect.x, rect.y, rect.width, rect.height),\n      rl.Vector2(0, 0),\n      0.0,\n      rl.WHITE,\n    )\n\n    # Pure EV9 OLED look: no top "no network"/IP label and no status line above progress bar.\n    if self._progress is not None:\n      bar_w = 180.0\n      bar_h = 3.0\n      bar_x = rect.x + (rect.width - bar_w) / 2.0\n      bar_y = rect.y + 218.0\n      rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, bar_w, bar_h), 1.0, 6, rl.Color(58, 58, 58, 255))\n      fill_w = bar_w * (self._ev9_display_prog / 100.0)\n      if fill_w >= 2.0:\n        rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, fill_w, bar_h), 1.0, 6, rl.WHITE)\n    elif self._wrapped_lines:\n      # Keep wrapped fatal error messages visible when no progress bar is shown\n      total_h = len(self._wrapped_lines) * LINE_HEIGHT\n      start_y = rect.y + rect.height - total_h - 14.0\n      rl.draw_rectangle(int(rect.x), int(start_y - 6), int(rect.width), int(total_h + 12), rl.Color(0, 0, 0, 190))\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line,\n                        rl.Vector2(rect.x + rect.width / 2.0 - text_size.x / 2.0, start_y + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)\n\n  def _render(self, rect: rl.Rectangle):\n    if self._ev9_tex is not None and self._ev9_frames:\n      self._render_ev9_boot(rect)\n      return\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'
EV9_SPINNER_RENDER_V3 = '  def _render_ev9_boot(self, rect: rl.Rectangle):\n    dt = rl.get_frame_time()\n    n = len(self._ev9_frames)\n    if n > 1:\n      self._ev9_elapsed += dt\n      dur = self._ev9_durations[self._ev9_idx]\n      while self._ev9_elapsed >= dur:\n        self._ev9_elapsed -= dur\n        self._ev9_idx = (self._ev9_idx + 1) % n\n        dur = self._ev9_durations[self._ev9_idx]\n      self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n\n    rl.draw_texture_pro(\n      self._ev9_tex,\n      rl.Rectangle(0, 0, 536, 240),\n      rl.Rectangle(rect.x, rect.y, rect.width, rect.height),\n      rl.Vector2(0, 0),\n      0.0,\n      rl.WHITE,\n    )\n\n    # Subtle Recovery IP label at top-center\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE * 0.72\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + 6),\n                 ip_scaled_size, 0.0, rl.Color(180, 180, 180, 130))\n\n    # Slim progress bar aligned exactly at y=218..221 (24px top : 24px gap symmetry)\n    if self._progress is not None:\n      bar_w = 180.0\n      bar_h = 3.0\n      bar_x = rect.x + (rect.width - bar_w) / 2.0\n      bar_y = rect.y + 218.0\n      rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, bar_w, bar_h), 1.0, 6, rl.Color(58, 58, 58, 255))\n      fill_w = bar_w * (self._progress / 100.0)\n      if fill_w >= 2.0:\n        rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, fill_w, bar_h), 1.0, 6, rl.WHITE)\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE * 0.8\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        draw_text_ex(status_font, status_line,\n                     rl.Vector2(round(rect.x + rect.width / 2.0 - status_size.x / 2.0), bar_y - 4 - status_size.y),\n                     status_scaled_size, 0.0, rl.Color(210, 210, 210, 210))\n    elif self._wrapped_lines:\n      # Show wrapped boot/error messages clearly with dark translucent pill\n      total_h = len(self._wrapped_lines) * LINE_HEIGHT\n      start_y = rect.y + rect.height - total_h - 14.0\n      rl.draw_rectangle(int(rect.x), int(start_y - 6), int(rect.width), int(total_h + 12), rl.Color(0, 0, 0, 190))\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line,\n                        rl.Vector2(rect.x + rect.width / 2.0 - text_size.x / 2.0, start_y + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)\n\n  def _render(self, rect: rl.Rectangle):\n    if self._ev9_tex is not None and self._ev9_frames:\n      self._render_ev9_boot(rect)\n      return\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'
EV9_SPINNER_RENDER_V2 = '  def _render_ev9_boot(self, rect: rl.Rectangle):\n    dt = rl.get_frame_time()\n    n = len(self._ev9_frames)\n    if n > 1:\n      self._ev9_elapsed += dt\n      dur = self._ev9_durations[self._ev9_idx]\n      while self._ev9_elapsed >= dur:\n        self._ev9_elapsed -= dur\n        self._ev9_idx = (self._ev9_idx + 1) % n\n        dur = self._ev9_durations[self._ev9_idx]\n      self._upload_ev9_frame(self._ev9_frames[self._ev9_idx])\n\n    rl.draw_texture_pro(\n      self._ev9_tex,\n      rl.Rectangle(0, 0, 536, 240),\n      rl.Rectangle(rect.x, rect.y, rect.width, rect.height),\n      rl.Vector2(0, 0),\n      0.0,\n      rl.WHITE,\n    )\n\n    # Subtle Recovery IP label at top-center\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE * 0.72\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + 6),\n                 ip_scaled_size, 0.0, rl.Color(180, 180, 180, 130))\n\n    # Slim progress bar aligned exactly at y=218..221 (24px top : 24px gap symmetry)\n    if self._progress is not None:\n      bar_w = 180.0\n      bar_h = 3.0\n      bar_x = rect.x + (rect.width - bar_w) / 2.0\n      bar_y = rect.y + 218.0\n      rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, bar_w, bar_h), 1.0, 6, rl.Color(58, 58, 58, 255))\n      fill_w = bar_w * (self._progress / 100.0)\n      if fill_w >= 2.0:\n        rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, fill_w, bar_h), 1.0, 6, rl.WHITE)\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE * 0.8\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        draw_text_ex(status_font, status_line,\n                     rl.Vector2(round(rect.x + rect.width / 2.0 - status_size.x / 2.0), bar_y - 4 - status_size.y),\n                     status_scaled_size, 0.0, rl.Color(210, 210, 210, 210))\n    elif self._wrapped_lines:\n      # Show wrapped boot/error messages clearly with dark translucent pill\n      total_h = len(self._wrapped_lines) * LINE_HEIGHT\n      start_y = rect.y + rect.height - total_h - 14.0\n      rl.draw_rectangle(int(rect.x), int(start_y - 6), int(rect.width), int(total_h + 12), rl.Color(0, 0, 0, 190))\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line,\n                        rl.Vector2(rect.x + rect.width / 2.0 - text_size.x / 2.0, start_y + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)\n\n  def _render(self, rect: rl.Rectangle):\n    if self._ev9_tex is not None and self._ev9_frames:\n      self._render_ev9_boot(rect)\n      return\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'
EV9_SPINNER_RENDER_V1 = '  def _render_ev9_boot(self, rect: rl.Rectangle):\n    dt = rl.get_frame_time()\n    n = len(self._ev9_frames)\n    if n > 1:\n      self._ev9_elapsed += dt\n      dur = self._ev9_durations[self._ev9_idx]\n      while self._ev9_elapsed >= dur:\n        self._ev9_elapsed -= dur\n        self._ev9_idx = (self._ev9_idx + 1) % n\n        dur = self._ev9_durations[self._ev9_idx]\n      rl.update_texture(self._ev9_tex, self._ev9_frames[self._ev9_idx])\n\n    rl.draw_texture_pro(\n      self._ev9_tex,\n      rl.Rectangle(0, 0, 536, 240),\n      rl.Rectangle(rect.x, rect.y, rect.width, rect.height),\n      rl.Vector2(0, 0),\n      0.0,\n      rl.WHITE,\n    )\n\n    # Subtle Recovery IP label at top-center\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE * 0.72\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + 6),\n                 ip_scaled_size, 0.0, rl.Color(180, 180, 180, 130))\n\n    # Slim progress bar aligned exactly at y=218..221 (24px top : 24px gap symmetry)\n    if self._progress is not None:\n      bar_w = 180.0\n      bar_h = 3.0\n      bar_x = rect.x + (rect.width - bar_w) / 2.0\n      bar_y = rect.y + 218.0\n      rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, bar_w, bar_h), 1.0, 6, rl.Color(58, 58, 58, 255))\n      fill_w = bar_w * (self._progress / 100.0)\n      if fill_w >= 2.0:\n        rl.draw_rectangle_rounded(rl.Rectangle(bar_x, bar_y, fill_w, bar_h), 1.0, 6, rl.WHITE)\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE * 0.8\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        draw_text_ex(status_font, status_line,\n                     rl.Vector2(round(rect.x + rect.width / 2.0 - status_size.x / 2.0), bar_y - 4 - status_size.y),\n                     status_scaled_size, 0.0, rl.Color(210, 210, 210, 210))\n    elif self._wrapped_lines:\n      # Show wrapped boot/error messages clearly with dark translucent pill\n      total_h = len(self._wrapped_lines) * LINE_HEIGHT\n      start_y = rect.y + rect.height - total_h - 14.0\n      rl.draw_rectangle(int(rect.x), int(start_y - 6), int(rect.width), int(total_h + 12), rl.Color(0, 0, 0, 190))\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line,\n                        rl.Vector2(rect.x + rect.width / 2.0 - text_size.x / 2.0, start_y + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)\n\n  def _render(self, rect: rl.Rectangle):\n    if self._ev9_tex is not None and self._ev9_frames:\n      self._render_ev9_boot(rect)\n      return\n    # Recovery IP label at top-center.\n    ip_label = label_with_port(RECOVERY_PORT)\n    ip_font = gui_app.font(FontWeight.PRETENDARD)\n    ip_scaled_size = IP_FONT_SIZE * FONT_SCALE\n    ip_size = rl.measure_text_ex(ip_font, ip_label, ip_scaled_size, 0.0)\n    ip_x = rect.x + rect.width / 2.0 - ip_size.x / 2.0\n    draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n    draw_text_ex(ip_font, ip_label, rl.Vector2(round(ip_x), rect.y + IP_TOP_MARGIN),\n                 ip_scaled_size, 0.0, rl.Color(230, 230, 230, 235))\n    if self._wrapped_lines:\n      # Calculate total height required for spinner and text\n      spacing = WRAPPED_SPACING\n      total_height = TEXTURE_SIZE + spacing + len(self._wrapped_lines) * LINE_HEIGHT\n      center_y = (rect.height - total_height) / 2.0 + TEXTURE_SIZE / 2.0\n    else:\n      # Center spinner vertically\n      spacing = CENTERED_SPACING\n      center_y = rect.height / 2.0\n    y_pos = center_y + TEXTURE_SIZE / 2.0 + spacing\n\n    center = rl.Vector2(rect.width / 2.0, center_y)\n    spinner_origin = rl.Vector2(TEXTURE_SIZE / 2.0, TEXTURE_SIZE / 2.0)\n    comma_position = rl.Vector2(center.x - TEXTURE_SIZE / 2.0, center.y - TEXTURE_SIZE / 2.0)\n\n    delta_time = rl.get_frame_time()\n    self._rotation = (self._rotation + DEGREES_PER_SECOND * delta_time) % 360.0\n\n    # Draw rotating spinner and static comma logo\n    rl.draw_texture_pro(self._spinner_texture, rl.Rectangle(0, 0, TEXTURE_SIZE, TEXTURE_SIZE),\n                        rl.Rectangle(center.x, center.y, TEXTURE_SIZE, TEXTURE_SIZE),\n                        spinner_origin, self._rotation, rl.WHITE)\n    rl.draw_texture_v(self._comma_texture, comma_position, rl.WHITE)\n\n    # Display the progress bar or text based on user input\n    if self._progress is not None:\n      bar = rl.Rectangle(center.x - PROGRESS_BAR_WIDTH / 2.0, y_pos, PROGRESS_BAR_WIDTH, PROGRESS_BAR_HEIGHT)\n      rl.draw_rectangle_rounded(bar, 1, 10, DARKGRAY)\n\n      bar.width *= self._progress / 100.0\n      rl.draw_rectangle_rounded(bar, 1, 10, rl.WHITE)\n\n      if self._status_line:\n        status_font = gui_app.font(FontWeight.PRETENDARD)\n        status_scaled_size = STATUS_FONT_SIZE * FONT_SCALE\n        status_line = fit_single_line(self._status_line, status_font, status_scaled_size, gui_app.width - MARGIN_H)\n        status_size = rl.measure_text_ex(status_font, status_line, status_scaled_size, 0.0)\n        status_y = y_pos - STATUS_LINE_MARGIN - status_size.y\n        draw_text_ex = getattr(rl, "_orig_draw_text_ex", rl.draw_text_ex)\n        draw_text_ex(status_font, status_line, rl.Vector2(round(center.x - status_size.x / 2), status_y),\n                     status_scaled_size, 0.0, rl.LIGHTGRAY)\n    elif self._wrapped_lines:\n      for i, line in enumerate(self._wrapped_lines):\n        text_size = measure_text_cached(gui_app.font(), line, FONT_SIZE)\n        rl.draw_text_ex(gui_app.font(), line, rl.Vector2(center.x - text_size.x / 2, y_pos + i * LINE_HEIGHT),\n                        FONT_SIZE, 0.0, rl.WHITE)'


def _strip_ev9_prior_if_present(text: str) -> str:
    for mk, rnd, ini in (
        (EV9_BOOT_V5_MARKER, EV9_SPINNER_RENDER_V5, EV9_SPINNER_INIT_V5),
        (EV9_BOOT_V3_MARKER, EV9_SPINNER_RENDER_V3, EV9_SPINNER_INIT_V3),
        (EV9_BOOT_V2_MARKER, EV9_SPINNER_RENDER_V2, EV9_SPINNER_INIT_V2),
        (EV9_BOOT_V1_MARKER, EV9_SPINNER_RENDER_V1, EV9_SPINNER_INIT_V1),
    ):
        if mk in text:
            text = text.replace(rnd, EV9_SPINNER_RENDER_OLD, 1)
            text = text.replace(ini, EV9_SPINNER_INIT_OLD, 1)
            text = text.replace(EV9_SPINNER_IMPORT_NEW, EV9_SPINNER_IMPORT_OLD, 1)
            break
    return text


def apply_ev9_boot_spinner(repo: Path, check_only: bool, changed_py: list[Path]) -> None:
    spinner_py = repo / "openpilot/system/ui/spinner.py"
    src_gif = Path(__file__).resolve().parent / "ev9_boot_spinner.gif"
    dst_gif = repo / "openpilot/selfdrive/assets/ev9_boot_spinner.gif"
    label = "ui:spinner_ev9_boot"

    if not spinner_py.exists():
        print(f"  [{'CHECK' if check_only else 'SKIP'}] {label:28s} -> spinner.py missing (skipped)")
        return
    if not src_gif.is_file():
        print(f"  [{'CHECK' if check_only else 'SKIP'}] {label:28s} -> ev9_boot_spinner.gif missing (skipped)")
        return

    orig = spinner_py.read_text(encoding="utf-8")
    if EV9_BOOT_MARKER in orig:
        if not check_only:
            gif_bytes = src_gif.read_bytes()
            dst_gif.parent.mkdir(parents=True, exist_ok=True)
            if not dst_gif.exists() or dst_gif.read_bytes() != gif_bytes:
                dst_gif.write_bytes(gif_bytes)
                print(f"  [APPLY] {label:28s} -> already applied v4 (gif refreshed)")
            else:
                print(f"  [APPLY] {label:28s} -> already applied v4")
        else:
            print(f"  [CHECK] {label:28s} -> already applied v4")
        return

    base = _strip_ev9_prior_if_present(orig)
    switched = base != orig

    for part, old_s in (
        ("import", EV9_SPINNER_IMPORT_OLD),
        ("init", EV9_SPINNER_INIT_OLD),
        ("render", EV9_SPINNER_RENDER_OLD),
    ):
        if old_s not in base:
            print(f"  [{'CHECK' if check_only else 'SKIP'}] {label:28s} -> anchor mismatch ({part}), keeping stock spinner")
            return

    if check_only:
        print(f"  [CHECK] {label:28s} -> {'ok (switch -> v4)' if switched else 'ok'}")
        return

    updated = base.replace(EV9_SPINNER_IMPORT_OLD, EV9_SPINNER_IMPORT_NEW, 1)
    updated = updated.replace(EV9_SPINNER_INIT_OLD, EV9_SPINNER_INIT_NEW, 1)
    updated = updated.replace(EV9_SPINNER_RENDER_OLD, EV9_SPINNER_RENDER_NEW, 1)
    spinner_py.write_text(updated, encoding="utf-8")
    changed_py.append(spinner_py)

    dst_gif.parent.mkdir(parents=True, exist_ok=True)
    dst_gif.write_bytes(src_gif.read_bytes())
    tag = "rolled back/switched -> v4" if switched else "applied v4 (+ ev9_boot_spinner.gif)"
    print(f"  [APPLY] {label:28s} -> {tag}")


def revert_ev9_boot_spinner(repo: Path) -> None:
    spinner_py = repo / "openpilot/system/ui/spinner.py"
    dst_gif = repo / "openpilot/selfdrive/assets/ev9_boot_spinner.gif"

    if spinner_py.exists():
        orig = spinner_py.read_text(encoding="utf-8")
        updated = orig
        if EV9_BOOT_MARKER in updated:
            updated = updated.replace(EV9_SPINNER_RENDER_NEW, EV9_SPINNER_RENDER_OLD, 1)
            updated = updated.replace(EV9_SPINNER_INIT_NEW, EV9_SPINNER_INIT_OLD, 1)
            updated = updated.replace(EV9_SPINNER_IMPORT_NEW, EV9_SPINNER_IMPORT_OLD, 1)
        elif any(mk in updated for mk in (EV9_BOOT_V5_MARKER, EV9_BOOT_V3_MARKER, EV9_BOOT_V2_MARKER, EV9_BOOT_V1_MARKER)):
            updated = _strip_ev9_prior_if_present(updated)
        if updated != orig:
            spinner_py.write_text(updated, encoding="utf-8")
            print("  [REVERT] spinner.py -> reverted")
        else:
            print("  [REVERT] spinner.py -> clean")

    if dst_gif.exists():
        dst_gif.unlink()
        print("  [REVERT] ev9_boot_spinner.gif -> removed")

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

        apply_ev9_boot_spinner(repo, check_only, changed_py)

        if not ui_only:
            bridge_src = Path(__file__).resolve().parent / "ev9_mcan_bridge.py"
            if not bridge_src.is_file():
                raise FileNotFoundError(f"bridge source missing: {bridge_src}")
            bridge_dst = repo / "openpilot/selfdrive/carrot/ev9_mcan_bridge.py"
            if not check_only:
                bridge_text = bridge_src.read_text(encoding="utf-8")
                if not bridge_dst.exists() or bridge_dst.read_text(encoding="utf-8") != bridge_text:
                    bridge_dst.write_text(bridge_text, encoding="utf-8")
                changed_py.append(bridge_dst)
                print(f"  [APPLY] {'mcan:ev9_mcan_bridge.py':28s} -> written")
            else:
                print(f"  [CHECK] {'mcan:ev9_mcan_bridge.py':28s} -> ok")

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
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py",
            lambda t: (
                lambda s: [
                    s := revert_replace(s, new_s, old_s)[0]
                    for new_s, old_s in (
                        (ARV_CLOCK_OBD_NEW, ARV_CLOCK_OBD_OLD),
                        (ARV_KOVA_ALERT_WHEEL_NEW, ARV_KOVA_ALERT_WHEEL_OLD),
                        (ARV_HIDE_VISION_BSD_NEW, ARV_HIDE_VISION_BSD_OLD),
                        (ARV_CLOCK_RENDER_NEW, ARV_CLOCK_RENDER_OLD),
                        (ARV_CLOCK_MOUSE_NEW, ARV_CLOCK_MOUSE_OLD),
                        (ARV_CLOCK_MOUSE_V049_NEW, ARV_CLOCK_MOUSE_OLD),
                        (ARV_HIDE_DM_NEW, ARV_HIDE_DM_OLD),
                        (ARV_FADE_FULL_NEW, ARV_FADE_FULL_OLD),
                        (ARV_FULLSCREEN_NEW, ARV_FULLSCREEN_OLD),
                    )
                ][-1]
            )(t.replace("\n" + ARV_CLOCK_INIT_ADD, "")),
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/driver_state.py",
            lambda t: revert_replace(
                revert_replace(
                    revert_replace(
                        revert_replace(
                            revert_replace(t, DM_ROT_NEW, DM_ROT_OLD)[0],
                            DM_POSE_NEW, DM_POSE_OLD,
                        )[0],
                        DM_CONE_NEW, DM_CONE_OLD,
                    )[0],
                    DM_FILTERS_NEW, DM_FILTERS_OLD,
                )[0],
                DM_AWARENESS_NEW, DM_AWARENESS_OLD,
            )[0],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/hud_renderer.py",
            lambda t: (
                lambda s: [
                    s := revert_replace(s, new_s, old_s)[0]
                    for new_s, old_s in (
                        (HUD_WHEEL_ICON_NEW, HUD_WHEEL_ICON_OLD),
                        (HUD_WHEEL_POS_V047_NEW, HUD_WHEEL_POS_OLD),
                        (HUD_CUR_SPEED_NEW, HUD_CUR_SPEED_OLD),
                        (HUD_SET_SPEED_NEW, HUD_SET_SPEED_OLD),
                        (HUD_SPEED_BG_NEW, HUD_SPEED_BG_OLD),
                        (HUD_GAP_NEW, HUD_GAP_OLD),
                        (HUD_GEAR_BOX_NEW, HUD_GEAR_BOX_OLD),
                        (HUD_MODE_TEXT_NEW, HUD_MODE_TEXT_OLD),
                        (HUD_DECEL_BADGE_NEW, HUD_DECEL_BADGE_OLD),
                        (HUD_CURVE_BADGE_NEW, HUD_CURVE_BADGE_OLD),
                        (HUD_SPEED_ANIM_NEW, HUD_SPEED_ANIM_OLD),
                        (HUD_JUNCTION_BADGE_NEW, HUD_JUNCTION_BADGE_OLD),
                        (HUD_INDICATOR_BADGE_NEW, HUD_INDICATOR_BADGE_OLD),
                        (HUD_NAVI_POS_COLOR_NEW, HUD_NAVI_POS_COLOR_OLD),
                        (HUD_NAVI_V0482_NEW, HUD_NAVI_POS_COLOR_OLD),
                        (HUD_NAVI_V0481_NEW, HUD_NAVI_POS_COLOR_OLD),
                        (HUD_NAVI_V047_NEW, HUD_NAVI_V047_OLD),
                    )
                ][-1]
            )(t.replace("\n" + HUD_WHEEL_INIT_ADD, "")),
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/alert_renderer.py",
            lambda t: (
                lambda s: [
                    s := revert_replace(s, new_s, old_s)[0]
                    for new_s, old_s in (
                        (ALERT_KOVA_TITLE_NEW, ALERT_KOVA_TITLE_OLD),
                        (ALERT_KOVA_OFFROAD_NEW, ALERT_KOVA_OFFROAD_OLD),
                        (ALERT_KOVA_WIDTH_NEW, ALERT_KOVA_WIDTH_OLD),
                        (ALERT_KOVA_MARGIN_NEW, ALERT_KOVA_MARGIN_OLD),
                        (ALERT_GAP_NEW, ALERT_GAP_OLD),
                        (ALERT_TEXT1_NEW, ALERT_TEXT1_OLD),
                        (ALERT_LH_NEW, ALERT_LH_OLD),
                    )
                ][-1]
            )(t),
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/traffic_light.py",
            lambda t: revert_replace(t, TL_POS_NEW, TL_POS_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/confidence_ball.py",
            lambda t: revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(t, CB_X_NEW, CB_X_OLD)[0], CB_Y_NEW, CB_Y_OLD)[0], CB_Y_V0491_NEW, CB_Y_OLD)[0], CB_GRAD_NEW, CB_GRAD_OLD)[0], CB_GRAD_V0491_NEW, CB_GRAD_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/ui/mici/onroad/model_renderer.py",
            lambda t: revert_replace(
                revert_replace(
                    revert_replace(
                        revert_replace(
                            revert_replace(t, MODEL_RE_CORAL_NEW, MODEL_RE_CORAL_OLD)[0],
                            MODEL_CAN_ALPHA_NEW, MODEL_CAN_ALPHA_OLD,
                        )[0],
                        MODEL_LL_ALPHA_NEW, MODEL_LL_ALPHA_OLD,
                    )[0],
                    MODEL_LL_WIDTH_NEW, MODEL_LL_WIDTH_OLD,
                )[0],
                MODEL_LEAD_BOX_NEW, MODEL_LEAD_BOX_OLD,
            )[0],
        ),
        (
            repo / "openpilot/system/manager/process_config.py",
            lambda t: revert_replace(t, PROC_MCAN_NEW, PROC_MCAN_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/carrot/carrot_serv.py",
            lambda t: revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(t, CSERV_Q3_SCHOOL_NEW, CSERV_Q3_SCHOOL_OLD)[0], CSERV_P4A_LEFT_NEW, CSERV_P4A_LEFT_OLD)[0], CSERV_W6_NEW, CSERV_W6_OLD)[0], CSERV_UTURN_NEW, CSERV_UTURN_OLD)[0], CSERV_FORK_SPEED_NEW, CSERV_FORK_SPEED_OLD)[0], CSERV_FORK_SPEED_LEGACY_V05012, CSERV_FORK_SPEED_OLD)[0], CSERV_FORK_SPEED_LEGACY_V05011, CSERV_FORK_SPEED_OLD)[0], CSERV_MCAN_NEW, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V0512, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V0511, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V0510, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V05010, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V0506, CSERV_MCAN_OLD)[0], CSERV_MCAN_LEGACY_V05, CSERV_MCAN_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/selfdrived/selfdrived.py",
            lambda t: revert_replace(t, SD_DIRECT_TURN_NEW, SD_DIRECT_TURN_OLD)[0],
        ),
        (
            repo / "tools/jetlink/blink_source.py",
            lambda t: revert_replace(t, BSRC_LAMPS_NEW, BSRC_LAMPS_OLD)[0],
        ),
        (
            repo / "tools/jetlink/blink_policy.py",
            lambda t: revert_replace(t, BPOL_LAMPS_NEW, BPOL_LAMPS_OLD)[0],
        ),
        (
            repo / "tools/jetlink/blink_turn_journey.py",
            lambda t: revert_replace(revert_replace(revert_replace(t, BTJ_RET_NEW, BTJ_RET_OLD)[0], BTJ_UPD_NEW, BTJ_UPD_OLD)[0], BTJ_INIT_NEW, BTJ_INIT_OLD)[0],
        ),
        (
            repo / "opendbc_repo/opendbc/dbc/hyundai_canfd_generated.dbc",
            lambda t: t.replace(DBC_4DC_BLOCK, ""),
        ),
        (
            repo / "opendbc_repo/opendbc/car/hyundai/carstate.py",
            lambda t: revert_replace(revert_replace(revert_replace(revert_replace(revert_replace(t, CARSTATE_ISLW_NEW, CARSTATE_ISLW_OLD)[0], CARSTATE_4DC_ADDR_NEW, CARSTATE_4DC_ADDR_OLD)[0], CARSTATE_4DC_MSGS_V0520, CARSTATE_4DC_MSGS_OLD)[0], CARSTATE_4DC_MSGS_NEW, CARSTATE_4DC_MSGS_OLD)[0], CARSTATE_4DC_INIT_NEW, CARSTATE_4DC_INIT_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/carrot/radar_motion/controller.py",
            lambda t: revert_replace(revert_replace(revert_replace(revert_replace(t, RADAR_W7_UPDATE_V0521, RADAR_W7_UPDATE_OLD)[0], RADAR_W7_UPDATE_NEW, RADAR_W7_UPDATE_OLD)[0], RADAR_W7_REJECT_V0521, RADAR_W7_REJECT_OLD)[0], RADAR_W7_REJECT_NEW, RADAR_W7_REJECT_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/desire_helper.py",
            lambda t: revert_replace(revert_replace(revert_replace(revert_replace(t, DESIRE_Q2_TURN_NEW, DESIRE_Q2_TURN_OLD)[0], DESIRE_Q2_CHECK_NEW, DESIRE_Q2_CHECK_OLD)[0], DESIRE_Q2_INIT_NEW, DESIRE_Q2_INIT_OLD)[0], DESIRE_P1_NEW, DESIRE_P1_OLD)[0],
        ),
        (
            repo / "tools/jetlink/blink_tbt.py",
            lambda t: revert_replace(t, BLINK_TBT_P1_NEW, BLINK_TBT_P1_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/turn_accel.py",
            lambda t: revert_replace(t, TURN_ACCEL_P4B_NEW, TURN_ACCEL_P4B_OLD)[0],
        ),
        (
            repo / "openpilot/selfdrive/controls/lib/longitudinal_planner.py",
            lambda t: revert_replace(t, LP_P4B_NEW, LP_P4B_OLD)[0],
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
    bridge_dst = repo / "openpilot/selfdrive/carrot/ev9_mcan_bridge.py"
    if bridge_dst.exists():
        bridge_dst.unlink()
        print("  [REVERT] ev9_mcan_bridge.py -> removed")
    revert_ev9_boot_spinner(repo)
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
