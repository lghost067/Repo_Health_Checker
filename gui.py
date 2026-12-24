"""Desktop window for Repo Health Checker.

All the checking is done by project.py; this file only displays it.

    pip install -r requirements-gui.txt
    python gui.py
"""

import sys

if sys.version_info < (3, 12):
    sys.exit("Repo Health Checker needs Python 3.12 or newer.")

import inspect
import multiprocessing
import re
import signal
import time
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import project

BACKGROUND = "#14161B"
PANEL = "#1E2129"
BORDER = "#2B2F3A"
TEXT = "#ECEEF2"
MUTED = "#9AA1AE"
GREEN = "#4ADE80"
AMBER = "#FBBF24"
RED = "#F87171"
BUTTON = "#4F5BD5"
BUTTON_HOVER = "#404BB8"

# project.py keeps its list of checks inside main(), so find them here instead.
# Every secret check is a generator named check_*, so new ones appear by themselves.
SECRET_CHECKS = [
    function
    for name, function in inspect.getmembers(project, inspect.isgeneratorfunction)
    if name.startswith("check_")
]

# Seconds one check may spend on one file. Some patterns take practically forever
# on very long lines, so past this the check is skipped for that file.
CHECK_TIME_LIMIT = 5

# Folders of installed packages rather than the repository's own code. Virtual
# environments are recognised by their marker files, whatever they are called.
PACKAGE_FOLDERS = {"site-packages", "node_modules", ".tox", ".nox"}
ENVIRONMENT_MARKERS = ("pyvenv.cfg", "conda-meta")


@dataclass
class Finding:
    file: str
    line: int
    label: str


@dataclass
class Report:
    is_git: bool = False
    readme_lines: int | None = None
    ignore_rules: list[str] | None = None
    files_scanned: int = 0
    files_ignored: int = 0
    findings: list[Finding] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    timed_out: list[str] = field(default_factory=list)


def parse_finding(file, message):
    """Turn a "    >>> Line 3: Some Label" message into a Finding"""
    message = message.strip().removeprefix(">>>").strip()
    match = re.match(r"Line (\d+): (.+)", message)
    if match:
        return Finding(file, int(match[1]), match[2])
    return Finding(file, 0, message)


def own_python_files(repo):
    """Return the repository's own Python files, and how many others were ignored"""
    ignored_folders = {repo: False}

    def is_ignored(folder):
        if folder not in ignored_folders:
            ignored_folders[folder] = (
                is_ignored(folder.parent)
                or folder.name in PACKAGE_FOLDERS
                or any((folder / marker).exists() for marker in ENVIRONMENT_MARKERS)
            )
        return ignored_folders[folder]

    files = sorted(project.get_python_files(repo))
    own = [file for file in files if not is_ignored(file.parent)]
    return own, len(files) - len(own)


def inspect_repo(folder):
    """Do the quick checks and return a Report and the files to scan for secrets"""
    repo = project.get_path(folder)
    report = Report(is_git=project.validate_git_repo(repo))
    if not report.is_git:
        return report, []

    if project.check_readme(repo):
        report.readme_lines = project.readme_length(repo)
    if project.check_gitignore(repo):
        lines = [line.strip() for line in project.gitignore_files(repo)]
        report.ignore_rules = [l for l in lines if l and not l.startswith("#")]
    files, report.files_ignored = own_python_files(repo)
    return report, files


def scan_process(pipe, folder, files, start):
    """Run in a separate process: send the results of every check from start on"""
    # Ctrl+C is for the window, which stops this process itself.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if files is None:
            report, files = inspect_repo(folder)
            pipe.send(("repo", (report, files)))
        pipe.send(("ready", None))
        for step in range(start, len(files) * len(SECRET_CHECKS)):
            file, check = split_step(files, step)
            try:
                messages = [m for m in check(file) if m is not None]
            except OSError:
                messages = None
            pipe.send(("checked", messages))
        pipe.send(("done", None))
    except (BrokenPipeError, ConnectionResetError):
        pass  # The window was closed.
    except Exception as error:
        message = str(error).strip().removeprefix(">>>").strip()
        pipe.send(("error", message or type(error).__name__))


