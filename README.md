# Blood Monitor

Watch a running [Blood](https://blood-lang.org/) program in a live terminal dashboard, compare benchmark runs, and catch performance regressions in CI. Blood Monitor is an independent Python CLI built on [Blood’s performance tools](https://github.com/anomalyco/blood/blob/dev/docs/guide/perf.md) and the Python standard library.

## Start the dashboard

Use an interactive UTF-8 terminal on macOS or Linux with Python 3.9+ and `curses`. No Blood installation is needed to inspect running processes.

```sh
git clone https://github.com/new-silvermoon/blood-monitor.git
cd blood-monitor
./blood-monitor dashboard
```

Press **/** to find your executable, **Enter** to apply the filter, and **Enter** again to focus on the selected process and its descendants. Press **?** for help or **q** to quit.

Here is an example of the focused view with illustrative readings.

```text
 BLOOD MONITOR  v0.2.0                             ● LIVE    1s  ·  14:36:09

 CPU  ▰▰▰▰▰▰▰▰▰▰▰············  49.0%    Load  2.03  1.82  1.17
 RAM  ▰▰▰▰▰▰▰▰▰▰▰▰▰··········  56.2%    9.0G / 16.0G     3 tasks
 Cores   85%   69%   72%   24%   63%   27%   34%   18%

 PID 4120 + children  ·  3                                    1/3
    PID  PROCESS                          S     CPU%↓      RSS      ELAPSED
   4125  pulse                            R      98.0    56.0M        00:19
   4130  worker                           R      18.1    31.0M        00:16
   4120  blood                            S       4.3     124M        00:23


───────────────────────────────────────────────────────────────────────────────
 pulse  #4125  ·  parent 4120  ·  17 samples
 CPU  98.0%  ▂▃▂▇▄▅▃▅▅▇▆▆▅▄▇▇█          RSS  56.0M  ▁▁▂▂▃▃▄▄▅▅▅▆▆▇▇██

 ? Help  / Find  b Blood  f Follow  ↵ Focus  SPC Pause  q Quit
```

To start with a particular process, pass its PID. To search by executable name, pass a filter. The default refresh interval is one second.

```sh
./blood-monitor dashboard $$                   # This shell and its children
./blood-monitor dashboard --filter blood       # Names containing blood
./blood-monitor dashboard --interval 2         # Refresh every two seconds
```

### Keyboard controls

| Keys | Action |
| --- | --- |
| ↑ ↓ or `j` `k` | Move the selection. Page Up, Page Down, Home and End scroll the list. |
| `c` `m` `n` `i` | Sort by CPU, resident memory, executable name or PID |
| `r` | Reverse the sort |
| `/` or F4 | Filter by name or PID. Ctrl-U clears the input. Enter applies and Esc cancels. |
| `b` | Toggle the filter for names containing `blood` |
| Enter | Focus on the selected process and all its descendants |
| Esc | Clear the filter, then leave the focused view |
| `f` | Keep the same process selected as the list reorders |
| Space | Pause or resume sampling |
| `+` / `-` | Refresh faster or slower, from 1 to 10 seconds |
| `?` or F1 | Show keyboard help |
| `q` or F10 | Quit |

### Reading the dashboard

- **Host meters** show CPU usage between samples, memory, and the 1, 5 and 15 minute load averages. The first CPU reading needs two samples. Narrow terminals group adjacent cores and display their average. Linux memory uses total minus available. The macOS estimate adds active, wired and compressed physical pages.
- **Process rows** use the host's `ps` readings. A multithreaded process can exceed 100% CPU. On Linux the process percentage is a lifetime average. RSS measures resident memory. K, M and G use powers of 1024. The table shows executable names and omits command arguments.
- **History** keeps up to 90 samples per running process in memory. CPU charts scale to at least 100%. RSS charts scale to the displayed range. Only the process table is filtered. The host meters always cover the whole machine.
- **Blood projects** can produce binaries with any name. Search for the built executable or focus on its parent PID. For allocations, copies and instruction counts, run `profile`.
- **Terminal support** requires at least 64 columns and 18 rows. Set `NO_COLOR=1` for monochrome. The dashboard is read-only. To stream measurements to another tool, use `watch PID --json`.

## Compare two saved profiles

From the repository root, compare two recorded runs without installing Blood.

```sh
./blood-monitor report samples/slow.json --compare samples/baseline.json
```

```text
  Metric                     Current        Baseline     Change
  Wall time               110.283 ms       55.305 ms     +99.4%
  Resident memory           1.75 MiB        1.75 MiB      +0.0%
  Heap allocations                 1               1      +0.0%
  Heap allocated           32.01 KiB       32.01 KiB      +0.0%
  Buffer copies                    0               0          =
  Binary size             222.16 KiB       222.16 KiB      +0.0%
  Instructions           793,691,879     433,625,259     +83.0%
  CPU cycles             382,689,490     186,466,539    +105.2%
  Instr. per cycle              2.07            2.33     -10.8%
```

The slower run added a second 60-million-iteration loop with the same program output. Wall time nearly doubled while memory stayed flat. Blood flagged elevated system load during these recordings, so use them to explore the report and collect your own baseline for performance decisions.

## Commands

| Command | What it measures | Requirements |
| --- | --- | --- |
| `dashboard` | Live host meters, sortable process list and per-process history | Interactive macOS or Linux terminal with `curses` |
| `profile` | Wall time, memory, allocations, copies, binary size and available CPU counters | Blood and a project entry point |
| `bench` | Median time, 95th percentile and allocations per iteration for each benchmark | Blood and public `bench_*` functions |
| `report` | One saved snapshot or a comparison with a baseline | Python only |
| `watch` | CPU and resident memory for a running process | macOS or Linux with `/bin/ps` |

Run `./blood-monitor --help` or `./blood-monitor profile --help` to see the options. If the script lacks execute permission, use `python3 blood-monitor`.

## Profile a project

[Install Blood](https://github.com/anomalyco/blood#get-started) and check that `blood --version` works. Blood Monitor checks `BLOOD_BIN` first, then searches `PATH` and `~/.blood/bin/blood`. To select a specific compiler, set `BLOOD_BIN` to its absolute path.

From the repository root, make the command available in your current terminal and run the [example project](example/main.blood).

```sh
export PATH="$PATH:$PWD"
cd example
blood-monitor profile --runs 7 --save baseline.json
blood-monitor bench --samples 15 --save before-bench.json
```

Change the implementation, keep the same input and output, then repeat the measurements on the same machine.

```sh
blood-monitor profile --runs 7 --compare baseline.json --save current.json
blood-monitor bench --samples 15 --compare before-bench.json
```

The default entry comes from a literal `entry` in `package.blood`. In your own project, you can specify the entry directly, pass program arguments after `--`, or filter benchmarks by name.

```sh
blood-monitor profile app.main --runs 11 -- input.txt
blood-monitor bench -k parse --samples 21
```

**Run only trusted projects.** Both commands compile and execute your code repeatedly. Use disposable inputs for programs that modify files or other external state. Choose a new filename for each saved snapshot. Blood Monitor refuses to overwrite existing files.

## Check a slowdown in CI

From the repository root, try this check against the included snapshots. It deliberately exits with status `2` because the slowdown exceeds 15%.

```sh
./blood-monitor report samples/slow.json \
  --compare samples/baseline.json --fail-over 15 --json
```

For a live check, use `blood-monitor bench --compare before-bench.json --fail-over 15 --json` in your project.

- The limit applies to profile wall time or each benchmark’s median time per iteration. A change exactly at the limit passes. Memory and CPU counters are informational.
- Use `--save` for a reusable snapshot. Use `--json` for a result containing `snapshot`, `change_pct`, `fail_over` and `exceeded`. Errors go to standard error.
- Comparisons require matching recorded environments and benchmark names. Profiles also check the entry point, target, build mode and a digest of the arguments and output checksum. Keep hardware, data and measurement settings consistent. Blood Monitor cannot detect every difference between runs.
- Repeat noisy timings on an idle machine. The threshold is a percentage check with no statistical significance test.

| Exit code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Execution error or incompatible snapshots |
| `2` | Slowdown exceeded the configured limit |
| `64` | Invalid arguments |
| `130` | Interrupted |

## Watch a running process

From the repository root, try three readings of the current shell. Replace `$$` with a running program’s PID to watch that program.

```sh
./blood-monitor watch $$ --interval 1 --count 3
```

Omit `--count` for continuous sampling and press Ctrl-C to stop. Add `--json` for one JSON object per line. CPU percentage uses the operating system’s reporting window. **Max seen** is the largest resident memory reading observed while polling that PID. It excludes child processes and can miss brief peaks.

## Development

Keep the [CLI](blood-monitor) and [dashboard module](blood_dashboard.py) together. The CLI imports the module only when you start the dashboard. Run all offline tests from the repository root.

```sh
python3 -m unittest discover -v
```

Tested on Apple silicon macOS with Blood 0.0.29. Blood is pre-alpha and its JSON format may change. If you encounter an issue, [open a report](https://github.com/new-silvermoon/blood-monitor/issues) with your OS, Python and Blood versions, a minimal command and sanitized output.

## License

Blood Monitor is licensed under the [MIT License](LICENSE).
