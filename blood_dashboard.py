"""Read-only process dashboard for macOS and Linux. Loaded only by dashboard."""
from collections import defaultdict, deque
import curses
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata


@dataclass(frozen=True)
class Process:
    pid: int
    parent: int
    cpu: float
    rss: int
    state: str
    elapsed: str
    started: str
    name: str

    @property
    def identity(self):
        # A reused PID must not inherit a previous process's history or focus.
        return self.pid, self.started


def readable(text):
    # Keep the fixed-column layout and never echo control sequences.
    return "".join(c if c.isprintable() and not unicodedata.combining(c)
                   and unicodedata.east_asian_width(c) not in ("W", "F")
                   else "?" for c in text)


def parse_processes(text, sampler_pid=None):
    rows = {}
    for line in text.split("\n"):
        fields = line.split(None, 11)
        if len(fields) < 11:
            continue
        try:
            pid, parent, cpu, rss, state, elapsed = fields[:6]
            name = os.path.basename(fields[11].strip()) if len(fields) == 12 else ""
            row = Process(int(pid), int(parent), float(cpu), int(rss) * 1024, state,
                          elapsed, " ".join(fields[6:11]), readable(name) or "?")
        except ValueError:
            continue
        if row.pid != sampler_pid:
            rows[row.pid] = row
    return rows


def capture(*args):
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf8", errors="replace",
                          env=dict(os.environ, LC_ALL="C")) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=3)
        except BaseException:
            proc.kill()
            proc.communicate()
            raise
        if proc.returncode:
            raise ValueError(stderr.strip() or f"{args[0]} failed")
        return stdout, proc.pid


def output(*args):
    return capture(*args)[0]


def processes():
    # comm intentionally omits arguments, which may contain passwords or tokens.
    text, sampler_pid = capture("/bin/ps", "-Aww", "-o",
                                "pid=,ppid=,pcpu=,rss=,stat=,etime=,lstart=,comm=")
    rows = parse_processes(text, sampler_pid)
    if not rows:
        raise ValueError("No readable processes. Check ps permissions.")
    return rows


def linux_ticks(text):
    result = []
    for line in text.splitlines():
        parts = line.split()
        if parts and re.fullmatch(r"cpu\d+", parts[0]):
            # Exclude guest fields already included in user and nice.
            ticks = list(map(int, parts[1:9]))
            result.append((sum(ticks), sum(ticks[3:5])))
    return result


def mac_ticks():
    # Mach returns a caller-owned array of (user, system, idle, nice) ticks.
    import ctypes as ct
    lib = ct.CDLL(None)
    uint = ct.c_uint
    task = uint.in_dll(lib, "mach_task_self_")
    host = uint(lib.mach_host_self())
    count, length, ptr = uint(), uint(), ct.POINTER(uint)()
    try:
        err = lib.host_processor_info(host, 2, ct.byref(count), ct.byref(ptr), ct.byref(length))
        if err:
            raise OSError(f"host_processor_info returned {err}")
        try:
            if length.value != 4 * count.value:
                raise ValueError("Unexpected processor tick count")
            return [(sum(ptr[i:i+4]), ptr[i+2]) for i in range(0, length.value, 4)]
        finally:
            lib.mach_vm_deallocate(task, ct.cast(ptr, ct.c_void_p),
                                   ct.c_uint64(length.value * ct.sizeof(uint)))
    finally:
        lib.mach_port_deallocate(task, host)


def utilization(previous, ticks):
    if not ticks or len(previous) != len(ticks):
        return []
    values = []
    for (old, free), (new, idle) in zip(previous, ticks):
        total = new - old
        values.append(max(0, min(100, 100 * (total - idle + free) / total)) if total > 0 else 0)
    return values


def memory(total):
    if sys.platform == "darwin":
        vm = output("/usr/bin/vm_stat")
        page = int(re.search(r"page size of (\d+)", vm).group(1))
        counts = dict(re.findall(r"^Pages (.+?):\s+(\d+)", vm, re.M))
        used = sum(int(counts[k]) for k in ("active", "wired down", "occupied by compressor"))
        return used * page, total or int(output("/usr/sbin/sysctl", "-n", "hw.memsize"))
    fields = Path("/proc/meminfo").read_text()
    counts = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", fields, re.M))
    total = int(counts["MemTotal"]) * 1024
    return total - int(counts["MemAvailable"]) * 1024, total


def family(rows, root):
    children = defaultdict(list)
    for p in rows.values():
        children[p.parent].append(p.pid)
    found = set()
    todo = [root]
    while todo:
        pid = todo.pop()
        if pid not in found:
            found.add(pid)
            todo.extend(children[pid])
    return found


SORT = {"c": "cpu", "m": "rss", "n": "name", "i": "pid"}