def split_step(files, step):
    """A step is one check on one file"""
    file, check = divmod(step, len(SECRET_CHECKS))
    return files[file], SECRET_CHECKS[check]


class Scan:
    """A scan in its own process, so that a stuck check can be stopped.

    A thread isn't enough: Python can't do anything else while it matches a
    pattern, so one slow match would freeze the window as well.
    """

    def __init__(self, folder):
        self.folder = folder
        self.files = None
        self.report = None
        self.error = None
        self.finished = False
        self.step = 0
        self._start_process()

    def _start_process(self):
        context = multiprocessing.get_context("spawn")
        self.pipe, child_pipe = context.Pipe(duplex=False)
        self.process = context.Process(
            target=scan_process,
            args=(child_pipe, self.folder, self.files, self.step),
            daemon=True,
        )
        self.process.start()
        child_pipe.close()
        self.check_started = None  # Not timing until the process is ready.

    def stop(self):
        self.finished = True
        self.process.kill()
        self.process.join()
        self.pipe.close()

    def poll(self):
        """Handle what the process has sent, for a moment. Call until finished."""
        pause = time.monotonic() + 0.03
        while self.pipe.poll():
            try:
                self._handle(*self.pipe.recv())
            except EOFError:
                self.error = "The scan stopped unexpectedly."
                self.finished = True
            if self.finished:
                self.stop()
                return
            if time.monotonic() > pause:
                return
        if (
            self.check_started is not None
            and time.monotonic() - self.check_started > CHECK_TIME_LIMIT
        ):
            self._skip_stuck_check()

    def _handle(self, kind, value):
        self.check_started = time.monotonic()
        if kind == "repo":
            self.report, self.files = value
            self.check_started = None
        elif kind == "checked":
            self._add_result(value)
        elif kind == "error":
            self.error = value
            self.finished = True
        elif kind == "done":
            self.report.files_scanned = len(self.files) - len(self.report.unreadable)
            self.report.findings.sort(key=lambda f: (f.file, f.line, f.label))
            self.finished = True

    def _add_result(self, messages):
        file, _ = split_step(self.files, self.step)
        name = str(file.relative_to(self.folder))
        if messages is not None:
            self.report.findings += [parse_finding(name, m) for m in messages]
        elif name not in self.report.unreadable:
            self.report.unreadable.append(name)
        self.step += 1

    def _skip_stuck_check(self):
        self.process.kill()
        self.process.join()
        self.pipe.close()
        file, check = split_step(self.files, self.step)
        what = check.__name__.removeprefix("check_").replace("_", " ")
        self.report.timed_out.append(f"{file.relative_to(self.folder)} ({what})")
        self.step += 1
        self._start_process()


def plural(count, word):
    return f"{count:,} {word}" + ("" if count == 1 else "s")


