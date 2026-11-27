import os
import re
import json
import subprocess
import xml.etree.ElementTree as ET
import requests

# ================= CONFIGURATION =================
MODEL_NAME = "deepseek-r1:8b"  # Or "qwen2.5-coder:7b"
OLLAMA_URL = "http://localhost:11434/api/chat"
PMD_XML_PATH = os.path.join("target", "pmd.xml")
MAX_ITERATIONS = 4
CONTEXT_PADDING = 35  # Lines above first smell and below last smell
RESULTS_DIR = "pilot_results_deepseek_sliced"

TARGETS = [
    {
        "file": os.path.join("src", "main", "java", "org", "jsoup", "nodes", "Range.java"),
        "test": "RangeTest"
    },
    {
        "file": os.path.join("src", "main", "java", "org", "jsoup", "select", "Elements.java"),
        "test": "ElementsTest"
    },
    {
        "file": os.path.join("src", "main", "java", "org", "jsoup", "helper", "W3CDom.java"),
        "test": "W3CDomTest"
    },
    {
        "file": os.path.join("src", "main", "java", "org", "jsoup", "helper", "HttpConnection.java"),
        "test": "HttpConnectionTest"
    }
]


def parse_pmd_smells(target_file_path):
    """Parses target/pmd.xml and returns a list of code smells for the specified file."""
    if not os.path.exists(PMD_XML_PATH):
        return []
    tree = ET.parse(PMD_XML_PATH)
    root = tree.getroot()
    ns = {"pmd": "http://pmd.sourceforge.net/report/2.0.0"}

    norm_target = os.path.abspath(target_file_path).lower()
    smells = []

    files = root.findall("pmd:file", ns) or root.findall("file")
    for f in files:
        fname = os.path.abspath(f.attrib.get("name", "")).lower()
        if fname == norm_target:
            violations = f.findall("pmd:violation", ns) or f.findall("violation")
            for v in violations:
                smells.append({
                    "rule": v.attrib.get("rule"),
                    "beginline": int(v.attrib.get("beginline", 1)),
                    "endline": int(v.attrib.get("endline", 1)),
                    "description": (v.text or "").strip()
                })
    return smells


def extract_target_window(lines, smells, padding=CONTEXT_PADDING):
    """Extracts a focused line window covering all reported smells to fit cleanly in 8GB VRAM."""
    min_line = min(s["beginline"] for s in smells)
    max_line = max(s["endline"] for s in smells)

    start_idx = max(0, min_line - 1 - padding)
    end_idx = min(len(lines), max_line + padding)

    # Expand window outward to the nearest blank line so we don't slice mid-statement
    while start_idx > 0 and lines[start_idx].strip() != "":
        start_idx -= 1
    while end_idx < len(lines) and lines[end_idx - 1].strip() != "":
        end_idx += 1

    return start_idx, end_idx, "".join(lines[start_idx:end_idx])


def run_mvn_test(test_class):
    """Runs Maven test compilation and executes the specified JUnit test class."""
    cmd = f"mvn test-compile test -Dtest={test_class} -Dsurefire.failIfNoSpecifiedTests=false"
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    success = (res.returncode == 0)
    errors = "\n".join([line for line in (res.stdout + "\n" + res.stderr).splitlines() if "[ERROR]" in line])
    return success, errors[-2500:] if errors else "Unknown Maven build/test error"


def run_pmd():
    """Executes the Maven PMD plugin (v3.28.0 for Java 25 compatibility)."""
    cmd = "mvn org.apache.maven.plugins:maven-pmd-plugin:3.28.0:pmd"
    subprocess.run(cmd, shell=True, capture_output=True, text=True)


def call_ollama(messages):
    """Calls the local LLM via Ollama API sized to stay strictly inside 8GB VRAM."""
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_ctx": 8192,     # Stays 100% inside 8GB VRAM (no slow CPU offloading)
            "num_predict": 4096
        }
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=180)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def extract_java_code(llm_response):
    """Strips <think> reasoning blocks and extracts clean Java code snippet."""
    cleaned = re.sub(r"<think>.*?</think>", "", llm_response, flags=re.DOTALL).strip()
    match = re.search(r"```(?:java)?\s*\n(.*?)```", cleaned, re.DOTALL)
    if match:
        return match.group(1).strip("\n") + "\n"
    return cleaned.strip("\n") + "\n"


def restore_file(file_path):
    """Restores the target file to its original clean state via git."""
    subprocess.run(f'git checkout -- "{file_path}"', shell=True, capture_output=True)


