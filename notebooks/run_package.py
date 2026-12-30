#!/usr/bin/env python
"""Run the notebooks of this package one after another from a terminal, keeping every cell's output, and show progress.

Put this file in the folder that holds the notebooks. Start it and leave:

    nohup python run_package.py > run_package.out 2>&1 &

See where it is at any time (this is also the text to paste when asking what to do next):

    python run_package.py --status

What it does
- Runs the notebooks in order (01, 02, ... as many as are in the folder), each in a kernel of its own, from top to
  bottom, exactly as "Run All" would, one at a time.
- After EVERY cell it saves a copy of the notebook with everything printed and shown so far, in <work>/runs/, named
  <notebook>.run.ipynb. Open that copy in Jupyter to read the output; the notebook you uploaded is not changed. When a
  notebook ends (finished or failed) a markdown copy, <notebook>.run.md, is written beside it.
- Prints one line per cell as it goes (which cell, under which heading, how long the last one took), and writes the
  same to <work>/runs/progress.log.
- If a notebook stops with an error it is tried once more after a minute; if its kernel dies (out of memory) it is
  tried up to three times. The notebooks keep what they have finished, so a second try carries on from there. If it
  still fails, the run stops there: the later notebooks need the earlier ones.
- Started again with the same command, it skips the notebooks that finished and carries on with the first that did not.
  A notebook counts as finished only if it is the same file that finished: one that was replaced since (another name
  under the same number, or other contents) is run again.
- When the last notebook finishes, the zip it wrote (reproduction_export.zip in the work folder) is given the finished
  copies of the executed notebooks and this run's log, so the zip is everything to download.
- Every notebook reads files that earlier ones wrote. So whenever a notebook is run again, the notebooks after it that
  had finished are marked "out of date": --status says so, and the next plain start runs them again. Their old tables
  and figures stay in the work folder until then and no longer go with the new results of the notebook run again.

Options
    --status            where the run is: each notebook's state and time, the cell being run, the last lines the running
                        notebook printed, memory and disk
    --only 3 5          run just these notebooks (by number), whatever their state; later ones that had finished are
                        marked out of date (start the run again to bring them up to date)
    --from 4            run from this notebook on, again
    --redo 2            mark this notebook and every later one as not done (then start the run as above)
    --list              the notebooks found, in order
    --work FOLDER       the work folder (default ~/ancestry_within_family, as in the notebooks)
    --notebooks FOLDER  where the notebooks are (default: the folder of this file)

What it does not do
- It cannot restart itself after the machine restarts, and it sends no messages anywhere.
- It does not keep the app awake: raise the app's idle auto-stop before leaving a long run.

Needs the nbclient and nbformat packages, which come with Jupyter. It reads and prints no participant data: the status
shows notebook names, times, the first line of an error, and the last lines of a notebook's own run log.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

EXPORT_ZIP = "reproduction_export.zip"   # written by the last notebook into the work folder
TRIES_AFTER_ERROR = 2          # a notebook that stops with an error is run this many times in all
TRIES_AFTER_KERNEL_DEATH = 3   # one whose kernel dies, this many
WAIT_BETWEEN_TRIES = 60        # seconds
LOG_LINES = 4                  # lines of the running notebook's own log shown by --status


def stamp(t=None):
    return (t or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")


def clock(seconds):
    seconds = int(max(seconds, 0))
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    if hours >= 48:
        return f"{hours // 24} d {hours % 24} h"
    return f"{hours} h {minutes:02d} min" if hours else (f"{minutes} min" if minutes else f"{seconds} s")


def runner_alive(pid):
    """Is the process that wrote the state still this program? (A process number can be reused after a restart.)"""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return False
    try:
        return "run_package" in Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace")
    except OSError:
        return True                      # no /proc here: the process exists, which is all that can be said


def memory_line():
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        used = 0
        for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] in ("anon", "shmem"):
                used += int(parts[1])
        if limit != "max":
            return f"memory in use: {used / 1024 ** 3:.1f} of {int(limit) / 1024 ** 3:.1f} GB"
    except (OSError, ValueError):
        pass
    return None


def disk_line(folder):
    try:
        s = os.statvfs(folder)
        return f"disk free where the work folder is: {s.f_bavail * s.f_frsize / 1024 ** 3:.0f} GB"
    except OSError:
        return None


def find_notebooks(folder):
    """The package's notebooks in the folder, in order: files named NN_<name>.ipynb (copies made by a run are left out)."""
    found, twice = {}, []
    for path in sorted(Path(folder).glob("[0-9][0-9]_*.ipynb")):
        if not path.name.endswith(".run.ipynb"):
            if int(path.name[:2]) in found:
                twice.append(f"{found[int(path.name[:2])].name} and {path.name}")
            found[int(path.name[:2])] = path
    if twice:           # two versions of the package in one folder: which notebook a number means could not be told
        raise SystemExit(f"two notebooks with one number in {folder}: {'; '.join(twice)}. Keep one version of the package in the folder (move the other notebooks out) and start again.")
    return found


