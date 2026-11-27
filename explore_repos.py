import os
import csv
import json
import stat
import shutil
import tempfile
import subprocess
import collections
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# ================= CANDIDATE REPOSITORIES =================
CANDIDATES = [
    {
        "name": "jsoup",
        "url": "https://github.com/jhy/jsoup.git",
        "test_cmd": "mvn test",
        "notes": "Baseline pilot target; builds and passes tests cleanly on JDK 25."
    },
    {
        "name": "jackson-core",
        "url": "https://github.com/FasterXML/jackson-core.git",
        "test_cmd": "mvn test",
        "notes": "Requires ASCII workspace path for JaCoCo agent; PMD XML succeeds despite legacy site-skin warning."
    },
    {
        "name": "gson",
        "url": "https://github.com/google/gson.git",
        "test_cmd": "mvn test",
        "notes": "Builds and passes tests cleanly; contains large classes (1000+ LOC) requiring method-level slicing."
    },
    {
        "name": "commons-lang",
        "url": "https://github.com/apache/commons-lang.git",
        "test_cmd": "mvn test -Djacoco.skip=true",
        "notes": "Requires -Djacoco.skip=true on non-ASCII paths; pre-configured PMD profile yields 0 baseline smells."
    }
]

OUT_DIR = os.path.join("pilot_output", "exploration")


def handle_remove_readonly(func, path, exc_info):
    """Clears read-only attribute on Windows Git files during cleanup."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def run_cmd(cmd, cwd=None):
    """Executes a shell command and returns (exit_code, stdout, stderr)."""
    res = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def parse_pmd_summary(pmd_xml_path):
    """Extracts total violations, ruleset counts, and top rules from target/pmd.xml."""
    tree = ET.parse(pmd_xml_path)
    root = tree.getroot()
    ns = {"pmd": "http://pmd.sourceforge.net/report/2.0.0"}

    violations = root.findall(".//pmd:violation", ns) or root.findall(".//violation")
    ruleset_counts = dict(collections.Counter(v.attrib.get("ruleset", "Unknown") for v in violations))
    top_rules = dict(collections.Counter(v.attrib.get("rule", "Unknown") for v in violations).most_common(10))

    return len(violations), ruleset_counts, top_rules


def evaluate_repo(repo_cfg, temp_base):
    """Clones, locks commit, runs tests, and runs PMD 3.28.0 for a single candidate repository."""
    name = repo_cfg["name"]
    repo_dir = os.path.join(temp_base, name)
    print(f"\n=== Evaluating {name} ({repo_cfg['url']}) ===")

    code, _, err = run_cmd(f"git clone --depth 1 {repo_cfg['url']} \"{repo_dir}\"")
    if code != 0:
        raise RuntimeError(f"Clone failed for {name}: {err}")

    _, commit_sha, _ = run_cmd("git rev-parse HEAD", cwd=repo_dir)
    print(f"  [1/3] Commit SHA: {commit_sha}")

    print(f"  [2/3] Running tests ({repo_cfg['test_cmd']})...")
    test_code, _, _ = run_cmd(repo_cfg["test_cmd"], cwd=repo_dir)
    tests_passed = (test_code == 0)
    print(f"        Tests passed: {tests_passed}")

    print("  [3/3] Running PMD static analysis (v3.28.0)...")
    run_cmd("mvn org.apache.maven.plugins:maven-pmd-plugin:3.28.0:pmd", cwd=repo_dir)
    pmd_xml = os.path.join(repo_dir, "target", "pmd.xml")

    if os.path.exists(pmd_xml):
        total_smells, by_ruleset, top_rules = parse_pmd_summary(pmd_xml)
    else:
        total_smells, by_ruleset, top_rules = 0, {}, {}

    print(f"        Total PMD findings: {total_smells} | By ruleset: {by_ruleset}")

    return {
        "repository": name,
        "url": repo_cfg["url"],
        "commit_sha": commit_sha,
        "build_system": "Maven",
        "tests_passed": tests_passed,
        "total_smells": total_smells,
        "code_style": by_ruleset.get("Code Style", 0),
        "design": by_ruleset.get("Design", 0),
        "error_prone": by_ruleset.get("Error Prone", 0),
        "best_practices": by_ruleset.get("Best Practices", 0),
        "top_rules": top_rules,
        "notes": repo_cfg["notes"]
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    temp_base = tempfile.mkdtemp(prefix="thesis_pilot_")
    results = []

    try:
        for cfg in CANDIDATES:
            res = evaluate_repo(cfg, temp_base)
            results.append(res)

            per_repo_json = os.path.join(OUT_DIR, f"{cfg['name']}_pmd_summary.json")
            with open(per_repo_json, "w", encoding="utf-8") as f:
                json.dump(res, f, indent=2, ensure_ascii=False)
    finally:
        shutil.rmtree(temp_base, onerror=handle_remove_readonly)

    summary_payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "java_environment": "Eclipse Temurin JDK 25 / Apache Maven / PMD 3.28.0",
        "repositories": results
    }

    json_out = os.path.join(OUT_DIR, "repositories_comparison.json")
    with open(json_out, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=2, ensure_ascii=False)

    csv_out = os.path.join(OUT_DIR, "repositories_comparison.csv")
    fieldnames = [
        "repository", "url", "commit_sha", "build_system", "tests_passed",
        "total_smells", "code_style", "design", "error_prone", "best_practices", "notes"
    ]
    with open(csv_out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)

    print(f"\n[DONE] Multi-repository exploration artifacts saved to {OUT_DIR}")


if __name__ == "__main__":
    main()