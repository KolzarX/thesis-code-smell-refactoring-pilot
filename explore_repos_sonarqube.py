import os
import csv
import json
import time
import stat
import shutil
import base64
import tempfile
import subprocess
import collections
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# ================= CONFIGURATION =================
SONAR_HOST = "http://localhost:9000"
SONAR_TOKEN = os.environ.get("SONAR_TOKEN", "")
OUT_DIR = os.path.join("pilot_output", "sonarqube_exploration")

CANDIDATES = [
    {
        "name": "jsoup",
        "project_key": "thesis-pilot-jsoup",
        "url": "https://github.com/jhy/jsoup.git",
        "build_cmd": "mvn package -DskipTests",
        "notes": "Baseline pilot target; compiles and scans cleanly with SonarQube."
    },
    {
        "name": "jackson-core",
        "project_key": "thesis-pilot-jackson-core",
        "url": "https://github.com/FasterXML/jackson-core.git",
        "build_cmd": "mvn package -DskipTests",
        "notes": "Streaming JSON parser; scanned in clean ASCII temp workspace."
    },
    {
        "name": "gson",
        "project_key": "thesis-pilot-gson",
        "url": "https://github.com/google/gson.git",
        "build_cmd": "mvn package -DskipTests",
        "notes": "Multi-module Maven project; requires reactor packaging (mvn package -DskipTests) for test-jpms."
    },
    {
        "name": "commons-lang",
        "project_key": "thesis-pilot-commons-lang",
        "url": "https://github.com/apache/commons-lang.git",
        "build_cmd": "mvn package -DskipTests",
        "notes": "Core Java utility library; packaged without tests and scanned cleanly with SonarQube."
    }
]