def fingerprint(path):
    """What a notebook file holds, as a short hash: a step that finished counts for the file that was run, not for one that replaced it."""
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]


def refresh_export(work, folder, notebooks, log):
    """Put the finished executed copies of the notebooks, and the run's log, into the zip the last notebook wrote.

    The last notebook packs the zip in its final cell, when its own executed copy is not yet whole and its markdown copy
    does not exist. Returns the names put in, or None if there is no zip. Everything else in the zip is kept as it is."""
    target = Path(work) / EXPORT_ZIP
    if not target.exists():
        return None
    new = {}
    for path in notebooks.values():
        for ending in (".run.ipynb", ".run.md"):
            copy = Path(folder) / (path.name[:-len(".ipynb")] + ending)
            if copy.is_file():
                new[copy.name] = copy
    if Path(log).is_file():
        new[Path(log).name] = Path(log)
    part = target.with_suffix(".part")
    with zipfile.ZipFile(target) as old, zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as out:
        for item in old.infolist():
            if item.filename not in new:
                out.writestr(item, old.read(item.filename))
        for name, path in new.items():
            out.write(path, arcname=name)
    part.replace(target)
    return sorted(new)


def section_of(nb, index):
    """The nearest heading at or above a cell: what part of the notebook that cell belongs to."""
    for cell in reversed(nb.cells[:index + 1]):
        if cell.cell_type == "markdown":
            for line in cell.source.splitlines():
                if line.startswith("#"):
                    return line.lstrip("# ").strip()[:70]
    return ""


def write_markdown(run_copy):
    """A markdown copy of a run notebook beside it (its figures in a folder of the same name); nothing if nbconvert is not there."""
    try:
        import nbformat
        from nbconvert import MarkdownExporter
        body, resources = MarkdownExporter().from_notebook_node(nbformat.read(str(run_copy), as_version=4))
        target = Path(str(run_copy)[:-len(".ipynb")] + ".md")
        files = Path(str(target)[:-len(".md")] + "_files")
        for name, data in (resources.get("outputs") or {}).items():
            files.mkdir(exist_ok=True)
            (files / name).write_bytes(data)
            body = body.replace(f"]({name})", f"]({files.name}/{name})")
        target.write_text(body)
        return target
    except Exception:
        return None


def run_notebook(source, target, kernel, progress):
    """Run a notebook from the top in a new kernel, saving the copy with its output after every cell.

    progress(where, seconds of the cell before) is called before each code cell. Returns (outcome, detail): outcome is
    "done", "error" (a cell raised; detail is the first line of the error and where) or "kernel died"."""
    import nbformat
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError, DeadKernelError
    nb = nbformat.read(str(source), as_version=4)
    client = NotebookClient(nb, timeout=None, kernel_name=kernel, resources={"metadata": {"path": str(Path(source).parent)}})
    code_cells = [i for i, c in enumerate(nb.cells) if c.cell_type == "code"]
    where, last = "", None
    try:
        client.reset_execution_trackers()
        with client.setup_kernel():
            for index, cell in enumerate(nb.cells):
                if cell.cell_type == "code":
                    heading = section_of(nb, index)
                    where = f"cell {code_cells.index(index) + 1} of {len(code_cells)}" + (f": {heading}" if heading else "")
                    progress(where, None if last is None else time.time() - last)
                    last = time.time()
                client.execute_cell(cell, index)
                nbformat.write(nb, str(target))
        return "done", ""
    except DeadKernelError:
        return "kernel died", where
    except CellExecutionError as err:
        first = f"{getattr(err, 'ename', 'error')}: {' '.join(str(getattr(err, 'evalue', '')).split())}"[:300]
        return "error", f"{first} ({where})"
    finally:
        try:
            nbformat.write(nb, str(target))
        except Exception:
            pass


