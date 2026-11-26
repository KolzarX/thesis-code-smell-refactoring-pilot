\# Automated Code Smell Detection \& Closed-Loop AI Agent Refactoring (Pilot)



Reproducible experimental pipeline and preliminary AI Agent prototypes for a Master's Thesis investigating \*\*LLM-based and Agent-based automated code smell detection and refactoring\*\* on real-world Java repositories.



\## Repository Structure



\* `run\_pilot.py`: Reproducible baseline pipeline (`git clone` -> `git checkout <commit>` -> `mvn clean test` -> `PMD static analysis` -> `JSON/CSV export`).

\* `agent\_gemini.py`: Preliminary refactoring benchmark comparing \*\*Single-Pass LLM\*\* vs. \*\*Closed-Loop AI Agent\*\* (with Maven compile/JUnit test and PMD verification gates) using `gemini-3.8-flash`.

\* `agent\_qwen.py`: Local open-weights LLM baseline experiment using `Qwen2.5-Coder-7B` via Ollama.

\* `pilot\_output/`: Exported baseline findings (`baseline\_smells.json`, `baseline\_smells.csv`) and Maven test execution logs (`mvn\_test\_log.txt`).

\* `pilot\_results/` \& `pilot\_results\_gemini/`: Summary metrics (`summary.json`) and generated `git diff` patches for qualitative inspection.



\## Prerequisites



\* \*\*Java JDK:\*\* Tested on JDK 25 (requires `maven-pmd-plugin:3.28.0` for ASM bytecode version 69 compatibility)

\* \*\*Apache Maven:\*\* 3.9+

\* \*\*Python:\*\* 3.10+

&#x20; ```bash

&#x20; pip install google-genai requests

