# Automated Code Smell Detection & Closed-Loop AI Agent Refactoring (Pilot)

Reproducible experimental pipeline and preliminary AI Agent prototypes for a Master's Thesis investigating **LLM-based and Agent-based automated code smell detection and refactoring** on real-world Java repositories.

## Repository Structure

* `run_pilot.py`: Reproducible baseline pipeline (`git clone` -> `git checkout <commit>` -> `mvn clean test` -> `PMD static analysis` -> `JSON/CSV export`).
* `agent_gemini.py`: Preliminary refactoring benchmark comparing **Single-Pass LLM** vs. **Closed-Loop AI Agent** (with Maven compile/JUnit test and PMD verification gates) using `gemini-3.8-flash`.
* `agent_qwen.py`: Local open-weights LLM baseline experiment using `qwen2.5-coder:7b` via Ollama.
* `agent_deepseek.py`: Local reasoning LLM experiment using `deepseek-r1:8b` via Ollama.
* `agent_openai.py`: OpenAI API prototype (`gpt-4o`) using the same closed-loop verification harness.
* `pilot_output/`: Exported baseline findings (`baseline_smells.json`, `baseline_smells.csv`) and Maven test execution logs (`mvn_test_log.txt`).
* `pilot_results_*/`: Summary metrics (`summary.json`) and generated `git diff` patches for qualitative inspection across tested models.
* `agent_local_sliced.py`: Exploratory prototype testing naive line-window slicing with `deepseek-r1:8b` to fit within 8GB VRAM. Demonstrates that naive blank-line slicing breaks syntactic boundaries (brace imbalance / missing imports), motivating AST-aware method extraction in the main thesis phase.
* `pilot_results_deepseek_sliced/`: Experimental logs and diffs from the naive window-slicing trial.

## Prerequisites

* **Java JDK:** Tested on JDK 25 (requires `maven-pmd-plugin:3.28.0` for ASM bytecode version 69 compatibility)
* **Apache Maven:** 3.9+
* **Python:** 3.10+
  ```bash
  pip install google-genai openai requests

1. Reproducing the Baseline Pipeline
The baseline script clones jhy/jsoup, locks the repository to commit d90d5752, executes the full Maven build and JUnit test suite, runs PMD static analysis, and exports all findings to structured JSON and CSV files:

Bash
python run_pilot.py
Outputs are generated under pilot_output/:

baseline_smells.json

baseline_smells.csv

mvn_test_log.txt

2. Running the Closed-Loop AI Agent Prototypes
To reproduce the comparison between Single-Pass and Closed-Loop Agentic refactoring across target classes (Range.java, Elements.java, W3CDom.java, HttpConnection.java), navigate into the target Maven repository (jsoup_target/) and run the desired agent script:

Cloud APIs (Gemini / OpenAI)
PowerShell
cd jsoup_target
$env:GEMINI_API_KEY="your_api_key_here"
python ..\agent_gemini.py
Local Open-Weights Models (Ollama)
PowerShell
ollama pull qwen2.5-coder:7b
ollama pull deepseek-r1:8b
cd jsoup_target
python ..\agent_qwen.py
python ..\agent_deepseek.py