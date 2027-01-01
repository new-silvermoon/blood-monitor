# Blood Monitor

Compare two runs of a [Blood](https://blood-lang.org/) program, spot performance regressions, and watch a running process from the terminal. Blood Monitor is an independent Python CLI that uses [Blood’s profiler and benchmark runner](https://github.com/anomalyco/blood/blob/dev/docs/guide/perf.md). It requires no Python packages or changes to your Blood code.

## Try it in 30 seconds

With Python 3.9 or newer, clone the repository and compare two recorded runs. This example works without a Blood installation.

```sh
git clone https://github.com/new-silvermoon/blood-monitor.git
cd blood-monitor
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

The [executable](blood-monitor) is a single Python file. Run the offline tests from the repository root.

```sh
python3 test_monitor.py
```

Tested on Apple silicon macOS with Blood 0.0.29. Blood is pre-alpha and its JSON format may change. If you encounter an issue, [open a report](https://github.com/new-silvermoon/blood-monitor/issues) with your OS, Python and Blood versions, a minimal command and sanitized output.

## License

Blood Monitor is licensed under the [MIT License](LICENSE).
