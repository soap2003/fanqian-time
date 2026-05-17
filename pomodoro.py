import json
import time
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, ttk


@dataclass(frozen=True)
class Mode:
    key: str
    label: str


MODE_WORK = Mode("work", "专注")
MODE_SHORT_BREAK = Mode("short_break", "短休息")
MODE_LONG_BREAK = Mode("long_break", "长休息")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _format_mmss(seconds: int) -> str:
    seconds = max(0, int(seconds))
    mm, ss = divmod(seconds, 60)
    return f"{mm:02d}:{ss:02d}"


def _safe_int(value: str, fallback: int) -> int:
    try:
        return int(value)
    except Exception:
        return fallback


class Storage:
    def __init__(self) -> None:
        self._config_path = Path.home() / ".pomodoro_timer.json"
        self._history_path = Path.home() / ".pomodoro_history.jsonl"

    def load_config(self) -> dict:
        default = {
            "work_min": 25,
            "short_break_min": 5,
            "long_break_min": 15,
            "long_break_every": 4,
            "auto_cycle": True,
            "sound": True,
            "popup": False,
        }
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {**default, **data}
        except Exception:
            pass
        return default

    def save_config(self, config: dict) -> None:
        tmp = self._config_path.with_suffix(self._config_path.suffix + ".tmp")
        tmp.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._config_path)

    def append_history(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False)
        self._history_path.parent.mkdir(parents=True, exist_ok=True)
        with self._history_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def compute_today_minutes(self) -> tuple[int, int]:
        history_path = self._history_path
        if not history_path.exists():
            return 0, 0
        local_today = datetime.now().date()
        focus_min = 0
        break_min = 0
        try:
            with history_path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        ts_end = rec.get("ts_end")
                        mode = rec.get("mode")
                        duration_sec = int(rec.get("duration_sec", 0))
                        if not ts_end or not mode or duration_sec <= 0:
                            continue
                        end_dt = datetime.fromisoformat(ts_end.replace("Z", "+00:00")).astimezone()
                        if end_dt.date() != local_today:
                            continue
                        minutes = duration_sec // 60
                        if mode == MODE_WORK.key:
                            focus_min += minutes
                        else:
                            break_min += minutes
                    except Exception:
                        continue
        except Exception:
            return 0, 0
        return focus_min, break_min


class PomodoroApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("番茄计时法")
        self.minsize(520, 340)
        self.resizable(False, False)

        self._storage = Storage()
        self._config = self._storage.load_config()

        self._mode: Mode = MODE_WORK
        self._running = False
        self._paused = False
        self._tick_job: str | None = None
        self._target_end_monotonic: float | None = None
        self._session_start_utc: datetime | None = None

        self._total_sec = self._duration_for_mode(self._mode)
        self._remaining_sec = self._total_sec

        self._today_focus_min, self._today_break_min = self._storage.compute_today_minutes()
        self._pomodoros_completed = 0

        self._mode_var = tk.StringVar(value=self._mode.label)
        self._timer_var = tk.StringVar(value=_format_mmss(self._remaining_sec))
        self._status_var = tk.StringVar(value="就绪")
        self._stats_var = tk.StringVar(value=self._format_stats())

        self._build_ui()
        self._apply_timer_to_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=16)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X)

        ttk.Label(header, textvariable=self._mode_var, font=("Segoe UI", 18, "bold")).pack(side=tk.LEFT)
        ttk.Label(header, textvariable=self._status_var).pack(side=tk.RIGHT)

        timer_frame = ttk.Frame(root, padding=(0, 18, 0, 10))
        timer_frame.pack(fill=tk.X)

        ttk.Label(timer_frame, textvariable=self._timer_var, font=("Consolas", 56, "bold")).pack()

        self._progress = ttk.Progressbar(root, orient=tk.HORIZONTAL, mode="determinate", maximum=100)
        self._progress.pack(fill=tk.X, pady=(0, 14))

        controls = ttk.Frame(root)
        controls.pack(fill=tk.X)

        self._start_btn = ttk.Button(controls, text="开始", command=self._toggle_start_pause)
        self._start_btn.pack(side=tk.LEFT)

        ttk.Button(controls, text="重置", command=self._reset_current).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(controls, text="跳过", command=self._skip_current).pack(side=tk.LEFT, padx=(8, 0))

        quick = ttk.Frame(root, padding=(0, 16, 0, 0))
        quick.pack(fill=tk.X)

        ttk.Label(quick, text="快速切换：").pack(side=tk.LEFT)
        ttk.Button(quick, text="专注", command=lambda: self._switch_mode(MODE_WORK)).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(quick, text="短休息", command=lambda: self._switch_mode(MODE_SHORT_BREAK)).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(quick, text="长休息", command=lambda: self._switch_mode(MODE_LONG_BREAK)).pack(side=tk.LEFT, padx=(6, 0))

        stats = ttk.Frame(root, padding=(0, 16, 0, 0))
        stats.pack(fill=tk.X)
        ttk.Label(stats, textvariable=self._stats_var).pack(side=tk.LEFT)

        sep = ttk.Separator(root, orient=tk.HORIZONTAL)
        sep.pack(fill=tk.X, pady=14)

        settings = ttk.Frame(root)
        settings.pack(fill=tk.X)

        self._work_min_var = tk.StringVar(value=str(self._config.get("work_min", 25)))
        self._short_break_min_var = tk.StringVar(value=str(self._config.get("short_break_min", 5)))
        self._long_break_min_var = tk.StringVar(value=str(self._config.get("long_break_min", 15)))
        self._long_every_var = tk.StringVar(value=str(self._config.get("long_break_every", 4)))

        self._auto_cycle_var = tk.BooleanVar(value=bool(self._config.get("auto_cycle", True)))
        self._sound_var = tk.BooleanVar(value=bool(self._config.get("sound", True)))
        self._popup_var = tk.BooleanVar(value=bool(self._config.get("popup", False)))

        def add_labeled_spin(row: int, text: str, var: tk.StringVar, from_: int, to: int) -> None:
            ttk.Label(settings, text=text).grid(row=row, column=0, sticky="w")
            sp = ttk.Spinbox(
                settings,
                textvariable=var,
                width=7,
                from_=from_,
                to=to,
                increment=1,
                command=self._on_settings_changed,
            )
            sp.grid(row=row, column=1, sticky="w", padx=(8, 22))
            sp.bind("<FocusOut>", lambda _e: self._on_settings_changed())
            sp.bind("<Return>", lambda _e: self._on_settings_changed())

        add_labeled_spin(0, "专注(分钟)", self._work_min_var, 1, 180)
        add_labeled_spin(1, "短休息(分钟)", self._short_break_min_var, 1, 60)
        add_labeled_spin(2, "长休息(分钟)", self._long_break_min_var, 1, 90)
        add_labeled_spin(3, "每 N 个专注后长休息", self._long_every_var, 1, 12)

        opts = ttk.Frame(settings)
        opts.grid(row=0, column=2, rowspan=4, sticky="nsew")

        ttk.Checkbutton(opts, text="自动循环", variable=self._auto_cycle_var, command=self._on_settings_changed).pack(
            anchor="w"
        )
        ttk.Checkbutton(opts, text="声音提醒", variable=self._sound_var, command=self._on_settings_changed).pack(
            anchor="w", pady=(6, 0)
        )
        ttk.Checkbutton(opts, text="弹窗提醒", variable=self._popup_var, command=self._on_settings_changed).pack(
            anchor="w", pady=(6, 0)
        )

        ttk.Button(settings, text="保存设置", command=self._save_settings).grid(row=4, column=0, columnspan=3, sticky="w")

    def _format_stats(self) -> str:
        return f"今日：专注 {self._today_focus_min} 分钟｜休息 {self._today_break_min} 分钟"

    def _duration_for_mode(self, mode: Mode) -> int:
        if mode.key == MODE_WORK.key:
            minutes = int(self._config.get("work_min", 25))
        elif mode.key == MODE_SHORT_BREAK.key:
            minutes = int(self._config.get("short_break_min", 5))
        else:
            minutes = int(self._config.get("long_break_min", 15))
        return max(1, minutes) * 60

    def _apply_timer_to_ui(self) -> None:
        self._mode_var.set(self._mode.label)
        self._timer_var.set(_format_mmss(self._remaining_sec))
        progress = 0 if self._total_sec <= 0 else int((1 - (self._remaining_sec / self._total_sec)) * 100)
        self._progress["value"] = max(0, min(100, progress))
        self._start_btn.configure(text="暂停" if self._running and not self._paused else "开始" if not self._running else "继续")

    def _toggle_start_pause(self) -> None:
        if not self._running:
            self._start_session()
            return
        if self._paused:
            self._resume()
        else:
            self._pause()

    def _start_session(self) -> None:
        self._running = True
        self._paused = False
        self._session_start_utc = _now_utc()
        self._target_end_monotonic = time.monotonic() + self._remaining_sec
        self._status_var.set("计时中")
        self._schedule_tick(immediate=True)
        self._apply_timer_to_ui()

    def _pause(self) -> None:
        if not self._running or self._paused:
            return
        self._paused = True
        if self._target_end_monotonic is not None:
            self._remaining_sec = max(0, int(round(self._target_end_monotonic - time.monotonic())))
        self._status_var.set("已暂停")
        self._cancel_tick()
        self._apply_timer_to_ui()

    def _resume(self) -> None:
        if not self._running or not self._paused:
            return
        self._paused = False
        self._target_end_monotonic = time.monotonic() + self._remaining_sec
        self._status_var.set("计时中")
        self._schedule_tick(immediate=True)
        self._apply_timer_to_ui()

    def _reset_current(self) -> None:
        self._cancel_tick()
        self._running = False
        self._paused = False
        self._session_start_utc = None
        self._target_end_monotonic = None
        self._total_sec = self._duration_for_mode(self._mode)
        self._remaining_sec = self._total_sec
        self._status_var.set("就绪")
        self._apply_timer_to_ui()

    def _skip_current(self) -> None:
        if self._running:
            self._cancel_tick()
        self._running = False
        self._paused = False
        self._session_start_utc = None
        self._target_end_monotonic = None
        self._on_session_finished(skipped=True)

    def _switch_mode(self, mode: Mode) -> None:
        if self._running and not self._paused:
            self._pause()
        self._mode = mode
        self._total_sec = self._duration_for_mode(self._mode)
        self._remaining_sec = self._total_sec
        self._status_var.set("就绪")
        self._apply_timer_to_ui()

    def _schedule_tick(self, immediate: bool) -> None:
        self._cancel_tick()
        delay = 1 if immediate else 200
        self._tick_job = self.after(delay, self._tick)

    def _cancel_tick(self) -> None:
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None

    def _tick(self) -> None:
        if not self._running or self._paused:
            return
        if self._target_end_monotonic is None:
            self._target_end_monotonic = time.monotonic() + self._remaining_sec
        remaining = int(round(self._target_end_monotonic - time.monotonic()))
        self._remaining_sec = max(0, remaining)
        self._apply_timer_to_ui()
        if self._remaining_sec <= 0:
            self._running = False
            self._paused = False
            self._cancel_tick()
            self._on_session_finished(skipped=False)
            return
        self._schedule_tick(immediate=False)

    def _on_session_finished(self, skipped: bool) -> None:
        session_start = self._session_start_utc or _now_utc()
        session_end = _now_utc()
        duration_sec = self._total_sec - self._remaining_sec
        if not skipped and duration_sec > 0:
            self._storage.append_history(
                {
                    "ts_start": session_start.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "ts_end": session_end.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "mode": self._mode.key,
                    "duration_sec": int(duration_sec),
                }
            )
            minutes = int(duration_sec) // 60
            if self._mode.key == MODE_WORK.key:
                self._today_focus_min += minutes
                self._pomodoros_completed += 1
            else:
                self._today_break_min += minutes
            self._stats_var.set(self._format_stats())

        if not skipped:
            self._notify_finished()

        next_mode = self._next_mode_after(self._mode) if bool(self._config.get("auto_cycle", True)) else self._mode
        self._mode = next_mode
        self._total_sec = self._duration_for_mode(self._mode)
        self._remaining_sec = self._total_sec
        self._session_start_utc = None
        self._target_end_monotonic = None
        self._status_var.set("就绪")
        self._apply_timer_to_ui()

        if not skipped and bool(self._config.get("auto_cycle", True)):
            self._start_session()

    def _next_mode_after(self, current: Mode) -> Mode:
        if current.key == MODE_WORK.key:
            every = max(1, int(self._config.get("long_break_every", 4)))
            if self._pomodoros_completed > 0 and (self._pomodoros_completed % every == 0):
                return MODE_LONG_BREAK
            return MODE_SHORT_BREAK
        return MODE_WORK

    def _notify_finished(self) -> None:
        if bool(self._config.get("sound", True)):
            try:
                import winsound

                winsound.Beep(880, 180)
                winsound.Beep(988, 180)
                winsound.Beep(1047, 220)
            except Exception:
                pass

        if bool(self._config.get("popup", False)):
            try:
                messagebox.showinfo("番茄计时法", f"{self._mode.label}结束")
            except Exception:
                pass

    def _on_settings_changed(self) -> None:
        self._config = {
            **self._config,
            "work_min": max(1, _safe_int(self._work_min_var.get(), 25)),
            "short_break_min": max(1, _safe_int(self._short_break_min_var.get(), 5)),
            "long_break_min": max(1, _safe_int(self._long_break_min_var.get(), 15)),
            "long_break_every": max(1, _safe_int(self._long_every_var.get(), 4)),
            "auto_cycle": bool(self._auto_cycle_var.get()),
            "sound": bool(self._sound_var.get()),
            "popup": bool(self._popup_var.get()),
        }
        if not self._running:
            self._total_sec = self._duration_for_mode(self._mode)
            self._remaining_sec = min(self._remaining_sec, self._total_sec)
            self._apply_timer_to_ui()

    def _save_settings(self) -> None:
        self._on_settings_changed()
        try:
            self._storage.save_config(self._config)
            self._status_var.set("已保存设置")
        except Exception:
            self._status_var.set("保存失败")

    def _on_close(self) -> None:
        try:
            self._save_settings()
        finally:
            self.destroy()


def main() -> None:
    app = PomodoroApp()
    try:
        ttk.Style().theme_use("clam")
    except Exception:
        pass
    app.mainloop()


if __name__ == "__main__":
    main()

