# Automated Code Smell Detection & Closed-Loop AI Agent Refactoring (Pilot)

Reproducible experimental pipeline and preliminary AI Agent prototypes for a Master's Thesis investigating **LLM-based and Agent-based automated code smell detection and refactoring** on real-world Java repositories.

## Repository Structure

* `run_pilot.py`: Reproducible baseline pipeline (`git clone` -> `git checkout <commit>` -> `mvn clean test` -> `PMD static analysis` -> `JSON/CSV export`).
* `agent_gemini.py`: Preliminary refactoring benchmark comparing **Single-Pass LLM** vs. **Closed-Loop AI Agent** (with Maven compile/JUnit test and PMD verification gates) using `gemini-3.8-flash`.
* `agent_qwen.py`: Local open-weights LLM baseline experiment using `Qwen2.5-Coder-7B` via Ollama.
* `pilot_output/`: Exported baseline findings (`baseline_smells.json`, `baseline_smells.csv`) and Maven test execution logs (`mvn_test_log.txt`).
* `pilot_results/` & `pilot_results_gemini/`: Summary metrics (`summary.json`) and generated `git diff` patches for qualitative inspection.

## Prerequisites

* **Java JDK:** Tested on JDK 25 (requires `maven-pmd-plugin:3.28.0` for ASM bytecode version 69 compatibility)
* **Apache Maven:** 3.9+
* **Python:** 3.10+
  ```bash
  pip install google-genai requests

1. Reproducing the Baseline Pipeline
The baseline script clones jhy/jsoup, locks the repository to commit d90d57521d931db7bf7ee464a4c0a1a9..., executes the full Maven build and JUnit test suite, runs PMD static analysis, and exports all findings to structured JSON and CSV files:

Bash
python run_pilot.py
Outputs are generated under pilot_output/:

baseline_smells.json

baseline_smells.csv

mvn_test_log.txt

2. Running the Closed-Loop AI Agent Prototype
To reproduce the preliminary comparison between Single-Pass and Closed-Loop Agentic refactoring across target classes (Range.java, Elements.java, W3CDom.java, HttpConnection.java):

Navigate into the cloned jsoup_target/ directory (or ensure agent_gemini.py is placed inside the target Maven project root).

Set your Gemini API key and execute:

PowerShell
$env:GEMINI_API_KEY="your_api_key_here"
python agent_gemini.py
Summary metrics and git diff artifacts are saved under pilot_results_gemini/.

(For local execution via Ollama with qwen2.5-coder:7b, run ollama pull qwen2.5-coder:7b followed by python agent_qwen.py).