class Run:
    def __init__(self, notebooks, work, kernel="python3"):
        self.notebooks = find_notebooks(notebooks)
        self.work = Path(work)
        self.folder = self.work / "runs"
        self.state_file = self.folder / "state.json"
        self.progress_log = self.folder / "progress.log"
        self.kernel = kernel

    def load(self):
        state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        state.setdefault("steps", {})
        return state

    def save(self, state):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".part")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(self.state_file)

    def run_copy(self, number):
        return self.folder / (self.notebooks[number].name[:-len(".ipynb")] + ".run.ipynb")

    def say(self, text):
        line = f"{stamp()} | {text}"
        print(line, flush=True)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.progress_log, "a") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def status_text(self):
        state = self.load()
        alive = runner_alive(state.get("pid"))
        lines = [f"notebooks: {len(self.notebooks)} | the runner is " + ("running" if alive else "not running") + (f" | started {state['started']}" if state.get("started") else "")]
        for number, path in self.notebooks.items():
            s = state["steps"].get(str(number), {})
            what = s.get("state", "not run yet")
            if what == "running" and not alive:
                what = "stopped part-way (the runner is not running)"
            took = f", {clock(s['seconds'])}" if s.get("seconds") is not None else ""
            if what == "running" and s.get("began"):
                took = f", running for {clock(time.time() - s['began'])}"
            lines.append(f" {number}. {path.name}: {what}{took}" + (f" | {s['where']}" if what.startswith(("running", "stopped")) and s.get("where") else "")
                         + (f" | {s['detail']}" if s.get("detail") and what.startswith("failed") else ""))
            if what.startswith(("running", "stopped", "failed")):
                log = self.work / "run_logs" / (path.name[:-len(".ipynb")] + ".log")
                if log.exists():
                    for tail in log.read_text(errors="replace").splitlines()[-LOG_LINES:]:
                        lines.append(f"      {tail[:200]}")
        extra = [x for x in (memory_line(), disk_line(self.work if self.work.exists() else Path.home())) if x]
        lines.append(" | ".join(extra + [f"output of each notebook: {self.folder}/<notebook>.run.ipynb (and .run.md when it ends)", f"as of {stamp()}"]))
        return "\n".join(lines)

    def run(self, numbers, again=False):
        state = self.load()
        if runner_alive(state.get("pid")) and int(state.get("pid")) != os.getpid():
            print(f"a run is already going (process {state['pid']}): python run_package.py --status shows where it is")
            return 1
        state.update(pid=os.getpid(), started=stamp())
        self.save(state)
        self.say(f"run of {len(numbers)} notebook(s); every cell's output is saved in {self.folder}")
        gone = sorted(int(k) for k in state["steps"] if int(k) not in self.notebooks)
        if gone:                                              # the state of a package with more notebooks than this folder holds
            for k in gone:
                state["steps"].pop(str(k))
            self.save(state)
            self.say(f"the saved state had notebook(s) {gone}, which this folder does not have: forgotten")
        for number in numbers:
            path, key = self.notebooks[number], str(number)
            step = state["steps"].setdefault(key, {})
            if step.get("state") == "finished" and not again:
                # finished, but was it this file? A state saved before the file was recorded is trusted only if this notebook's executed copy is there.
                same = step.get("file") == fingerprint(path) if step.get("file") else (step.get("name", path.name) == path.name and self.run_copy(number).exists())
                if same:
                    self.say(f"{path.name}: finished in an earlier run, skipped (--redo {number} to run it again)")
                    continue
                self.say(f"{path.name}: notebook {number} finished in an earlier run, but as another file (another name or other contents): it is run")
            stale = [n for n in self.notebooks if n > number and state["steps"].get(str(n), {}).get("state") == "finished"]
            for n in stale:                                   # they read what this notebook is about to write again
                state["steps"][str(n)].update(state=f"out of date (finished before notebook {number} was run again)")
            if stale:
                self.say(f"{path.name} is being run again: notebook(s) {stale} finished before it and are now out of date. "
                         + ("They are run again below." if all(n in numbers for n in stale) else "Start the run again afterwards (python run_package.py) to bring them up to date."))
            began, tries, errors, deaths = time.time(), 0, 0, 0
            while True:
                tries += 1
                step.update(state="running", began=time.time(), where="starting", detail="", seconds=None, name=path.name, file=fingerprint(path))
                self.save(state)
                self.say(f"{path.name}: started" + (f" (try {tries})" if tries > 1 else ""))

                def progress(where, seconds_before):
                    step["where"] = where
                    self.save(state)
                    self.say(f"{path.name} | {where}" + (f" | the cell before took {clock(seconds_before)}" if seconds_before is not None and seconds_before >= 60 else ""))
                outcome, detail = run_notebook(path, self.run_copy(number), self.kernel, progress)
                if outcome == "done":
                    break
                errors, deaths = errors + (outcome == "error"), deaths + (outcome == "kernel died")
                self.say(f"{path.name}: {outcome}" + (f": {detail}" if detail else ""))
                if (outcome == "error" and errors >= TRIES_AFTER_ERROR) or (outcome == "kernel died" and deaths >= TRIES_AFTER_KERNEL_DEATH):
                    break
                self.say(f"{path.name}: trying again in {WAIT_BETWEEN_TRIES} s (it carries on from what it has saved)")
                time.sleep(WAIT_BETWEEN_TRIES)
            markdown = write_markdown(self.run_copy(number))
            step.update(state="finished" if outcome == "done" else f"failed ({outcome})", seconds=time.time() - began, detail=detail, ended=stamp())
            self.save(state)
            self.say(f"{path.name}: {step['state']} after {clock(step['seconds'])}; output in {self.run_copy(number).name}" + (f" and {markdown.name}" if markdown else ""))
            if outcome != "done":
                self.say("the run stops here: the later notebooks need this one. Read the error in the run copy, fix what it names, and start the run again.")
                return 2
        self.say("the run is complete")
        if max(self.notebooks) in numbers:                    # the last notebook wrote the zip of everything to download
            try:
                added = refresh_export(self.work, self.folder, self.notebooks, self.progress_log)
            except (OSError, zipfile.BadZipFile) as problem:
                added = None
                self.say(f"{EXPORT_ZIP}: could not be brought up to date ({str(problem)[:150]})")
            if added:
                self.say(f"{EXPORT_ZIP}: the finished executed notebooks and this log are in it ({len(added)} files). It is the one file to download, from {self.work}")
        return 0


