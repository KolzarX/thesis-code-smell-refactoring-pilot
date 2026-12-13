import base64
import csv
import getpass
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

REPOS = [
    {"name": "commons-math", "repo": "apache/commons-math", "ecosystem": "Apache"},
    {"name": "commons-codec", "repo": "apache/commons-codec", "ecosystem": "Apache"},
    {"name": "eclipse-collections", "repo": "eclipse-collections/eclipse-collections", "ecosystem": "Eclipse"},
    {"name": "checkstyle", "repo": "checkstyle/checkstyle", "ecosystem": "Benchmark (REFINE)"},
    {"name": "junit4", "repo": "junit-team/junit4", "ecosystem": "Benchmark (REFINE / Lit.)"},
]

PROFILE_NAME = "Thesis-Structural-Java"

SONAR_RULES = [
    {"rule": "java:S138", "category": "Long Method", "params": "max=35"},
    {"rule": "java:S3776", "category": "High Cognitive Complexity", "params": "threshold=15"},
    {"rule": "java:S1541", "category": "Complex Method", "params": "Threshold=10"},
    {"rule": "java:S107", "category": "Long Parameter List", "params": "max=5"},
    {"rule": "java:S6539", "category": "God Class", "params": None},
    {"rule": "java:S1448", "category": "God Class (TooManyMethods)", "params": "maximumMethodThreshold=20"},
]

RULE_TO_CATEGORY = {r["rule"]: r["category"] for r in SONAR_RULES}


class SonarClient:
    def __init__(self, base_url: str, token: str = "", password: str = "admin"):
        self.base_url = base_url.rstrip("/")
        self.token = token
        if token:
            raw = f"{token}:".encode("utf-8")
        else:
            raw = f"admin:{password}".encode("utf-8")
        self.auth_header = "Basic " + base64.b64encode(raw).decode("ascii")

    def request(self, method: str, path: str, params: dict = None):
        full_url = f"{self.base_url}{path}"
        data = None
        if params:
            encoded = urllib.parse.urlencode(params)
            if method == "GET":
                full_url = f"{full_url}?{encoded}"
            else:
                data = encoded.encode("utf-8")

        req = urllib.request.Request(full_url, data=data, method=method)
        req.add_header("Authorization", self.auth_header)
        if data is not None:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            return e.code, err_body

    def ensure_structural_quality_profile(self):
        status, data = self.request("GET", "/api/qualityprofiles/search", {"language": "java"})
        if status != 200:
            return False, f"HTTP {status}: {data}"

        profile_key = None
        for p in data.get("profiles", []):
            if p.get("name") == PROFILE_NAME:
                profile_key = p.get("key")
                break

        if not profile_key:
            st, created = self.request("POST", "/api/qualityprofiles/create", {
                "language": "java",
                "name": PROFILE_NAME,
            })
            if st != 200:
                return False, f"HTTP {st}: {created}"
            profile_key = created["profile"]["key"]
            print(f"Created Quality Profile '{PROFILE_NAME}' (key={profile_key})")
        else:
            print(f"Using Quality Profile '{PROFILE_NAME}' (key={profile_key})")

        active_count = 0
        for r in SONAR_RULES:
            payload = {"key": profile_key, "rule": r["rule"]}
            if r["params"]:
                payload["params"] = r["params"]
            st, resp = self.request("POST", "/api/qualityprofiles/activate_rule", payload)
            if st not in (200, 204) and r["params"]:
                st, resp = self.request("POST", "/api/qualityprofiles/activate_rule", {
                    "key": profile_key,
                    "rule": r["rule"],
                })
            if st in (200, 204):
                active_count += 1
            else:
                print(f"  ! Warning activating {r['rule']}: HTTP {st} -> {resp}")

        print(f"Verified {active_count}/{len(SONAR_RULES)} structural rules active in '{PROFILE_NAME}'.")
        return True, profile_key

    def prepare_project(self, project_key: str, project_name: str):
        self.request("POST", "/api/projects/create", {
            "project": project_key,
            "name": project_name,
        })
        self.request("POST", "/api/qualityprofiles/add_project", {
            "language": "java",
            "qualityProfile": PROFILE_NAME,
            "project": project_key,
        })

    def wait_for_ce_task(self, repo_dir: Path, timeout_sec: int = 300):
        task_files = list(repo_dir.rglob("report-task.txt"))
        if not task_files:
            time.sleep(5)
            return
        text = task_files[0].read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"ceTaskId=([A-Za-z0-9_\-]+)", text)
        if not m:
            time.sleep(5)
            return
        task_id = m.group(1)
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            st, data = self.request("GET", "/api/ce/task", {"id": task_id})
            if st == 200:
                status = data.get("task", {}).get("status", "")
                if status == "SUCCESS":
                    return
                if status in ("FAILED", "CANCELED"):
                    print(f"  ! SonarQube background task ended with status: {status}")
                    return
            time.sleep(2)

    def fetch_all_issues(self, project_key: str, repo_name: str):
        issues = []
        page = 1
        page_size = 500
        rule_list = ",".join(RULE_TO_CATEGORY.keys())
        while True:
            st, data = self.request("GET", "/api/issues/search", {
                "componentKeys": project_key,
                "rules": rule_list,
                "resolved": "false",
                "ps": page_size,
                "p": page,
            })
            if st != 200:
                print(f"  ! Error fetching issues for {project_key}: HTTP {st}")
                break
            batch = data.get("issues", [])
            for iss in batch:
                rule = iss.get("rule", "")
                comp = iss.get("component", "")
                file_path = comp.split(":", 1)[1] if ":" in comp else comp
                text_range = iss.get("textRange") or {}
                issues.append({
                    "repository": repo_name,
                    "smell_category": RULE_TO_CATEGORY.get(rule, rule),
                    "rule": rule,
                    "severity": iss.get("severity", ""),
                    "file": file_path,
                    "beginline": text_range.get("startLine", iss.get("line", 0)),
                    "endline": text_range.get("endLine", iss.get("line", 0)),
                    "effort": iss.get("effort", ""),
                    "message": iss.get("message", ""),
                })
            total = data.get("total", 0)
            if page * page_size >= total or not batch:
                break
            page += 1
        return issues

    def fetch_measures(self, project_key: str):
        st, data = self.request("GET", "/api/measures/component", {
            "component": project_key,
            "metricKeys": "ncloc,classes,functions,complexity,cognitive_complexity",
        })
        measures = {}
        if st == 200:
            for m in data.get("component", {}).get("measures", []):
                measures[m["metric"]] = m.get("value", "0")
        return measures


