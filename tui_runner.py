#!/usr/bin/env python3
"""
my-rig Aesthetic TUI Runner (Zero External Dependencies — Pure Python Stdlib)
Displays a live rounded-box terminal dashboard while executing bootstrap steps:
  - Overall progress bar & percentage (weighted by step cost)
  - Live elapsed time & dynamic ETA
  - Live network download speed (MB/s or KB/s) directly from /proc/net/dev
  - Step-by-step pipeline checklist with live spinner & per-step durations
  - Rolling live activity log panel (full log persisted to ~/.local/state/my-rig/bootstrap.log)
  - Safe Ctrl+C pause/resume with clean cursor & terminal restoration
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# TrueColor ANSI Palette (clean high-contrast dark theme matching Material / Catppuccin)
RST = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
FG_TEXT = "\x1b[38;2;230;232;245m"
FG_SUB = "\x1b[38;2;155;162;186m"
FG_MUTED = "\x1b[38;2;104;110;132m"
FG_ACCENT = "\x1b[38;2;180;190;254m"
FG_GREEN = "\x1b[38;2;166;227;161m"
FG_YELLOW = "\x1b[38;2;249;226;175m"
FG_RED = "\x1b[38;2;243;139;168m"
FG_CYAN = "\x1b[38;2;137;220;235m"
FG_BORDER = "\x1b[38;2;88;91;112m"
BG_BAR = "\x1b[48;2;49;50;68m"

SPINNERS = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def load_accent_from_matugen() -> None:
    """Optionally tint the TUI accent to match the active Matugen wallpaper palette."""
    global FG_ACCENT
    pf = Path.home() / ".cache/cosmic-wallpicker/palette.json"
    if not pf.exists():
        return
    try:
        h = json.loads(pf.read_text(encoding="utf-8")).get("primary", "").lstrip("#")
        if len(h) == 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            FG_ACCENT = f"\x1b[38;2;{r};{g};{b}m"
    except Exception:
        pass


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def vis_len(s: str) -> int:
    return len(strip_ansi(s))


def pad_line(content: str, inner_w: int) -> str:
    vl = vis_len(content)
    if vl > inner_w:
        # Trim visible characters safely
        plain = strip_ansi(content)
        return plain[: max(0, inner_w - 1)] + "…"
    return content + (" " * (inner_w - vl))


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:02d}h {m:02d}m {s:02d}s"
    return f"{m:02d}m {s:02d}s"


def fmt_speed(bps: float) -> str:
    if bps >= 1024 * 1024:
        return f"{bps / (1024 * 1024):5.2f} MB/s"
    if bps >= 1024:
        return f"{bps / 1024:5.1f} KB/s"
    return f"{bps:5.0f} B/s "


def read_net_rx_bytes() -> int:
    """Sum received bytes across all non-loopback network interfaces from /proc/net/dev."""
    total = 0
    try:
        for line in Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]:
            if ":" not in line:
                continue
            iface, rest = line.split(":", 1)
            if iface.strip() == "lo":
                continue
            fields = rest.split()
            if fields:
                total += int(fields[0])
    except Exception:
        pass
    return total


# Weighted steps (key, display title, relative time weight)
BASE_STEPS: List[Tuple[str, str, int]] = [
    ("packages",        "Packages, Fastest Mirrors & Parallel Downloads", 45),
    ("stow",            "Link Home Configs via GNU Stow",                5),
    ("parallel_assets", "Parallel Fetch (Icons, Upscaler, Wallpapers, Ext)", 28),
    ("etc_configs",     "System /etc/ Power, Mouse, Turbo & Brave Policies", 8),
    ("sys_services",    "Enable System Services & Timers",               7),
    ("user_and_brave",  "Enable User Services & Apply Brave Defaults",   7),
]
GAMING_STEP: Tuple[str, str, int] = ("gaming", "Gamer Setup (Steam, Heroic, Faugus, Proton, MangoHud, Ludusavi)", 22)
STEPS: List[Tuple[str, str, int]] = list(BASE_STEPS)


class StateStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def read(self) -> dict:
        if not self.path.exists():
            return {"completed": False, "steps": {}}
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            d.setdefault("steps", {})
            return d
        except Exception:
            return {"completed": False, "steps": {}}

    def is_done(self, key: str) -> bool:
        d = self.read()
        if key == "__completed__":
            return d.get("completed") is True
        return d.get("steps", {}).get(key) == "done"

    def mark_done(self, key: str) -> None:
        d = self.read()
        if key == "__completed__":
            d["completed"] = True
            d["completed_at"] = int(time.time())
        else:
            d["steps"][key] = "done"
            d["updated_at"] = int(time.time())
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


class BootstrapTUI:
    def __init__(self, bootstrap_script: Path, extra_args: List[str], mode_label: str, state_file: Path, log_file: Path, demo_mode: bool = False):
        self.bootstrap_script = bootstrap_script
        self.extra_args = extra_args
        self.mode_label = mode_label
        self.state = StateStore(state_file)
        self.log_file = log_file
        self.demo_mode = demo_mode

        self.statuses: Dict[str, str] = {}
        self.durations: Dict[str, float] = {}
        for key, _, _ in STEPS:
            self.statuses[key] = "skipped" if (not demo_mode and self.state.is_done(key)) else "pending"
            self.durations[key] = 0.0

        self.active_key: Optional[str] = None
        self.active_start: float = 0.0
        self.active_subpct: float = 0.0
        self.logs: deque = deque(maxlen=6)
        self.start_time = time.monotonic()
        self.speed_bps = 0.0
        self.peak_bps = 0.0
        self._last_rx = read_net_rx_bytes()
        self._last_rx_t = time.monotonic()
        self._spin_idx = 0
        self._stop = threading.Event()
        self._interrupted = False
        self._lock = threading.Lock()
        self._child_proc: Optional[subprocess.Popen] = None

    def _compute_progress(self) -> Tuple[float, Optional[float]]:
        total_w = sum(w for _, _, w in STEPS)
        done_w = 0.0
        # For ETA, exclude pre-skipped steps from elapsed velocity calculation
        run_total_w = 0.0
        run_done_w = 0.0
        for key, _, w in STEPS:
            st = self.statuses[key]
            if st == "skipped":
                done_w += w
            elif st == "done":
                done_w += w
                run_total_w += w
                run_done_w += w
            elif st == "running":
                run_total_w += w
                # Smooth intra-step progress estimation up to 88% of step weight
                step_el = time.monotonic() - self.active_start
                est_frac = max(self.active_subpct, min(0.88, 1.0 - (1.0 / (1.0 + step_el / max(6.0, w * 0.45)))))
                done_w += w * est_frac
                run_done_w += w * est_frac
            else:
                run_total_w += w

        pct = min(100.0, (done_w / max(1, total_w)) * 100.0)
        elapsed = time.monotonic() - self.start_time
        eta = None
        if run_done_w > 1.5 and run_done_w < run_total_w:
            rate = run_done_w / max(0.5, elapsed)
            eta = max(1.0, (run_total_w - run_done_w) / rate)
        elif run_done_w >= run_total_w:
            eta = 0.0
        return pct, eta

    def _update_net_speed(self) -> None:
        now = time.monotonic()
        dt = now - self._last_rx_t
        if dt >= 0.45:
            rx = read_net_rx_bytes()
            delta = max(0, rx - self._last_rx)
            inst = delta / dt
            # Exponential smoothing for readable readout
            self.speed_bps = inst * 0.65 + self.speed_bps * 0.35
            if self.speed_bps > self.peak_bps:
                self.peak_bps = self.speed_bps
            self._last_rx = rx
            self._last_rx_t = now

    def _render_frame(self) -> None:
        cols, rows = shutil.get_terminal_size((92, 28))
        box_w = min(94, max(62, cols - 2))
        inner_w = box_w - 4

        with self._lock:
            self._update_net_speed()
            pct, eta = self._compute_progress()
            elapsed = time.monotonic() - self.start_time
            spin = SPINNERS[self._spin_idx % len(SPINNERS)]
            self._spin_idx += 1

            completed_cnt = sum(1 for k, _, _ in STEPS if self.statuses[k] in ("done", "skipped"))
            eta_str = f"~{fmt_time(eta)}" if eta is not None else "estimating…"
            spd_str = fmt_speed(self.speed_bps)

            # Progress bar
            bar_w = max(20, inner_w - 22)
            filled = int(round((pct / 100.0) * bar_w))
            bar = f"{FG_ACCENT}{'█' * filled}{FG_MUTED}{'░' * (bar_w - filled)}{RST}"

            lines: List[str] = []
            top_title = f" {BOLD}{FG_ACCENT}my-rig{RST} {FG_SUB}· Setup & Optimization Engine{RST} "
            top_pad = max(1, box_w - 4 - vis_len(top_title))
            lines.append(f"{FG_BORDER}╭─{top_title}{'─' * top_pad}╮{RST}")

            # Mode + Step counter row
            mode_row = f"{FG_SUB}Mode:{RST} {FG_TEXT}{BOLD}{self.mode_label}{RST}    {FG_SUB}Steps:{RST} {FG_CYAN}{completed_cnt}/{len(STEPS)}{RST}"
            lines.append(f"{FG_BORDER}│{RST} {pad_line(mode_row, inner_w)} {FG_BORDER}│{RST}")

            # Progress bar row
            prog_row = f"{bar}  {BOLD}{FG_TEXT}{pct:5.1f}%{RST}  {FG_SUB}done{RST}"
            lines.append(f"{FG_BORDER}│{RST} {pad_line(prog_row, inner_w)} {FG_BORDER}│{RST}")

            # Telemetry row: Elapsed | ETA | Live Speed
            tel_row = (
                f"{FG_SUB}Elapsed:{RST} {FG_TEXT}{fmt_time(elapsed)}{RST}"
                f"   {FG_MUTED}│{RST}   "
                f"{FG_SUB}Remaining:{RST} {FG_YELLOW}{eta_str}{RST}"
                f"   {FG_MUTED}│{RST}   "
                f"{FG_SUB}Speed:{RST} {FG_GREEN}{spd_str}{RST}"
            )
            lines.append(f"{FG_BORDER}│{RST} {pad_line(tel_row, inner_w)} {FG_BORDER}│{RST}")

            # Divider: Pipeline
            sec1 = f" {BOLD}{FG_SUB}PIPELINE{RST} "
            lines.append(f"{FG_BORDER}├─{sec1}{'─' * max(1, box_w - 4 - vis_len(sec1))}┤{RST}")

            for idx, (key, title, _) in enumerate(STEPS, start=1):
                st = self.statuses[key]
                if st == "done":
                    icon = f"{FG_GREEN}✓{RST}"
                    tcol = FG_TEXT
                    meta = f"{FG_GREEN}done{RST} {FG_MUTED}({self.durations[key]:.1f}s){RST}"
                elif st == "skipped":
                    icon = f"{FG_CYAN}⏭{RST}"
                    tcol = FG_SUB
                    meta = f"{FG_CYAN}resumed/done{RST}"
                elif st == "running":
                    icon = f"{FG_ACCENT}{spin}{RST}"
                    tcol = f"{BOLD}{FG_ACCENT}"
                    cur_s = time.monotonic() - self.active_start
                    meta = f"{FG_YELLOW}running{RST} {FG_MUTED}({cur_s:.0f}s){RST}"
                elif st == "failed":
                    icon = f"{FG_RED}✕{RST}"
                    tcol = FG_RED
                    meta = f"{FG_RED}failed{RST}"
                else:
                    icon = f"{FG_MUTED}○{RST}"
                    tcol = FG_MUTED
                    meta = f"{FG_MUTED}queued{RST}"

                left = f" {icon}  {FG_SUB}{idx}.{RST} {tcol}{title}{RST}"
                gap = max(2, inner_w - vis_len(left) - vis_len(meta))
                row = left + (" " * gap) + meta
                lines.append(f"{FG_BORDER}│{RST} {pad_line(row, inner_w)} {FG_BORDER}│{RST}")

            # Divider: Live Activity
            sec2 = f" {BOLD}{FG_SUB}LIVE ACTIVITY{RST} "
            lines.append(f"{FG_BORDER}├─{sec2}{'─' * max(1, box_w - 4 - vis_len(sec2))}┤{RST}")

            log_snapshot = list(self.logs)
            for i in range(6):
                if i < len(log_snapshot):
                    txt = log_snapshot[i]
                    lstr = f" {FG_MUTED}›{RST} {FG_SUB if i < len(log_snapshot) - 1 else FG_TEXT}{txt}{RST}"
                else:
                    lstr = ""
                lines.append(f"{FG_BORDER}│{RST} {pad_line(lstr, inner_w)} {FG_BORDER}│{RST}")

            # Footer
            foot = f" {FG_MUTED}Ctrl+C safely pauses (auto-resumes on next run) · Log: {self.log_file.name}{RST} "
            lines.append(f"{FG_BORDER}╰─{foot}{'─' * max(1, box_w - 4 - vis_len(foot))}╯{RST}")

        # Draw cleanly from top-left without flicker
        sys.stdout.write("\x1b[H\x1b[J" + "\n".join(lines) + "\n")
        sys.stdout.flush()

    def _render_loop(self) -> None:
        while not self._stop.is_set():
            self._render_frame()
            self._stop.wait(0.12)

    def _add_log(self, text: str) -> None:
        clean = strip_ansi(text).strip()
        if not clean:
            return
        with self._lock:
            self.logs.append(clean)
            # Detect percentage cues like "(12/40)" or "55%" from pacman/git output
            m = re.search(r"\((\d+)/(\d+)\)", clean)
            if m and int(m.group(2)) > 0:
                self.active_subpct = min(0.95, int(m.group(1)) / int(m.group(2)))

    def _handle_sigint(self, _sig, _frame) -> None:
        self._interrupted = True
        self._stop.set()
        if self._child_proc and self._child_proc.poll() is None:
            try:
                self._child_proc.terminate()
            except OSError:
                pass

    def run(self) -> int:
        signal.signal(signal.SIGINT, self._handle_sigint)
        signal.signal(signal.SIGTERM, self._handle_sigint)

        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        # Enter alternate screen & hide cursor
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()

        renderer = threading.Thread(target=self._render_loop, daemon=True)
        renderer.start()

        failed_step: Optional[str] = None
        try:
            with open(self.log_file, "a", encoding="utf-8") as lf:
                lf.write(f"\n=== my-rig run started {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                for key, title, _ in STEPS:
                    if self._interrupted:
                        break
                    if self.statuses[key] == "skipped":
                        self._add_log(f"Skipped (already completed): {title}")
                        continue

                    with self._lock:
                        self.active_key = key
                        self.active_start = time.monotonic()
                        self.active_subpct = 0.0
                        self.statuses[key] = "running"
                    self._add_log(f"Starting: {title}")

                    if self.demo_mode:
                        for i in range(1, 5):
                            if self._interrupted:
                                break
                            self._add_log(f"[{key}] Simulating task ({i}/4)…")
                            time.sleep(0.18)
                        rc = 0
                    else:
                        cmd = [str(self.bootstrap_script), "--run-step", key] + self.extra_args
                        proc = subprocess.Popen(
                            cmd,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True,
                            bufsize=1,
                        )
                        self._child_proc = proc
                        assert proc.stdout is not None
                        for raw_line in proc.stdout:
                            lf.write(raw_line)
                            lf.flush()
                            self._add_log(raw_line)
                            if self._interrupted:
                                break
                        rc = proc.wait()
                        self._child_proc = None

                    dur = time.monotonic() - self.active_start
                    with self._lock:
                        self.durations[key] = dur
                        if self._interrupted:
                            self.statuses[key] = "pending"
                            break
                        elif rc == 0:
                            self.statuses[key] = "done"
                        else:
                            self.statuses[key] = "failed"
                            failed_step = key
                            break

                    if not self.demo_mode and rc == 0:
                        self.state.mark_done(key)

            if not self._interrupted and not failed_step:
                if not self.demo_mode:
                    self.state.mark_done("__completed__")
                self._add_log("All setup steps finished cleanly!")
                self._render_frame()
                time.sleep(0.6)
        finally:
            self._stop.set()
            renderer.join(timeout=1.0)
            # Leave alternate screen & restore cursor
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()

        elapsed = time.monotonic() - self.start_time
        if self._interrupted:
            print(f"\n⏸  Paused safely after {fmt_time(elapsed)}.")
            print(f"   Progress saved in {self.state.path} — re-run bootstrap.sh anytime to resume.")
            return 130
        if failed_step:
            print(f"\n✖  Setup stopped at step '{failed_step}' after {fmt_time(elapsed)}.")
            print(f"   Full log: {self.log_file}")
            print("   Fix the issue and re-run bootstrap.sh to resume from that exact step.")
            return 1

        print(f"\n✓  my-rig setup complete in {fmt_time(elapsed)}! (Peak download: {fmt_speed(self.peak_bps).strip()})")
        print(f"   Full log saved to: {self.log_file}")
        print("   Re-running bootstrap.sh will now only check for drift. Run 'system-explain' anytime.")
        return 0


def main() -> int:
    global STEPS
    load_accent_from_matugen()
    args = sys.argv[1:]
    demo = "--demo" in args
    with_gaming = "--gaming" in args
    args = [a for a in args if a not in ("--demo", "--gaming")]
    STEPS = list(BASE_STEPS) + ([GAMING_STEP] if with_gaming else [])

    dot_dir = Path(os.environ.get("DOT", str(Path.home() / "my-rig")))
    state_dir = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "my-rig"
    mode_label = os.environ.get("MY_RIG_MODE_LABEL", "COSMIC + Universal")

    tui = BootstrapTUI(
        bootstrap_script=dot_dir / "bootstrap.sh",
        extra_args=args,
        mode_label=mode_label,
        state_file=state_dir / "bootstrap-state.json",
        log_file=state_dir / "bootstrap.log",
        demo_mode=demo,
    )
    return tui.run()


if __name__ == "__main__":
    raise SystemExit(main())
