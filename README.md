# Automated Code Smell Detection & Refactoring — Technical Pilot

Reproducible baseline pipeline and multi-repository evaluation for building, testing, and extracting static analysis findings (PMD) from open-source Java repositories, developed as part of the diploma thesis preparation phase.

## Prerequisites
- **Java:** JDK 25 (Eclipse Temurin)
- **Build Tool:** Apache Maven 3.9+
- **Python:** Python 3.10+ (standard library only; no external `pip` dependencies required)
- **Git**

## Repository Structure
- `explore_repos.py`: Automated evaluation script across 4 candidate Java repositories (`jhy/jsoup`, `FasterXML/jackson-core`, `google/gson`, `apache/commons-lang`), recording locked commit SHAs, JUnit test execution status, and PMD 3.28.0 violation breakdowns.
- `run_pilot.py`: End-to-end reproducible baseline pipeline on `jhy/jsoup` (`git checkout` -> `mvn clean test` -> `PMD 3.28.0` -> `JSON`/`CSV` export).
- `pilot_output/`:
  - `baseline_smells.csv` & `baseline_smells.json`: Line-level PMD findings for `jhy/jsoup` (101 findings across 35 source files).
  - `mvn_test_log.txt`: Full Maven compilation and JUnit execution log for `jhy/jsoup`.
  - `exploration/`: Verification artifacts for all 4 candidate repositories (`repositories_comparison.csv`, `repositories_comparison.json`, and per-repository `*_pmd_summary.json` files).
- `prototypes/`: Early proof-of-concept scripts exploring closed-loop LLM refactoring verification (to be finalized in the main experimental phase).

## How to Reproduce
1. Clone this repository and navigate to its root directory:
   ```bash
   git clone <YOUR_GITHUB_REPO_URL>
   cd thesis-refactoring-pilot

Reproduce the 4-repository exploration artifacts:

Bash
python explore_repos.py
Reproduce the detailed baseline extraction on jhy/jsoup:

Bash
python run_pilot.py
This script clones https://github.com/jhy/jsoup.git into jsoup_target/, checks out commit d90d57521d931db7bf7ee464a4c0a1a9293db088, executes the full JUnit test suite, runs maven-pmd-plugin:3.28.0:pmd, and saves all outputs under pilot_output/.

Summary of Pilot Findings
Multi-Repository Exploration (JDK 25 / Maven / PMD 3.28.0):

jhy/jsoup: Tests passed | 101 total smells (88 Code Style, 8 Design, 4 Error Prone, 1 Best Practices) — Selected for baseline pilot.

FasterXML/jackson-core: Tests passed (requires ASCII workspace path for JaCoCo agent) | 657 total smells (540 Code Style, 104 Design, 8 Error Prone, 5 Best Practices).

google/gson: Tests passed | 11 total smells across 4 core classes.

apache/commons-lang: Tests passed with -Djacoco.skip=true | 0 smells under pre-configured pom.xml ruleset.