def connect_with_admin_privileges(sonar_url: str):
    env_token = os.environ.get("SONAR_TOKEN", "").strip()
    if env_token:
        client = SonarClient(sonar_url, token=env_token)
        ok, msg = client.ensure_structural_quality_profile()
        if ok:
            return client, env_token, ""
        print(f"! Provided SONAR_TOKEN failed ({msg}). Trying default admin/admin...")

    # Try default admin/admin first
    client = SonarClient(sonar_url, password="admin")
    ok, msg = client.ensure_structural_quality_profile()
    if ok:
        return client, "", "admin"

    # Prompt once for either User Token (squ_...) or admin password
    print("\nAdmin authentication required to create the 'Thesis-Structural-Java' Quality Profile.")
    cred = input("Paste a SonarQube User Token (squ_...) OR enter your 'admin' password: ").strip()
    if cred.startswith(("squ_", "sqa_")):
        client = SonarClient(sonar_url, token=cred)
        ok, msg = client.ensure_structural_quality_profile()
        if not ok:
            raise RuntimeError(f"Authentication failed: {msg}")
        return client, cred, ""
    else:
        client = SonarClient(sonar_url, password=cred)
        ok, msg = client.ensure_structural_quality_profile()
        if not ok:
            raise RuntimeError(f"Authentication failed: {msg}")
        return client, "", cred