class Monitor:
    def __init__(self, pid=None, query="", interval=1):
        self.root = pid
        self.root_id = None
        self.query = readable(query)
        self.interval = interval
        self.sort = "cpu"
        self.reverse = True
        self.rows = {}
        self.history = {}
        self.host_history = deque(maxlen=90)
        self.cpu_ticks = []
        self.cores = []
        self.ram = (0, 0)
        self.cursor = self.offset = 0
        self.follow = None
        self.paused = self.help = False
        self.editing = None
        self.sampled = ""
        self.load = ()

    def update(self, rows):
        self.rows = rows
        if self.root in rows and self.root_id is None:
            self.root_id = rows[self.root].identity
        if self.follow and (self.follow[0] not in rows or rows[self.follow[0]].identity != self.follow):
            self.follow = None
        history = {}
        for row in rows.values():
            series = self.history.get(row.identity)
            if series is None:
                series = deque(maxlen=90)
            series.append((row.cpu, row.rss))
            history[row.identity] = series
        self.history = history

    def sample(self):
        self.update(processes())
        self.sampled = time.strftime("%H:%M:%S")
        self.load = os.getloadavg()
        try:
            ticks = mac_ticks() if sys.platform == "darwin" else linux_ticks(Path("/proc/stat").read_text())
            self.cores = utilization(self.cpu_ticks, ticks)
            self.cpu_ticks = ticks
            if self.cores:
                self.host_history.append(sum(self.cores) / len(self.cores))
        except (OSError, AttributeError, ValueError):
            self.cores = []
            self.cpu_ticks = []
        try:
            self.ram = memory(self.ram[1])
        except (OSError, AttributeError, KeyError, ValueError, subprocess.TimeoutExpired):
            self.ram = (0, 0)

    def missing(self):
        return self.root is not None and (self.root not in self.rows or
                                          self.rows[self.root].identity != self.root_id)

    def visible(self):
        rows = self.rows.values()
        if self.root is not None:
            if self.missing():
                rows = []
            else:
                pids = family(self.rows, self.root)
                rows = [p for p in rows if p.pid in pids]
        q = self.query.casefold()
        items = [p for p in rows if q in p.name.casefold() or q in str(p.pid)]
        items.sort(key=lambda p: p.pid)
        items.sort(key=lambda p: p.name.casefold() if self.sort == "name"
                   else getattr(p, self.sort), reverse=self.reverse)
        if self.follow:
            for i, row in enumerate(items):
                if row.identity == self.follow:
                    self.cursor = i
                    break
        self.cursor = max(0, min(self.cursor, len(items)-1))
        return items

    def reset(self):
        self.cursor = self.offset = 0
        self.follow = None

    def key(self, key, page):
        if self.editing is not None:
            if key in (10, 13, curses.KEY_ENTER, 27):
                if key == 27:
                    self.query = self.editing
                self.editing = None
            elif key in (8, 127, curses.KEY_BACKSPACE):
                self.query = self.query[:-1]
            elif key == 21:
                self.query = ""
            elif 32 <= key < 127 and len(self.query) < 80:
                self.query += chr(key)
            self.reset()
            return True
        if key in (ord("q"), curses.KEY_F10):
            return False
        if self.help:
            self.help = False
            return True
        items = self.visible()
        selected = items[self.cursor] if items else None
        moves = {ord("j"): 1, curses.KEY_DOWN: 1, ord("k"): -1, curses.KEY_UP: -1,
                 curses.KEY_NPAGE: page, curses.KEY_PPAGE: -page,
                 curses.KEY_HOME: -len(items), curses.KEY_END: len(items)}
        char = chr(key) if 0 <= key < 128 else ""
        if key in moves:
            self.follow = None
            self.cursor += moves[key]
        elif key in (ord("?"), curses.KEY_F1):
            self.help = True
        elif key in (ord("/"), curses.KEY_F4):
            self.editing = self.query
        elif key == 27:
            if self.query:
                self.query = ""
            else:
                self.root = self.root_id = None
            self.reset()
        elif char == "b":
            self.query = "" if self.query == "blood" else "blood"
            self.reset()
        elif char in SORT:
            self.sort = SORT[char]
            self.reverse = self.sort in ("cpu", "rss")
            self.cursor = 0
        elif char == "r":
            self.reverse = not self.reverse
            self.cursor = 0
        elif char == " ":
            self.paused = not self.paused
        elif char in ("+", "=", "-"):
            self.interval = max(1, min(10, self.interval + (1 if char == "-" else -1)))
        elif char == "f" and selected:
            self.follow = None if self.follow else selected.identity
        elif key in (10, 13, curses.KEY_ENTER) and selected:
            self.root, self.root_id = selected.pid, selected.identity
            self.query = ""
            self.reset()
        return True