def main(argv=None):
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Run the package's notebooks one after another, keeping every cell's output.")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--only", type=int, nargs="+")
    parser.add_argument("--from", dest="start", type=int)
    parser.add_argument("--redo", type=int, nargs="+")
    parser.add_argument("--work", default=str(Path.home() / "ancestry_within_family"))
    parser.add_argument("--notebooks", default=str(here))
    parser.add_argument("--kernel", default="python3")
    args = parser.parse_args(argv)
    run = Run(args.notebooks, args.work, args.kernel)
    if not run.notebooks:
        print(f"no notebook named NN_<name>.ipynb in {args.notebooks}")
        return 1
    if args.list:
        for number, path in run.notebooks.items():
            print(f" {number}. {path.name}")
        return 0
    if args.status:
        print(run.status_text())
        return 0
    unknown = [n for n in (args.only or []) + (args.redo or []) + ([args.start] if args.start else []) if n not in run.notebooks]
    if unknown:
        print(f"no notebook numbered {unknown}; there are {sorted(run.notebooks)}")
        return 1
    if args.redo:
        state = run.load()
        cleared = [n for n in sorted(run.notebooks) if n >= min(args.redo)]          # the later notebooks read what this one writes
        for n in cleared:
            state["steps"].pop(str(n), None)
        run.save(state)
        print(f"marked as not done: {cleared} (a notebook and every one after it). Start the run to carry on from there.")
        return 0
    numbers = sorted(run.notebooks)
    if args.only:
        return run.run(sorted(args.only), again=True)
    if args.start:
        return run.run([n for n in numbers if n >= args.start], again=True)
    return run.run(numbers)


if __name__ == "__main__":
    sys.exit(main())