class StatusCard(ctk.CTkFrame):
    def __init__(self, parent, title):
        super().__init__(parent, fg_color=PANEL, corner_radius=10)
        ctk.CTkLabel(self, text=title, text_color=MUTED, height=18).pack(
            anchor="w", padx=16, pady=(12, 0)
        )
        self.value = ctk.CTkLabel(self, font=ctk.CTkFont(size=18, weight="bold"))
        self.value.pack(anchor="w", padx=16, pady=(2, 12))
        self.show("Not scanned", MUTED)

    def show(self, text, color):
        self.value.configure(text=text, text_color=color)


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BACKGROUND)
        self.title("Repo Health Checker")
        self.geometry("860x640")
        self.minsize(640, 480)
        self.scan = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(
            self,
            text="Repo Health Checker",
            text_color=TEXT,
            font=ctk.CTkFont(size=24, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 12))

        self._build_folder_row()
        self._build_cards()

        self.status = ctk.CTkLabel(self, text_color=MUTED, anchor="w", justify="left")
        self.status.grid(row=3, column=0, sticky="ew", padx=24, pady=(16, 4))
        self.say("Choose a Git repository on your computer, then scan it.")

        self._build_results()

    def _build_folder_row(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=24)
        row.grid_columnconfigure(0, weight=1)

        self.folder = ctk.CTkEntry(
            row,
            height=40,
            fg_color=PANEL,
            border_color=BORDER,
            text_color=TEXT,
            placeholder_text="Path to a repository folder",
        )
        self.folder.grid(row=0, column=0, sticky="ew")
        self.folder.bind("<Return>", lambda event: self.start_scan())

        self.choose_button = ctk.CTkButton(
            row,
            text="Choose folder",
            width=130,
            height=40,
            fg_color=PANEL,
            hover_color=BORDER,
            text_color=TEXT,
            command=self.choose_folder,
        )
        self.choose_button.grid(row=0, column=1, padx=8)

        self.scan_button = ctk.CTkButton(
            row,
            text="Scan",
            width=100,
            height=40,
            fg_color=BUTTON,
            hover_color=BUTTON_HOVER,
            command=self.start_scan,
        )
        self.scan_button.grid(row=0, column=2)

    def _build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=24, pady=(16, 0))
        row.grid_columnconfigure((0, 1, 2), weight=1, uniform="card")
        self.git_card = StatusCard(row, "Git repository")
        self.readme_card = StatusCard(row, "README")
        self.ignore_card = StatusCard(row, ".gitignore")
        self.cards = (self.git_card, self.readme_card, self.ignore_card)
        for column, card in enumerate(self.cards):
            gap = (0 if column == 0 else 6, 0 if column == 2 else 6)
            card.grid(row=0, column=column, sticky="ew", padx=gap)

    def _build_results(self):
        tabs = ctk.CTkTabview(
            self,
            fg_color=PANEL,
            corner_radius=10,
            segmented_button_fg_color=BORDER,
            segmented_button_unselected_color=BORDER,
            segmented_button_unselected_hover_color=BORDER,
            segmented_button_selected_color=BUTTON,
            segmented_button_selected_hover_color=BUTTON_HOVER,
        )
        tabs.grid(row=4, column=0, sticky="nsew", padx=24, pady=(0, 20))
        self.secrets_box = self._text_tab(tabs, "Possible secrets")
        self.rules_box = self._text_tab(tabs, ".gitignore rules")

    def _text_tab(self, tabs, name):
        tab = tabs.add(name)
        box = ctk.CTkTextbox(
            tab,
            fg_color="transparent",
            text_color=TEXT,
            wrap="none",
            font=ctk.CTkFont(family="Courier New", size=13),
        )
        box.pack(fill="both", expand=True)
        box.tag_config("file", foreground=AMBER)
        box.tag_config("muted", foreground=MUTED)
        box.configure(state="disabled")
        return box

    def say(self, text, color=MUTED):
        self.status.configure(text=text, text_color=color)

    def write(self, box, parts):
        """Replace a results box with (text, tag) pairs"""
        box.configure(state="normal")
        box.delete("1.0", "end")
        for text, tag in parts:
            box.insert("end", text, tag)
        box.configure(state="disabled")

    def choose_folder(self):
        folder = filedialog.askdirectory(title="Choose a repository", mustexist=True)
        if folder:
            self.folder.delete(0, "end")
            self.folder.insert(0, folder)

    def set_busy(self, busy):
        state = "disabled" if busy else "normal"
        self.scan_button.configure(state=state, text="Scanning…" if busy else "Scan")
        self.choose_button.configure(state=state)

    def start_scan(self):
        if self.scan_button.cget("state") == "disabled":
            return
        # Copied paths often come wrapped in quotes.
        typed = self.folder.get().strip().strip("\"'")
        if not typed:
            self.say("Choose a folder first.", AMBER)
            return

        for card in self.cards:
            card.show("…", MUTED)
        self.write(self.secrets_box, [])
        self.write(self.rules_box, [])
        self.say("Scanning…")
        self.set_busy(True)
        self.scan = Scan(Path(typed).expanduser())
        self.after(50, self._check_scan)

    def _check_scan(self):
        scan = self.scan
        scan.poll()
        if not scan.finished:
            if scan.files:
                done = scan.step // len(SECRET_CHECKS)
                self.say(f"Scanning… {done:,} of {plural(len(scan.files), 'file')}")
            self.after(50, self._check_scan)
            return
        self.set_busy(False)
        if scan.error:
            self.show_error(scan.error)
        else:
            self.show_report(scan.report)

    def destroy(self):
        if self.scan and not self.scan.finished:
            self.scan.stop()
        super().destroy()

    def show_error(self, message):
        for card in self.cards:
            card.show("Not scanned", MUTED)
        self.say(message, RED)

    def show_report(self, report):
        if not report.is_git:
            self.git_card.show("Not found", RED)
            self.readme_card.show("Not scanned", MUTED)
            self.ignore_card.show("Not scanned", MUTED)
            self.say("That folder isn't a Git repository, so it wasn't scanned.", RED)
            return

        self.git_card.show("Found", GREEN)
        if report.readme_lines is None:
            self.readme_card.show("Missing", RED)
        else:
            color = GREEN if report.readme_lines else AMBER
            self.readme_card.show(plural(report.readme_lines, "line"), color)
        if report.ignore_rules is None:
            self.ignore_card.show("Missing", RED)
            self.write(self.rules_box, [("No .gitignore in this repository.", "muted")])
        else:
            color = GREEN if report.ignore_rules else AMBER
            self.ignore_card.show(plural(len(report.ignore_rules), "rule"), color)
            rules = "\n".join(report.ignore_rules) or "The .gitignore has no rules."
            self.write(self.rules_box, [(rules, "")])

        self._show_findings(report)

    def _show_findings(self, report):
        scanned = f"Scanned {plural(report.files_scanned, 'Python file')}"
        if report.files_ignored:
            scanned += f", ignored {report.files_ignored:,} from installed packages"
        parts = []
        if report.findings:
            files = len({finding.file for finding in report.findings})
            self.say(
                f"{plural(len(report.findings), 'possible secret')} in "
                f"{plural(files, 'file')}. {scanned}.",
                AMBER,
            )
            for file, group in groupby(report.findings, key=lambda f: f.file):
                parts.append((f"{file}\n", "file"))
                for finding in group:
                    line = f"line {finding.line}" if finding.line else ""
                    parts.append((f"  {line:<11}", "muted"))
                    parts.append((f"{finding.label}\n", ""))
                parts.append(("\n", ""))
            parts.append(
                ("These are pattern matches, so check each one yourself.\n", "muted")
            )
        elif report.files_scanned:
            self.say(
                f"No secret patterns found. {scanned}.",
                AMBER if report.timed_out else GREEN,
            )
            parts.append(("Nothing found. Only .py files are scanned.\n", "muted"))
        elif not report.unreadable:
            ignored = f" {scanned}." if report.files_ignored else ""
            self.say(f"No Python files of its own in this repository.{ignored}")
            parts.append(("Only .py files are scanned for secrets.\n", "muted"))
        else:
            self.say("None of the Python files could be read.", RED)

        if report.unreadable:
            parts.append(("\nCould not read:\n", "file"))
            parts += [(f"  {name}\n", "") for name in report.unreadable]
        if report.timed_out:
            parts.append(("\nSkipped, took too long to check:\n", "file"))
            parts += [(f"  {name}\n", "") for name in report.timed_out]
        self.write(self.secrets_box, parts)


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    try:
        App().mainloop()
    except KeyboardInterrupt:
        pass