def compact(value):
    for unit in ("B", "K", "M", "G", "T"):
        if value < 1024 or unit == "T":
            return f"{value:.1f}{unit}" if value < 100 else f"{value:.0f}{unit}"
        value /= 1024


def spark(series, width, maximum=None):
    values = list(series)[-width:]
    if not values:
        return ""
    low = min(values) if maximum is None else 0
    span = (max(values) if maximum is None else maximum) - low
    return "".join("▁▂▃▄▅▆▇█"[max(0, min(7, round((v-low)*7/span))) if span else 0]
                   for v in values)


def palette():
    if (not curses.has_colors() or "NO_COLOR" in os.environ
            or curses.COLORS < 8 or curses.COLOR_PAIRS < 8):
        return [0, curses.A_BOLD, curses.A_BOLD, curses.A_BOLD, curses.A_BOLD,
                curses.A_REVERSE, curses.A_REVERSE | curses.A_BOLD, curses.A_DIM]
    bg = curses.COLOR_BLACK
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        pass
    pairs = [(curses.COLOR_RED, bg), (curses.COLOR_CYAN, bg), (curses.COLOR_GREEN, bg),
             (curses.COLOR_YELLOW, bg), (curses.COLOR_BLACK, curses.COLOR_CYAN),
             (curses.COLOR_BLACK, curses.COLOR_GREEN), (curses.COLOR_WHITE, bg)]
    colors = [0]
    for i, (fg, back) in enumerate(pairs, 1):
        curses.init_pair(i, fg, back)
        colors.append(curses.color_pair(i) | (curses.A_DIM if i == 7 else curses.A_BOLD))
    return colors


HELP = [
    ("↑ ↓  j k", "Move selection   ·   PgUp / PgDn to scroll"),
    ("Home / End", "First or last process"),
    ("c m n i", "Sort by CPU, RSS, name or PID"),
    ("r", "Reverse the current sort"),
    ("/  F4", "Filter name or PID   ·   Ctrl-U clears input"),
    ("b", "Toggle the name filter for blood"),
    ("Enter", "Focus on this process and its children"),
    ("Esc", "Clear filter, then return to all processes"),
    ("f", "Follow selection through changes in rank"),
    ("Space", "Pause or resume sampling"),
    ("+ / -", "Faster or slower updates (1–10 seconds)"),
    ("q  F10", "Quit and restore the terminal"),
]


