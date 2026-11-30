# Automated Code Smell Detection & Refactoring — Technical Pilot

Reproducible baseline pipeline and multi-repository evaluation for building, testing, and extracting static analysis findings (**PMD** and **SonarQube**) from open-source Java repositories, developed as part of the diploma thesis preparation phase.

## Prerequisites
- **Java:** JDK 25 (Eclipse Temurin)
- **Build Tool:** Apache Maven 3.9+
- **Python:** Python 3.10+ (standard library only; no external `pip` dependencies required)
- **SonarQube Community Build** (optional, required only for `explore_repos_sonarqube.py`, running at `http://localhost:9000`)
- **Git**

## Repository Structure
- `explore_repos.py`: Automated PMD (`v3.28.0`) evaluation across 4 candidate Java repositories (`jhy/jsoup`, `FasterXML/jackson-core`, `google/gson`, `apache/commons-lang`), recording commit SHAs, JUnit test status, and violation breakdowns.
- `explore_repos_sonarqube.py`: Automated SonarQube Community evaluation across the same 4 candidate Java repositories, extracting maintainability, reliability, and security issues via the SonarQube Web API.
- `run_pilot.py`: End-to-end reproducible PMD baseline pipeline on `jhy/jsoup` (`git checkout` -> `mvn clean test` -> `PMD 3.28.0` -> `JSON`/`CSV` export).
- `pilot_output/`:
  - `baseline_smells.csv` & `baseline_smells.json`: Line-level PMD findings for `jhy/jsoup` (101 findings across 35 source files).
  - `mvn_test_log.txt`: Full Maven compilation and JUnit execution log for `jhy/jsoup`.
  - `exploration/`: Verification artifacts for the PMD 4-repository comparison (`repositories_comparison.csv`, `repositories_comparison.json`, and per-repository `*_pmd_summary.json` files).
  - `sonarqube_exploration/`: Verification artifacts for the SonarQube 4-repository comparison (`sonarqube_repositories_comparison.csv`, `sonarqube_repositories_comparison.json`, and per-repository `*_sonarqube_summary.json` files).
- `prototypes/`: Early proof-of-concept scripts exploring closed-loop LLM refactoring verification (to be finalized in the main experimental phase).

## How to Reproduce
1. Clone this repository and navigate to its root directory:
   ```bash
   git clone [https://github.com/KolzarX/thesis-code-smell-refactoring-pilot.git](https://github.com/KolzarX/thesis-code-smell-refactoring-pilot.git)
   cd thesis-code-smell-refactoring-pilot

Reproduce the 4-repository PMD comparison artifacts:

Bash
python explore_repos.py
Reproduce the detailed PMD baseline extraction on jhy/jsoup:

Bash
python run_pilot.py
(Optional) Reproduce the 4-repository SonarQube comparison (requires a local SonarQube instance at http://localhost:9000 and a valid User Token):

PowerShell
$env:SONAR_TOKEN = "<YOUR_SONARQUBE_USER_TOKEN>"
python explore_repos_sonarqube.py