import os
import re
import json
import time
import subprocess
import xml.etree.ElementTree as ET
from google import genai
from google.genai import types

# ================= CONFIGURATION =================
# Supported models: "gemini-2.5-flash" (fast, free tier) or "gemini-2.5-pro" (stronger reasoning)
MODEL_NAME = "gemini-3.8-flash"
PMD_XML_PATH = os.path.join("target", "pmd.xml")
MAX_ITERATIONS = 4

# Initialize the Gemini client (automatically reads GEMINI_API_KEY from environment variables)
# Alternatively, pass it explicitly: client = genai.Client(api_key="YOUR_API_KEY")
client = genai.Client()

# Target Java classes from jsoup and their corresponding JUnit test classes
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

    # Support both namespaced and non-namespaced PMD XML reports
    files = root.findall("pmd:file", ns) or root.findall("file")
    for f in files:
        fname = os.path.abspath(f.attrib.get("name", "")).lower()
        if fname == norm_target:
            violations = f.findall("pmd:violation", ns) or f.findall("violation")
            for v in violations:
                smells.append({
                    "rule": v.attrib.get("rule"),
                    "beginline": v.attrib.get("beginline"),
                    "endline": v.attrib.get("endline"),
                    "description": (v.text or "").strip()
                })
    return smells


def run_mvn_test(test_class):
    """Runs Maven test compilation and executes the specified JUnit test class."""
    cmd = f"mvn test-compile test -Dtest={test_class} -Dsurefire.failIfNoSpecifiedTests=false"
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    success = (res.returncode == 0)
    # Extract only [ERROR] lines to keep LLM feedback concise
    errors = "\n".join([line for line in (res.stdout + "\n" + res.stderr).splitlines() if "[ERROR]" in line])
    return success, errors[-3000:] if errors else "Unknown Maven build/test error"


def run_pmd():
    """Executes the Maven PMD plugin (v3.28.0 for Java 25 compatibility) to update target/pmd.xml."""
    cmd = "mvn org.apache.maven.plugins:maven-pmd-plugin:3.28.0:pmd"
    subprocess.run(cmd, shell=True, capture_output=True, text=True)


def call_gemini(system_prompt, conversation_history):
    """Calls the Gemini API with automatic retry and fallback across available models."""
    models_to_try = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash"]

    for attempt in range(6):
        current_model = models_to_try[attempt % len(models_to_try)]
        try:
            response = client.models.generate_content(
                model=current_model,
                contents=conversation_history,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                )
            )
            time.sleep(4)
            return response.text
        except Exception as e:
            err_str = str(e)
            if any(code in err_str for code in ["503", "429", "404", "UNAVAILABLE", "RESOURCE_EXHAUSTED"]):
                wait_time = 10 * (attempt + 1)
                print(f"    [!] Busy/Error on {current_model}. Switching/retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                raise e
    raise RuntimeError("Gemini API remained unavailable after 6 retries.")

def extract_java_code(llm_response):
    """Extracts clean Java source code from a Markdown code block."""
    match = re.search(r"```(?:java)?\s*\n(.*?)```", llm_response, re.DOTALL)
    if match:
        return match.group(1).strip() + "\n"
    return llm_response.strip() + "\n"


def restore_file(file_path):
    """Restores the target file to its original clean state via git."""
    subprocess.run(f'git checkout -- "{file_path}"', shell=True, capture_output=True)


def run_experiment(target, mode="agent"):
    """Runs either a single-pass baseline or a closed-loop agentic refactoring experiment."""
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
        original_code = f.read()

    smells_text = "\n".join([
        f"- Rule: {s['rule']} (Lines {s['beginline']}-{s['endline']}): {s['description']}"
        for s in initial_smells
    ])

    system_prompt = (
        "You are an expert Java Software Engineer specializing in automated code refactoring. "
        "Your task is to refactor the provided Java file to resolve ALL reported PMD code smells "
        "while strictly preserving behavioral equivalence and all public/protected APIs. "
        "Return ONLY the complete, valid Java source file inside a ```java code block. Do not omit any code."
    )

    user_prompt = (
        f"Refactor the following Java class to fix these PMD code smells:\n{smells_text}\n\n"
        f"Original Java file ({os.path.basename(file_path)}):\n```java\n{original_code}\n```"
    )

    conversation_history = [
        types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])
    ]

    final_smells_count = len(initial_smells)
    tests_passed = False

    for step in range(1, max_steps + 1):
        print(f"  -> Iteration {step}/{max_steps}: Querying LLM ({MODEL_NAME})...")
        reply = call_gemini(system_prompt, conversation_history)
        refactored_code = extract_java_code(reply)

        conversation_history.append(
            types.Content(role="model", parts=[types.Part.from_text(text=reply)])
        )

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(refactored_code)

        # Gate 1: Compilation & JUnit Test Verification
        print(f"  -> Running Compilation & JUnit Tests ({test_class})...")
        tests_passed, error_log = run_mvn_test(test_class)

        if not tests_passed:
            print("  [X] Compilation/Tests failed!")
            if step < max_steps:
                feedback_msg = (
                    f"Your refactored code failed compilation or JUnit tests with the following errors:\n"
                    f"{error_log}\n\n"
                    "Fix the errors while still resolving the PMD code smells and preserving all original behavior. "
                    "Return the complete Java file in a ```java block."
                )
                conversation_history.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=feedback_msg)])
                )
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
                feedback_msg = (
                    f"The code compiles and passes tests, but PMD still reports {final_smells_count} smells:\n"
                    f"{rem_text}\n\n"
                    "Please refine the code to eliminate these remaining smells without breaking tests. "
                    "Return the complete Java file in a ```java block."
                )
                conversation_history.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=feedback_msg)])
                )

    # Save git diff artifact for qualitative analysis
    os.makedirs("pilot_results_gemini", exist_ok=True)
    diff_file = os.path.join("pilot_results_gemini", f"{os.path.basename(file_path)}_{mode}.diff")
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
        # 1. Single-Pass Baseline (no feedback loop)
        res_single = run_experiment(target, mode="single_pass")
        results.append(res_single)

        # 2. Closed-Loop AI Agent (Maven Build/Tests + PMD feedback)
        res_agent = run_experiment(target, mode="agent")
        results.append(res_agent)

    # Restore baseline PMD report
    run_pmd()

    with open("pilot_results_gemini/summary.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("\n================ COMPARATIVE RESULTS (GEMINI) ================")
    for r in results:
        print(r)