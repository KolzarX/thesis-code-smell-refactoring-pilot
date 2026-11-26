import os
import re
import json
import subprocess
import xml.etree.ElementTree as ET
import requests

# ================= ΡΥΘΜΙΣΕΙΣ =================
MODEL_NAME = "qwen2.5-coder:7b"
OLLAMA_URL = "http://localhost:11434/api/chat"
PMD_XML_PATH = os.path.join("target", "pmd.xml")
MAX_ITERATIONS = 4

# Οι 4 target κλάσεις από το jsoup και τα αντίστοιχα JUnit test classes τους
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
    """Διαβάζει το target/pmd.xml και επιστρέφει λίστα με τα smells του συγκεκριμένου αρχείου."""
    if not os.path.exists(PMD_XML_PATH):
        return []
    tree = ET.parse(PMD_XML_PATH)
    root = tree.getroot()
    ns = {"pmd": "http://pmd.sourceforge.net/report/2.0.0"}

    norm_target = os.path.abspath(target_file_path).lower()
    smells = []

    # Υποστήριξη με ή χωρίς XML namespace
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
    """Εκτελεί mvn test-compile και το αντίστοιχο JUnit test."""
    cmd = f"mvn test-compile test -Dtest={test_class} -Dsurefire.failIfNoSpecifiedTests=false"
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    success = (res.returncode == 0)
    # Κρατάμε μόνο τις γραμμές [ERROR] για να μην γεμίσει το context του LLM
    errors = "\n".join([line for line in (res.stdout + "\n" + res.stderr).splitlines() if "[ERROR]" in line])
    return success, errors[-2500:] if errors else "Unknown Maven error"


def run_pmd():
    """Εκτελεί το PMD plugin για ενημέρωση του target/pmd.xml."""
    cmd = "mvn org.apache.maven.plugins:maven-pmd-plugin:3.25.0:pmd"
    subprocess.run(cmd, shell=True, capture_output=True, text=True)


def call_ollama(messages):
    """Καλεί το τοπικό μοντέλο μέσω Ollama API."""
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.1,  # Χαμηλή θερμοκρασία για σταθερό κώδικα χωρίς hallucinations
            "num_ctx": 16384     # Μεγάλο context window (χωράει άνετα στην 3060 Ti 8GB)
        }
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=300)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def extract_java_code(llm_response):
    """Εξάγει καθαρό Java κώδικα από markdown code block."""
    match = re.search(r"```(?:java)?\s*\n(.*?)```", llm_response, re.DOTALL)
    if match:
        return match.group(1).strip() + "\n"
    return llm_response.strip() + "\n"


def restore_file(file_path):
    """Επαναφέρει το αρχείο στην αρχική του κατάσταση μέσω git."""
    subprocess.run(f'git checkout -- "{file_path}"', shell=True, capture_output=True)


def run_experiment(target, mode="agent"):
    file_path = target["file"]
    test_class = target["test"]
    max_steps = 1 if mode == "single_pass" else MAX_ITERATIONS

    restore_file(file_path)
    run_pmd()
    initial_smells = parse_pmd_smells(file_path)
    print(f"\n[{mode.upper()}] {os.path.basename(file_path)} | Αρχικά Smells: {len(initial_smells)}")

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

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    final_smells_count = len(initial_smells)
    tests_passed = False

    for step in range(1, max_steps + 1):
        print(f"  -> Επανάληψη {step}/{max_steps}: Κλήση LLM ({MODEL_NAME})...")
        reply = call_ollama(messages)
        refactored_code = extract_java_code(reply)
        messages.append({"role": "assistant", "content": reply})

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(refactored_code)

        # Gate 1: Compilation & Unit Tests
        print(f"  -> Έλεγχος Compilation & JUnit ({test_class})...")
        tests_passed, error_log = run_mvn_test(test_class)

        if not tests_passed:
            print("  [X] Αποτυχία Compilation/Tests!")
            if step < max_steps:
                messages.append({
                    "role": "user",
                    "content": (
                        f"Your refactored code failed compilation or JUnit tests with the following errors:\n"
                        f"{error_log}\n\n"
                        "Fix the errors while still resolving the PMD code smells and preserving all original behavior. "
                        "Return the complete Java file in a ```java block."
                    )
                })
            continue

        # Gate 2: PMD Static Analysis Verification
        print("  [OK] Compilation & Tests πέρασαν! Έλεγχος PMD...")
        run_pmd()
        remaining_smells = parse_pmd_smells(file_path)
        final_smells_count = len(remaining_smells)

        if final_smells_count == 0:
            print("  [SUCCESS] Όλα τα code smells εξαλείφθηκαν και τα tests πέρασαν!")
            break
        else:
            print(f"  [!] Απομένουν {final_smells_count} smells στο PMD.")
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
                        "Please refine the code to eliminate these remaining smells without breaking tests. "
                        "Return the complete Java file in a ```java block."
                    )
                })

    # Αποθήκευση του git diff για παρουσίαση στη διπλωματική
    os.makedirs("pilot_results", exist_ok=True)
    diff_file = os.path.join("pilot_results", f"{os.path.basename(file_path)}_{mode}.diff")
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
        # 1. Τρέχουμε Single-Pass (χωρίς feedback)
        res_single = run_experiment(target, mode="single_pass")
        results.append(res_single)

        # 2. Τρέχουμε Closed-Loop AI Agent (PMD + Maven Tests feedback)
        res_agent = run_experiment(target, mode="agent")
        results.append(res_agent)

    # Επαναφορά αρχικού PMD report
    run_pmd()

    with open("pilot_results/summary.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("\n================ ΣΥΓΚΡΙΤΙΚΑ ΑΠΟΤΕΛΕΣΜΑΤΑ ================")
    for r in results:
        print(r)