def run_experiment(target, mode="agent"):
    """Runs either a single-pass baseline or a sliced closed-loop agentic refactoring experiment."""
    file_path = target["file"]
    test_class = target["test"]
    max_steps = 1 if mode == "single_pass" else MAX_ITERATIONS

    restore_file(file_path)
    run_pmd()
    initial_smells = parse_pmd_smells(file_path)
    print(f"\n[{mode.upper()}] {os.path.basename(file_path)} | Initial Smells: {len(initial_smells)}")

    if not initial_smells:
        return {"file": os.path.basename(file_path), "mode": mode, "status": "NO_SMELLS"}

    with open(file_path, "r", encoding="utf-8") as f:
        original_lines = f.readlines()

    start_idx, end_idx, target_snippet = extract_target_window(original_lines, initial_smells)
    print(f"  -> Sliced window: lines {start_idx + 1}-{end_idx} (out of {len(original_lines)} total lines)")

    smells_text = "\n".join([
        f"- Rule: {s['rule']} (Lines {s['beginline']}-{s['endline']}): {s['description']}"
        for s in initial_smells
    ])

    system_prompt = (
        "You are an expert Java Software Engineer specializing in automated code refactoring. "
        "You are given a contiguous slice of a Java class containing PMD code smells. "
        "Refactor ONLY the provided code slice to resolve ALL reported PMD code smells while strictly "
        "preserving behavioral equivalence, method signatures, and surrounding indentation. "
        "Return ONLY the replacement Java code slice inside a ```java code block. Do not include lines outside the slice."
    )

    user_prompt = (
        f"Refactor this Java code slice from {os.path.basename(file_path)} (lines {start_idx + 1} to {end_idx}) "
        f"to fix these PMD code smells:\n{smells_text}\n\n"
        f"Code slice:\n```java\n{target_snippet}```"
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    final_smells_count = len(initial_smells)
    tests_passed = False

    for step in range(1, max_steps + 1):
        print(f"  -> Iteration {step}/{max_steps}: Querying LLM ({MODEL_NAME})...")
        reply = call_ollama(messages)
        refactored_snippet = extract_java_code(reply)

        clean_reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL).strip()
        messages.append({"role": "assistant", "content": clean_reply})

        # Splice the refactored window back into the full file
        patched_lines = original_lines[:start_idx] + [refactored_snippet] + original_lines[end_idx:]
        with open(file_path, "w", encoding="utf-8") as f:
            f.writelines(patched_lines)

        # Gate 1: Compilation & Unit Tests
        print(f"  -> Running Compilation & JUnit Tests ({test_class})...")
        tests_passed, error_log = run_mvn_test(test_class)

        if not tests_passed:
            print("  [X] Compilation/Tests failed!")
            if step < max_steps:
                messages.append({
                    "role": "user",
                    "content": (
                        f"Your refactored code slice failed compilation or JUnit tests:\n"
                        f"{error_log}\n\n"
                        "Fix the errors while still resolving the PMD code smells and preserving original signatures. "
                        "Return ONLY the replacement Java code slice in a ```java block."
                    )
                })
            continue

        # Gate 2: PMD Static Analysis Verification
        print("  [OK] Compilation & Tests passed! Running PMD verification...")
        run_pmd()
        remaining_smells = parse_pmd_smells(file_path)
        final_smells_count = len(remaining_smells)

        if final_smells_count == 0:
            print("  [SUCCESS] All code smells eliminated and JUnit tests passed!")
            break
        else:
            print(f"  [!] {final_smells_count} smells remaining in PMD report.")
            if step < max_steps:
                rem_text = "\n".join([
                    f"- Rule: {s['rule']} (Lines {s['beginline']}-{s['endline']}): {s['description']}"
                    for s in remaining_smells
                ])
                messages.append({
                    "role": "user",
                    "content": (
                        f"The code compiles and passes tests, but PMD still reports {final_smells_count} smells:\n"
                        f"{rem_text}\n\n"
                        "Refine the code slice to eliminate these remaining smells without breaking tests. "
                        "Return ONLY the replacement Java code slice in a ```java block."
                    )
                })

    # Save git diff artifact
    os.makedirs(RESULTS_DIR, exist_ok=True)
    diff_file = os.path.join(RESULTS_DIR, f"{os.path.basename(file_path)}_{mode}.diff")
    subprocess.run(f'git diff "{file_path}" > "{diff_file}"', shell=True)

    restore_file(file_path)

    return {
        "file": os.path.basename(file_path),
        "mode": mode,
        "initial_smells": len(initial_smells),
        "final_smells": final_smells_count,
        "tests_passed": tests_passed,
        "steps_used": step
    }


if __name__ == "__main__":
    results = []
    for target in TARGETS:
        res_single = run_experiment(target, mode="single_pass")
        results.append(res_single)

        res_agent = run_experiment(target, mode="agent")
        results.append(res_agent)

    run_pmd()

    with open(os.path.join(RESULTS_DIR, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("\n================ COMPARATIVE RESULTS (SLICED LOCAL AGENT) ================")
    for r in results:
        print(r)