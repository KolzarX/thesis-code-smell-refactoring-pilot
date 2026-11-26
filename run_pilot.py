import os
import json
import csv
import subprocess
import xml.etree.ElementTree as ET

# ================= REPRODUCIBILITY CONFIGURATION =================
REPO_URL = "https://github.com/jhy/jsoup.git"
REPO_DIR = "jsoup_target"
# Lock to a specific commit hash for 100% reproducibility (if None, locks to current HEAD)
TARGET_COMMIT = "d90d57521d931db7bf7ee464a4c0a1a9293db088"
RESULTS_DIR = "pilot_output"


def run_cmd(cmd, cwd=None):
    """Executes a shell command and returns exit code, stdout, and stderr."""
    print(f"[CMD] {cmd}")
    res = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    return res.returncode, res.stdout, res.stderr


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)

    # 1. Clone & Checkout specific commit
    if not os.path.exists(REPO_DIR):
        code, _, err = run_cmd(f"git clone {REPO_URL} {REPO_DIR}")
        if code != 0:
            raise RuntimeError(f"Git clone failed: {err}")

    if TARGET_COMMIT:
        run_cmd(f"git checkout {TARGET_COMMIT}", cwd=REPO_DIR)

    _, commit_hash, _ = run_cmd("git rev-parse HEAD", cwd=REPO_DIR)
    commit_hash = commit_hash.strip()
    print(f"[INFO] Locked Commit Hash: {commit_hash}")

    # 2. Build & JUnit Tests
    print("[INFO] Running Maven Build & JUnit Tests...")
    test_code, test_out, test_err = run_cmd("mvn clean test", cwd=REPO_DIR)
    build_success = (test_code == 0)

    with open(os.path.join(RESULTS_DIR, "mvn_test_log.txt"), "w", encoding="utf-8") as f:
        f.write(test_out + "\n" + test_err)

    # 3. Static Analysis (PMD 3.28.0 for JDK 25 compatibility)
    print("[INFO] Running PMD Static Analysis...")
    pmd_cmd = "mvn org.apache.maven.plugins:maven-pmd-plugin:3.28.0:pmd"
    pmd_code, pmd_out, pmd_err = run_cmd(pmd_cmd, cwd=REPO_DIR)

    pmd_xml_src = os.path.join(REPO_DIR, "target", "pmd.xml")
    if not os.path.exists(pmd_xml_src):
        raise RuntimeError(f"PMD XML report not generated:\n{pmd_err}")

    # 4. Export Results (XML -> JSON & CSV)
    tree = ET.parse(pmd_xml_src)
    root = tree.getroot()
    ns = {"pmd": "http://pmd.sourceforge.net/report/2.0.0"}

    findings = []
    files = root.findall("pmd:file", ns) or root.findall("file")
    for f_elem in files:
        full_path = f_elem.attrib.get("name", "")
        rel_path = full_path.split("src" + os.sep + "main" + os.sep + "java" + os.sep)[-1]
        violations = f_elem.findall("pmd:violation", ns) or f_elem.findall("violation")
        for v in violations:
            findings.append({
                "file": rel_path,
                "rule": v.attrib.get("rule"),
                "ruleset": v.attrib.get("ruleset"),
                "priority": v.attrib.get("priority"),
                "beginline": int(v.attrib.get("beginline", 0)),
                "endline": int(v.attrib.get("endline", 0)),
                "description": (v.text or "").strip()
            })

    summary = {
        "repository": REPO_URL,
        "commit": commit_hash,
        "build_and_tests_passed": build_success,
        "total_smells_detected": len(findings),
        "smells": findings
    }

    json_path = os.path.join(RESULTS_DIR, "baseline_smells.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    csv_path = os.path.join(RESULTS_DIR, "baseline_smells.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["file", "rule", "ruleset", "priority", "beginline", "endline", "description"]
        )
        writer.writeheader()
        writer.writerows(findings)

    print(f"\n[DONE] Commit: {commit_hash}")
    print(f"[DONE] Build & Tests Passed: {build_success} | Total Smells: {len(findings)}")
    print(f"[DONE] Results saved to {json_path} and {csv_path}")


if __name__ == "__main__":
    main()