# Automated Code Smell Detection & Refactoring — Technical Pilot

Reproducible baseline pipeline for building, testing, and extracting static analysis findings (PMD) from open-source Java repositories, developed as part of the diploma thesis preparation phase.

## Prerequisites
- **Java:** JDK 25 (Eclipse Temurin)
- **Build Tool:** Apache Maven 3.9+
- **Python:** Python 3.10+ (standard library only; no external `pip` dependencies required)
- **Git**

## Repository Structure
- `run_pilot.py`: End-to-end reproducible pipeline (`git checkout` -> `mvn clean test` -> `PMD 3.28.0` -> `JSON`/`CSV` export).
- `pilot_output/`: Generated baseline artifacts from `jhy/jsoup`:
  - `baseline_smells.csv`: Tabular list of all detected PMD violations (`file`, `rule`, `ruleset`, `priority`, `beginline`, `endline`, `description`).
  - `baseline_smells.json`: Structured JSON report including repository URL, locked commit SHA, build/test status, total violation count, and detailed findings.
  - `mvn_test_log.txt`: Full Maven compilation and JUnit test execution log.
- `prototypes/`: Early proof-of-concept scripts exploring closed-loop LLM refactoring verification (to be finalized in the main experimental phase).

## How to Reproduce the Pilot Pipeline
1. Clone this repository and navigate to its root directory:
   ```bash
   git clone <YOUR_GITHUB_REPO_URL>
   cd thesis-refactoring-pilot
Execute the automated baseline script:

Bash
python run_pilot.py
The script automatically clones https://github.com/jhy/jsoup.git into jsoup_target/, checks out commit d90d57521d931db7bf7ee464a4c0a1a9293db088, runs the full JUnit test suite, executes maven-pmd-plugin:3.28.0:pmd, and writes all outputs to pilot_output/.

Summary of Baseline Findings (jhy/jsoup)
Locked Commit: d90d57521d931db7bf7ee464a4c0a1a9293db088

Build & JUnit Tests: Passed (mvn clean test)

Total PMD Violations: 101 across 35 Java source files

Code Style: 88 (87.1%)

Design: 8 (7.9%)

Error Prone: 4 (4.0%)

Best Practices: 1 (1.0%)