def handle_remove_readonly(func, path, exc_info):
    """Clears read-only attribute on Windows Git files during cleanup."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def run_cmd(cmd, cwd=None):
    """Executes a shell command and returns (exit_code, stdout, stderr)."""
    res = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def sonar_api_get(endpoint, token):
    """Performs an authenticated GET request against the SonarQube Web API."""
    url = endpoint if endpoint.startswith("http") else f"{SONAR_HOST}{endpoint}"
    auth_str = base64.b64encode(f"{token}:".encode("utf-8")).decode("utf-8")
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {auth_str}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_report_task(repo_dir):
    """Locates target/sonar/report-task.txt in single-module or multi-module builds."""
    direct = os.path.join(repo_dir, "target", "sonar", "report-task.txt")
    if os.path.exists(direct):
        return direct
    for root, _, files in os.walk(repo_dir):
        if "report-task.txt" in files:
            return os.path.join(root, "report-task.txt")
    return None


def wait_for_background_task(report_task_path, token):
    """Polls SonarQube Compute Engine until the submitted report is indexed."""
    if not report_task_path or not os.path.exists(report_task_path):
        time.sleep(8)
        return

    task_url = None
    with open(report_task_path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("ceTaskUrl="):
                task_url = line.strip().split("=", 1)[1]
                break

    if not task_url:
        time.sleep(8)
        return

    print("        Waiting for SonarQube server indexing...")
    for _ in range(45):
        data = sonar_api_get(task_url, token)
        status = data.get("task", {}).get("status", "")
        if status == "SUCCESS":
            return
        if status in ("FAILED", "CANCELED"):
            raise RuntimeError(f"SonarQube background task failed with status: {status}")
        time.sleep(2)


def fetch_all_issues(project_key, token):
    """Fetches all issues for a project key via SonarQube REST API with pagination."""
    issues = []
    page = 1
    page_size = 500

    while True:
        query = urllib.parse.urlencode({
            "componentKeys": project_key,
            "ps": page_size,
            "p": page
        })
        data = sonar_api_get(f"/api/issues/search?{query}", token)
        batch = data.get("issues", [])
        for item in batch:
            comp = item.get("component", "")
            rel_file = comp.split(":")[-1] if ":" in comp else comp
            text_range = item.get("textRange", {})
            impacts = item.get("impacts", [])
            software_quality = impacts[0].get("softwareQuality") if impacts else item.get("type", "UNKNOWN")
            impact_severity = impacts[0].get("severity") if impacts else item.get("severity", "UNKNOWN")

            issues.append({
                "file": rel_file,
                "rule": item.get("rule", ""),
                "type": item.get("type", ""),
                "severity": item.get("severity", ""),
                "software_quality": software_quality,
                "impact_severity": impact_severity,
                "beginline": text_range.get("startLine", 0),
                "endline": text_range.get("endLine", 0),
                "effort": item.get("effort", ""),
                "description": item.get("message", "").strip()
            })

        total = data.get("total", 0)
        if page * page_size >= total or not batch:
            break
        page += 1

    return issues


def build_summary_row(payload):
    """Builds a flat summary row from a per-repository payload dictionary."""
    by_quality = payload.get("by_software_quality", {})
    by_type = payload.get("by_legacy_type", {})
    by_severity = payload.get("by_severity", {})
    return {
        "repository": payload["repository"],
        "url": payload["url"],
        "commit_sha": payload["commit_sha"],
        "total_issues": payload["total_issues"],
        "maintainability_or_smells": by_quality.get("MAINTAINABILITY", by_type.get("CODE_SMELL", 0)),
        "reliability_or_bugs": by_quality.get("RELIABILITY", by_type.get("BUG", 0)),
        "security_or_vulns": by_quality.get("SECURITY", by_type.get("VULNERABILITY", 0)),
        "high_or_major_plus": (
            by_severity.get("BLOCKER", 0)
            + by_severity.get("CRITICAL", 0)
            + by_severity.get("MAJOR", 0)
            + by_severity.get("HIGH", 0)
        ),
        "top_rules": payload.get("top_rules", {}),
        "notes": payload.get("notes", "")
    }


def evaluate_repo(cfg, temp_base, token):
    """Clones, builds, scans with SonarQube, and extracts issues for one repository."""
    name = cfg["name"]
    per_repo_path = os.path.join(OUT_DIR, f"{name}_sonarqube_summary.json")

    if os.path.exists(per_repo_path):
        with open(per_repo_path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        print(f"\n=== Skipping {name} (loaded cached result: {cached['total_issues']} issues) ===")
        return build_summary_row(cached)

    project_key = cfg["project_key"]
    repo_dir = os.path.join(temp_base, name)
    print(f"\n=== SonarQube Evaluation: {name} ({cfg['url']}) ===")

    code, _, err = run_cmd(f'git clone --depth 1 {cfg["url"]} "{repo_dir}"')
    if code != 0:
        raise RuntimeError(f"Git clone failed for {name}:\n{err}")

    _, commit_sha, _ = run_cmd("git rev-parse HEAD", cwd=repo_dir)
    print(f"  [1/3] Commit SHA: {commit_sha}")

    print(f"  [2/3] Building bytecode ({cfg['build_cmd']})...")
    comp_code, comp_out, comp_err = run_cmd(cfg["build_cmd"], cwd=repo_dir)
    if comp_code != 0:
        raise RuntimeError(f"Maven build failed for {name}:\n{comp_out[-1200:]}\n{comp_err[-1200:]}")

    print("  [3/3] Running SonarQube Maven Scanner...")
    sonar_cmd = (
        f'mvn org.sonarsource.scanner.maven:sonar-maven-plugin:sonar '
        f'"-Dsonar.projectKey={project_key}" '
        f'"-Dsonar.projectName={name}" '
        f'"-Dsonar.host.url={SONAR_HOST}" '
        f'"-Dsonar.token={token}"'
    )
    scan_code, scan_out, scan_err = run_cmd(sonar_cmd, cwd=repo_dir)
    if scan_code != 0:
        raise RuntimeError(f"SonarQube scan failed for {name}:\n{scan_out[-1200:]}\n{scan_err[-1200:]}")

    report_task = find_report_task(repo_dir)
    wait_for_background_task(report_task, token)

    issues = fetch_all_issues(project_key, token)
    by_quality = dict(collections.Counter(i["software_quality"] for i in issues))
    by_type = dict(collections.Counter(i["type"] for i in issues if i["type"]))
    by_severity = dict(collections.Counter(i["impact_severity"] for i in issues))
    top_rules = dict(collections.Counter(i["rule"] for i in issues).most_common(10))

    print(f"        Total issues: {len(issues)} | By quality: {by_quality} | By severity: {by_severity}")

    per_repo_payload = {
        "repository": name,
        "url": cfg["url"],
        "commit_sha": commit_sha,
        "analyzer": "SonarQube Community",
        "total_issues": len(issues),
        "by_software_quality": by_quality,
        "by_legacy_type": by_type,
        "by_severity": by_severity,
        "top_rules": top_rules,
        "notes": cfg["notes"],
        "issues": issues
    }
    with open(per_repo_path, "w", encoding="utf-8") as f:
        json.dump(per_repo_payload, f, indent=2, ensure_ascii=False)

    return build_summary_row(per_repo_payload)


def main():
    if not SONAR_TOKEN:
        raise ValueError("Set SONAR_TOKEN environment variable first (e.g., $env:SONAR_TOKEN='squ_...').")

    os.makedirs(OUT_DIR, exist_ok=True)
    temp_base = tempfile.mkdtemp(prefix="thesis_sonar_")
    summary_rows = []

    try:
        for cfg in CANDIDATES:
            row = evaluate_repo(cfg, temp_base, SONAR_TOKEN)
            summary_rows.append(row)
    finally:
        shutil.rmtree(temp_base, onerror=handle_remove_readonly)

    comparison_json = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "analyzer": "SonarQube Community Build",
        "repositories": summary_rows
    }
    with open(os.path.join(OUT_DIR, "sonarqube_repositories_comparison.json"), "w", encoding="utf-8") as f:
        json.dump(comparison_json, f, indent=2, ensure_ascii=False)

    csv_path = os.path.join(OUT_DIR, "sonarqube_repositories_comparison.csv")
    fieldnames = [
        "repository", "url", "commit_sha", "total_issues",
        "maintainability_or_smells", "reliability_or_bugs",
        "security_or_vulns", "high_or_major_plus", "notes"
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(summary_rows)

    print(f"\n[DONE] SonarQube multi-repository artifacts saved to {OUT_DIR}")


if __name__ == "__main__":
    main()