# Repo Health Checker GUI

A desktop window for [franklinannan001's Repo Health Checker](https://github.com/franklinannan001/repo_health_checker). The original checker does all the work; this fork adds the window (`gui.py`).

![The window showing a scanned project, with status cards and a list of possible secrets](screenshot.png)

## Run the GUI

You need Python 3.12 or newer. First, get the code:

```bash
git clone https://github.com/lghost067/Repo_Health_Checker
cd Repo_Health_Checker
```

**Windows**

```bash
py -m pip install -r requirements-gui.txt
py gui.py
```

**Ubuntu or WSL**

```bash
sudo apt install python3-venv python3-tk
python3 -m venv ~/rhc-env
source ~/rhc-env/bin/activate
pip install -r requirements-gui.txt
python gui.py
```

Next time, you only need the `source` line and `python gui.py`.

**Mac**

Follow the Ubuntu steps without the `sudo apt` line. If `tkinter` is missing, install Python from [python.org](https://www.python.org/downloads/).

Then choose a folder that's a Git repository and press **Scan**. Only `.py` files are checked for secrets, and installed packages are ignored.

The original README, which covers the terminal version, is below.

---

# REPO HEALTH CHECKER
#### Video Demo:  https://youtu.be/QZKXyaOw_RY
#### Description:

**Repo Health Checker** is a command-line interface (CLI) security and repository hygiene auditing tool written in Python. Built for developers, open-source maintainers, and students, this application scans local Git repositories to verify the presence of essential documentation and configuration files while actively scanning Python source files for hardcoded secrets, API keys, and sensitive credentials.

Accidental exposure of credentials in version control is one of the most frequent and costly security mistakes in software development. Once an API token, private key, or authenticated database URI is committed and pushed to a remote host like GitHub, automated scraping bots can discover and exploit those credentials within seconds. Repo Health Checker acts as a fast, lightweight, pre-commit local safeguard. Before pushing code to a remote repository, a developer can run this utility against their project directory to confirm that the folder is a valid Git repository, verify that standard repository files (`README` and `.gitignore`) exist and are properly populated, and inspect every `.py` file recursively for high-risk secret patterns.

---

### Project Structure & File Breakdown

This project is organized into two primary Python files that separate the core application and scanning engine from the automated unit test suite, alongside a `requirements.txt` file for test dependencies.

#### `project.py`
`project.py` is the main executable script containing the complete implementation of the Repo Health Checker. It relies exclusively on Python's built-in standard libraries (`pathlib`, `sys`, and `re`), allowing the core scanner to run out of the box without requiring external third-party packages.

* **CLI Entry Point & Flow Control (`main`)**: When executed, `main()` prints a formatted banner and prompts the user to enter a file system path to a target directory. It handles invalid directory paths (`ValueError`) and user keyboard exits (`KeyboardInterrupt`) gracefully using `sys.exit()`. Once a valid path is confirmed, `main()` coordinates repository validation, metadata inspection, and file-by-file secret scanning, outputting clean, indented results directly to the console.
* **Path & Git Repository Validation (`get_path`, `validate_git_repo`)**: Using `pathlib.Path`, `get_path()` checks whether the user-provided path points to an existing directory on disk, raising a `ValueError` if it does not. `validate_git_repo()` then iterates through the top-level contents of that directory using regular expressions to confirm the presence of a `.git` directory, ensuring the target is an initialized Git repository before running further checks.
* **Repository Hygiene Checks (`check_readme`, `readme_length`, `check_gitignore`, `gitignore_files`)**: Healthy repositories require clear documentation and proper exclusion rules to prevent tracking local environment files. `check_readme()` searches the root directory for either a `README` or `README.md` file, and if detected, `readme_length()` reads the file and returns its total line count. Similarly, `check_gitignore()` checks for the presence of a `.gitignore` file, while `gitignore_files()` reads and outputs every listed ignore rule so the user can immediately verify whether sensitive files (such as `.env`) are excluded from version control.
* **Recursive File Discovery (`get_python_files`)**: Using `Path.glob("**/*.py")`, this function recursively searches the repository root and all nested subdirectories to build a complete list of Python source files for auditing.
* **Modular Secret Detection Engine**: The security scanner is built around 13 dedicated generator functions (`check_akia`, `check_asia`, `check_connection_strings`, `check_gho`, `check_ghp`, `check_ghs`, `check_key`, `check_link`, `check_rsa`, `check_sk_live`, `check_sk_test`, `check_xoxb`, and `check_xoxp`). Each function opens a target `.py` file using UTF-8 encoding (`errors="ignore"`) and inspects every line with regular expressions. Whenever a pattern matches, the generator yields the exact line number and credential category:
  * **AWS Access Keys**: Permanent (`AKIA` followed by 16 uppercase alphanumeric characters) and temporary session (`ASIA` followed by 16 uppercase alphanumeric characters) access key IDs.
  * **GitHub Tokens**: Personal access tokens (`ghp_`), OAuth access tokens (`gho_`), and server-to-server installation tokens (`ghs_`).
  * **Stripe API Keys**: Both test-mode (`sk_test_`) and live production (`sk_live_`) secret keys.
  * **Slack Credentials**: User tokens (`xoxp-`), bot tokens (`xoxb-`), and incoming webhook URLs (`https://hooks.slack.com/services/`).
  * **Private Keys & Database URIs**: PEM-formatted private keys (`-----BEGIN PRIVATE KEY-----` and `-----BEGIN RSA PRIVATE KEY-----`) as well as authenticated connection strings matching `scheme://username:password@hostname:port/path`.

#### `test_project.py`
`test_project.py` houses the complete automated test suite built for `pytest`. To ensure all unit tests run in complete isolation without modifying existing files or leaving behind temporary artifacts on the host system, every test function uses `pytest`'s built-in `tmp_path` fixture to dynamically generate mock repository structures during test execution.

The test file verifies all 20 helper and scanning functions defined in `project.py`:
* **Directory & Metadata Tests**: `test_get_path`, `test_validate_git_repo`, `test_check_readme`, `test_readme_length`, `test_check_gitignore`, `test_gitignore_files`, and `test_get_python_files` construct temporary directories, `.git` folders, `README` files, `.gitignore` rules, and `.py` scripts to confirm accurate path validation, file discovery, and line counting.
* **Credential Pattern Tests**: Thirteen individual test functions (`test_check_connection_strings` through `test_check_akia`) write synthetic dummy credentials into temporary Python files and assert that each generator yields the exact expected warning string and line number.

---

### Design Choices & Usage

A deliberate design choice in `project.py` was implementing each secret scanner as a Python generator using `yield` rather than returning lists. This keeps memory usage minimal when scanning large repositories and allows `main()` to iterate uniformly over a list of check functions. Additionally, because Python 3.12+ permits reusing double quotes inside f-strings (used in the banner header in `main()`), Python 3.12 or newer is recommended.
👻👻👻

#### Running the Program
```bash
python project.py
When prompted, enter the path to the local Git repository you wish to audit.