def main():
    sonar_url = os.environ.get("SONAR_HOST_URL", "http://localhost:9000").strip().rstrip("/")
    print(f"Connecting to SonarQube at {sonar_url}...")
    client, active_token, admin_pwd = connect_with_admin_privileges(sonar_url)

    work_root = Path("C:/thesis_explore_tmp")
    out_dir = Path.cwd() / "pilot_output" / "structural_exploration"
    out_dir.mkdir(parents=True, exist_ok=True)

    mvn_exe = shutil.which("mvn") or "mvn"
    git_exe = shutil.which("git") or "git"

    sonar_rows = []

    for item in REPOS:
        name = item["name"]
        repo_dir = work_root / name
        if not repo_dir.exists():
            print(f"! Missing {repo_dir}, skipping.")
            continue

        project_key = f"thesis_{name.replace('-', '_')}"
        print(f"\n==========================================")
        print(f"SonarQube Scanning: {item['repo']} ({item['ecosystem']})")
        print(f"==========================================")

        commit_hash = subprocess.check_output([git_exe, "rev-parse", "HEAD"], cwd=str(repo_dir), text=True).strip()
        client.prepare_project(project_key, f"Thesis - {item['repo']}")

        cmd = [
            mvn_exe,
            "test-compile",
            "org.sonarsource.scanner.maven:sonar-maven-plugin:sonar",
            f"-Dsonar.host.url={sonar_url}",
            f"-Dsonar.projectKey={project_key}",
            f"-Dsonar.projectName=Thesis - {item['repo']}",
            "-Dsonar.skip=false",
            "-Dsonar.scm.disabled=true",
            "-Dsonar.exclusions=**/module-info.java,**/test/**,**/src/test/**",
            "-Djacoco.skip=true",
            "-Drat.skip=true",
            "-Dcheckstyle.skip=true",
            "-Dspotbugs.skip=true",
            "-Denforcer.skip=true",
        ]
        if active_token:
            cmd.append(f"-Dsonar.token={active_token}")
        else:
            cmd.extend(["-Dsonar.login=admin", f"-Dsonar.password={admin_pwd}"])

        proc = subprocess.run(cmd, cwd=str(repo_dir), capture_output=True, text=True)
        if proc.returncode != 0:
            err_lines = [l for l in proc.stdout.splitlines() if "[ERROR]" in l]
            print("  ! Maven Sonar error:", "\n    ".join(err_lines[:6]))
            continue

        print("  Waiting for SonarQube server analysis...")
        client.wait_for_ce_task(repo_dir)

        issues = client.fetch_all_issues(project_key, item["repo"])
        measures = client.fetch_measures(project_key)

        detail_csv = out_dir / f"{name}_sonarqube_smells.csv"
        if issues:
            with open(detail_csv, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(issues[0].keys()))
                writer.writeheader()
                writer.writerows(issues)

        counts = Counter(i["rule"] for i in issues)
        row = {
            "repository": item["repo"],
            "ecosystem": item["ecosystem"],
            "commit": commit_hash[:12],
            "ncloc": int(measures.get("ncloc", 0)),
            "classes": int(measures.get("classes", 0)),
            "methods": int(measures.get("functions", 0)),
            "sonar_total_structural": len(issues),
            "sonar_long_method_S138": counts["java:S138"],
            "sonar_cognitive_S3776": counts["java:S3776"],
            "sonar_complex_method_S1541": counts["java:S1541"],
            "sonar_long_param_S107": counts["java:S107"],
            "sonar_god_class_S6539_S1448": counts["java:S6539"] + counts["java:S1448"],
        }
        sonar_rows.append(row)
        print("  SonarQube Summary:", row)

    if sonar_rows:
        sonar_csv = out_dir / "sonarqube_repos_comparison.csv"
        with open(sonar_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(sonar_rows[0].keys()))
            writer.writeheader()
            writer.writerows(sonar_rows)
        with open(out_dir / "sonarqube_repos_comparison.json", "w", encoding="utf-8") as f:
            json.dump(sonar_rows, f, indent=2)

        pmd_csv = out_dir / "structural_repos_comparison.csv"
        if pmd_csv.exists():
            with open(pmd_csv, encoding="utf-8") as f:
                pmd_by_repo = {r["repository"]: r for r in csv.DictReader(f)}
            combined = []
            for sr in sonar_rows:
                pr = pmd_by_repo.get(sr["repository"], {})
                combined.append({
                    "repository": sr["repository"],
                    "ecosystem": sr["ecosystem"],
                    "ncloc": sr["ncloc"],
                    "pmd_total": pr.get("total_structural_smells", 0),
                    "sonar_total": sr["sonar_total_structural"],
                    "pmd_long_method": pr.get("long_method_ncss", 0),
                    "sonar_long_method": sr["sonar_long_method_S138"],
                    "pmd_cognitive": pr.get("cognitive_complexity", 0),
                    "sonar_cognitive": sr["sonar_cognitive_S3776"],
                    "pmd_complex": pr.get("complex_method_cyclomatic", 0),
                    "sonar_complex": sr["sonar_complex_method_S1541"],
                    "pmd_long_param": pr.get("long_parameter_list", 0),
                    "sonar_long_param": sr["sonar_long_param_S107"],
                    "pmd_god_class": pr.get("god_class", 0),
                    "sonar_god_class": sr["sonar_god_class_S6539_S1448"],
                })
            with open(out_dir / "combined_pmd_sonarqube_comparison.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(combined[0].keys()))
                writer.writeheader()
                writer.writerows(combined)

    print("\n=== DONE! SonarQube & Combined results saved to pilot_output/structural_exploration/ ===")


if __name__ == "__main__":
    main()