def draw(screen, m, version, colors):
    height, width = screen.getmaxyx()
    screen.erase()

    def put(y, x, text, style=0):
        if 0 <= y < height and 0 <= x < width - 1:
            try:
                screen.addstr(y, x, text[:width-x-1], colors[style])
            except curses.error:
                pass  # A resize may interrupt the current frame.

    def bar(y, x, length, value, style):
        fill = round(length * max(0, min(100, value)) / 100)
        put(y, x, "·" * length, 7)
        put(y, x, "▰" * fill, style)

    put(0, 1, "BLOOD MONITOR", 1)
    put(0, 16, "v" + version, 7)
    if width < 64 or height < 18:
        put(2, 1, "Resize to 64 × 18 or larger.  q quits.", 4)
        screen.refresh()
        return 1
    paused = m.paused
    put(0, width-29, "PAUSED" if paused else "● LIVE", 4 if paused else 3)
    put(0, width-20, f"{m.interval:>2}s  ·  {m.sampled}", 7)
    if m.help:
        put(2, 1, " KEYBOARD SHORTCUTS ".ljust(width-2), 5)
        for i, (key, text) in enumerate(HELP):
            put(i+3, 2, key, 2)
            put(i+3, 16, text)
        put(height-1, 1, "Press any key to return", 4)
        screen.refresh()
        return 1

    # The top meters always refer to the host, even in PID focus mode.
    mid = width // 2
    length = min(32, mid - 17)
    put(2, 1, "CPU", 3)
    if m.cores:
        usage = sum(m.cores) / len(m.cores)
        bar(2, 6, length, usage, 3)
        put(2, 7+length, f"{usage:5.1f}%", 3)
    else:
        put(2, 6, "awaiting ticks", 7)
    put(3, 1, "RAM", 2)
    used, total = m.ram
    if total:
        bar(3, 6, length, used*100/total, 2)
        put(3, 7+length, f"{used*100/total:5.1f}%", 2)
        put(3, mid, f"{compact(used)} / {compact(total)}", 2)
    else:
        put(3, 6, "unavailable", 7)
    put(2, mid, "Load  " + "  ".join(f"{v:.2f}" for v in m.load), 7)
    put(3, mid+17, f"{len(m.rows)} tasks", 7)
    if width >= 96:
        put(2, mid+32, spark(m.host_history, mid-34, 100), 3)
    # Show all logical cores, grouping adjacent CPUs on very large hosts.
    room = max(1, (width-9)//6)
    group = max(1, (len(m.cores)+room-1)//room)
    put(4, 1, "Cores" if group == 1 else f"×{group} avg", 7)
    for i in range(0, len(m.cores), group):
        chunk = m.cores[i:i+group]
        v = sum(chunk) / len(chunk)
        put(4, 8 + 6*(i//group), f"{v:3.0f}%", 1 if v >= 90 else 4 if v >= 65 else 3)

    items = m.visible()
    scope = f"PID {m.root} + children" if m.root is not None else "All processes"
    suffix = f"  /{m.query}" if m.query else ""
    put(6, 1, f"{scope}  ·  {len(items)}{suffix}"[:width-20], 2)
    put(6, width-18, f"{'FOLLOW  ' if m.follow else ''}{m.cursor+1 if items else 0}/{len(items)}", 4)
    desc = "↓" if m.reverse else "↑"

    def label(key, title):
        return title + (desc if m.sort == key else "")

    name_space = width-48
    header = (f"{label('pid','PID'):>7}  {label('name','PROCESS'):<{name_space}}"
              f" {'S':<3}{label('cpu','CPU%'):>8}{label('rss','RSS'):>9}{'ELAPSED':>13}")
    put(7, 0, header.ljust(width-1), 5)
    page = height-13
    # Scroll just enough to keep the current row visible.
    m.offset = max(m.offset, m.cursor - page + 1)
    m.offset = min(m.offset, m.cursor, max(0, len(items) - page))
    for i, p in enumerate(items[m.offset:m.offset+page]):
        focused = m.offset+i == m.cursor
        name = p.name if len(p.name) <= name_space else p.name[:name_space-1]+"…"
        line = (f"{p.pid:7}  {name:<{name_space}} {p.state[:3]:<3}{p.cpu:8.1f}"
                f"{compact(p.rss):>9}{p.elapsed:>13}")
        put(8+i, 0, line.ljust(width-1), 6 if focused else 2 if "blood" in p.name.lower() else 0)
    if not items:
        message = f"PID {m.root} exited or is unavailable" if m.missing() else "No matches"
        put(9, 2, message + "  ·  Esc to reset", 4)
    else:
        p = items[m.cursor]
        history = m.history[p.identity]
        put(height-5, 0, "─" * (width-1), 7)
        stats = f"  #{p.pid}  ·  parent {p.parent}  ·  {len(history)} samples"
        put(height-4, 1, p.name[:width-len(stats)-3] + stats, 2)
        put(height-3, 1, f"CPU {p.cpu:5.1f}% ", 3)
        put(height-3, 13, spark((x for x, _ in history), mid-15, max(100, max(x for x, _ in history))), 3)
        put(height-3, mid, f"RSS {compact(p.rss):>6}", 2)
        put(height-3, mid+12, spark((x for _, x in history), mid-14), 2)

    if m.editing is not None:
        put(height-1, 1, "Filter › " + m.query[-(width-37):] + "▏", 3)
        put(height-1, width-25, "Enter apply  Esc cancel", 7)
    else:
        hints = [("?", "Help"), ("/", "Find"), ("b", "Blood"), ("f", "Follow"),
                 ("↵", "Focus"), ("SPC", "Resume" if paused else "Pause"), ("q", "Quit")]
        if width >= 86:
            hints[2:2] = [("c", "CPU"), ("m", "RSS"), ("r", "Flip")]
        x = 1
        for key, action in hints:
            put(height-1, x, key, 4)
            put(height-1, x+len(key)+1, action)
            x += len(key) + len(action) + 3
    screen.refresh()
    return page


def loop(screen, model, version):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(40)
    screen.keypad(True)
    colors = palette()
    due = 0
    while True:
        if not model.paused and time.monotonic() >= due:
            model.sample()
            due = time.monotonic() + model.interval
        page = draw(screen, model, version, colors)
        screen.timeout(-1 if model.paused else max(1, int(1000*(due-time.monotonic()))))
        k = screen.getch()
        if k in (-1, curses.KEY_RESIZE):
            continue
        before = model.interval, model.paused
        if not model.key(k, page):
            return 0
        if before != (model.interval, model.paused):
            due = 0


def dashboard(args, version):
    if sys.platform not in ("darwin", "linux"):
        raise ValueError("dashboard supports macOS and Linux")
    try:
        return curses.wrapper(loop, Monitor(args.pid, args.filter, args.interval), version)
    except curses.error as exc:
        raise ValueError(f"Cannot use terminal ({exc}). Check TERM and curses support.")
    except subprocess.TimeoutExpired:
        raise ValueError("Timed out while reading system metrics")
