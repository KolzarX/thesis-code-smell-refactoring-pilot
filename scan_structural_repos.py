import csv
import json
import os
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

RULESET_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ruleset name="Thesis Structural Code Smells Ruleset"
         xmlns="http://pmd.sourceforge.net/ruleset/2.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://pmd.sourceforge.net/ruleset/2.0.0 https://pmd.sourceforge.net/ruleset_2_0_0.xsd">

    <description>Unified PMD 7 ruleset targeting 5 structural code smells: Long Method, High Cognitive Complexity, Complex Method, Long Parameter List, and God Class.</description>

    <!-- 1. Long Method (Non-Commenting Source Statements >= 35) -->
    <rule ref="category/java/design.xml/NcssCount">
        <properties>
            <property name="methodReportLevel" value="35" />
            <property name="classReportLevel" value="500" />
        </properties>
    </rule>

    <!-- 2. High Cognitive Complexity (>= 15) -->
    <rule ref="category/java/design.xml/CognitiveComplexity">
        <properties>
            <property name="reportLevel" value="15" />
        </properties>
    </rule>

    <!-- 3. Complex Method (Cyclomatic Complexity >= 10) -->
    <rule ref="category/java/design.xml/CyclomaticComplexity">
        <properties>
            <property name="methodReportLevel" value="10" />
            <property name="classReportLevel" value="80" />
        </properties>
    </rule>

    <!-- 4. Long Parameter List (> 5 formal parameters) -->
    <rule name="LongParameterList"
          language="java"
          message="Method has more than 5 parameters (Long Parameter List)"
          class="net.sourceforge.pmd.lang.rule.xpath.XPathRule">
        <description>Detects Java methods declaring more than 5 formal parameters.</description>
        <priority>3</priority>
        <properties>
            <property name="xpath">
                <value>
<![CDATA[
//MethodDeclaration/FormalParameters[count(FormalParameter) > 5]
]]>
                </value>
            </property>
        </properties>
    </rule>

    <!-- 5. God Class & High Method Count -->
    <rule ref="category/java/design.xml/GodClass" />
    <rule ref="category/java/design.xml/TooManyMethods">
        <properties>
            <property name="maxmethods" value="20" />
        </properties>
    </rule>

</ruleset>
"""

RUNNER_POM = """<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>thesis.pmd</groupId>
    <artifactId>pmd-runner</artifactId>
    <version>1.0</version>
    <dependencies>
        <dependency>
            <groupId>net.sourceforge.pmd</groupId>
            <artifactId>pmd-java</artifactId>
            <version>7.30.0</version>
        </dependency>
    </dependencies>
</project>
"""

RUNNER_JAVA = """import java.nio.file.*;
import java.util.stream.Stream;
import net.sourceforge.pmd.PMDConfiguration;
import net.sourceforge.pmd.PmdAnalysis;

public class PmdBatchRunner {
    public static void main(String[] args) throws Exception {
        String ruleset = args[0];
        String reportXml = args[1];

        PMDConfiguration config = new PMDConfiguration();
        config.setIgnoreIncrementalAnalysis(true);
        config.addRuleSet(ruleset);
        config.setReportFormat("xml");
        config.setReportFile(Path.of(reportXml));

        try (PmdAnalysis pmd = PmdAnalysis.create(config)) {
            for (int i = 2; i < args.length; i++) {
                Path dir = Path.of(args[i]);
                if (!Files.isDirectory(dir)) continue;
                try (Stream<Path> walk = Files.walk(dir)) {
                    walk.filter(p -> Files.isRegularFile(p)
                            && p.toString().endsWith(".java")
                            && !p.getFileName().toString().equals("module-info.java"))
                        .forEach(p -> pmd.files().addFile(p));
                }
            }
            pmd.performAnalysis();
        }
    }
}
"""

REPOS = [
    {"name": "commons-math", "repo": "apache/commons-math", "ecosystem": "Apache"},
    {"name": "commons-codec", "repo": "apache/commons-codec", "ecosystem": "Apache"},
    {"name": "eclipse-collections", "repo": "eclipse-collections/eclipse-collections", "ecosystem": "Eclipse"},
    {"name": "checkstyle", "repo": "checkstyle/checkstyle", "ecosystem": "Benchmark (REFINE)"},
    {"name": "junit4", "repo": "junit-team/junit4", "ecosystem": "Benchmark (REFINE / Lit.)"},
]

SMELL_MAP = {
    "NcssCount": "Long Method",
    "CognitiveComplexity": "High Cognitive Complexity",
    "CyclomaticComplexity": "Complex Method",
    "LongParameterList": "Long Parameter List",
    "GodClass": "God Class",
    "TooManyMethods": "God Class (TooManyMethods)",
}


def setup_pmd_runner(work_root: Path):
    runner_dir = work_root / "pmd_runner"
    runner_dir.mkdir(parents=True, exist_ok=True)
    pom_path = runner_dir / "pom.xml"
    java_path = runner_dir / "PmdBatchRunner.java"
    cp_file = runner_dir / "cp.txt"
    class_file = runner_dir / "PmdBatchRunner.class"

    if not cp_file.exists() or not class_file.exists():
        pom_path.write_text(RUNNER_POM.strip() + "\n", encoding="utf-8")
        java_path.write_text(RUNNER_JAVA.strip() + "\n", encoding="utf-8")
        mvn_exe = shutil.which("mvn") or "mvn"
        subprocess.run(
            [mvn_exe, "-f", str(pom_path), "dependency:build-classpath", f"-Dmdep.outputFile={cp_file}"],
            check=True,
            capture_output=True,
            text=True,
        )
        cp = cp_file.read_text(encoding="utf-8").strip()
        subprocess.run(["javac", "-cp", cp, str(java_path)], check=True)
    else:
        cp = cp_file.read_text(encoding="utf-8").strip()

    return f"{cp}{os.pathsep}{runner_dir}"


def parse_pmd_xml(xml_path: Path, repo_dir: Path, repo_name: str):
    violations = []
    if not xml_path.exists() or xml_path.stat().st_size == 0:
        return violations
    tree = ET.parse(xml_path)
    root = tree.getroot()
    ns = {"pmd": "http://pmd.sourceforge.net/report/2.0.0"}
    files = root.findall("pmd:file", ns) or root.findall("file")
    for f_elem in files:
        file_path = f_elem.attrib.get("name", "")
        rel_path = os.path.relpath(file_path, repo_dir) if file_path else ""
        v_elems = f_elem.findall("pmd:violation", ns) or f_elem.findall("violation")
        for v in v_elems:
            rule = v.attrib.get("rule", "")
            if rule not in SMELL_MAP:
                continue
            violations.append({
                "repository": repo_name,
                "smell_category": SMELL_MAP[rule],
                "rule": rule,
                "priority": v.attrib.get("priority", ""),
                "file": rel_path,
                "class": v.attrib.get("class", ""),
                "method": v.attrib.get("method", ""),
                "beginline": int(v.attrib.get("beginline", 0)),
                "endline": int(v.attrib.get("endline", 0)),
                "description": (v.text or "").strip(),
            })
    return violations


def inspect_ismell_feature_envy(out_dir: Path):
    ismell_root = Path(os.environ.get("TEMP", "")) / "iSMELL"
    fe_dir = ismell_root / "CodeRefactoring" / "feature envy"
    if not fe_dir.exists():
        print("\n! iSMELL folder not found in %TEMP%\\iSMELL (skipping Feature Envy catalog).")
        return

    cases = []
    for sub in sorted(fe_dir.iterdir(), key=lambda p: p.name):
        if not sub.is_dir():
            continue
        java_files = [p.name for p in sub.rglob("*.java")]
        has_before_after = (sub / "before").exists() and (sub / "after").exists()
        reason_file = sub / "reason.txt"
        reason_preview = ""
        if reason_file.exists():
            try:
                reason_preview = reason_file.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0][:120]
            except Exception:
                pass
        cases.append({
            "case_id": sub.name,
            "structure": "before/after" if has_before_after else "origin/refactored",
            "java_files": "; ".join(sorted(java_files)),
            "note": reason_preview,
        })

    fe_csv = out_dir / "ismell_feature_envy_benchmark.csv"
    if cases:
        with open(fe_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(cases[0].keys()))
            writer.writeheader()
            writer.writerows(cases)

    print(f"\n=== iSMELL Feature Envy Benchmark: {len(cases)} real Java cases cataloged ===")
    for c in cases:
        print(f"  [{c['case_id']}] ({c['structure']}) -> {c['java_files']}")


def main():
    project_root = Path.cwd()
    (project_root / "thesis-pmd-ruleset.xml").write_text(RULESET_XML.strip() + "\n", encoding="utf-8")

    work_root = Path("C:/thesis_explore_tmp")
    clean_ruleset = work_root / "thesis-pmd-ruleset.xml"
    clean_ruleset.write_text(RULESET_XML.strip() + "\n", encoding="utf-8")

    out_dir = project_root / "pilot_output" / "structural_exploration"
    out_dir.mkdir(parents=True, exist_ok=True)

    full_cp = setup_pmd_runner(work_root)
    summary_rows = []

    for item in REPOS:
        name = item["name"]
        repo_dir = work_root / name
        if not repo_dir.exists():
            print(f"! Missing {repo_dir}, skipping.")
            continue
        print(f"\nScanning {item['repo']} (5 structural smells)...")
        commit_hash = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo_dir), text=True).strip()

        src_dirs = [str(p) for p in repo_dir.rglob("src/main/java") if p.is_dir()]
        report_xml = work_root / f"{name}_pmd_report.xml"
        if report_xml.exists():
            report_xml.unlink()

        cmd = ["java", "-cp", full_cp, "PmdBatchRunner", str(clean_ruleset), str(report_xml)] + src_dirs
        subprocess.run(cmd, check=True, capture_output=True, text=True)

        violations = parse_pmd_xml(report_xml, repo_dir, item["repo"])

        detail_csv = out_dir / f"{name}_structural_smells.csv"
        if violations:
            with open(detail_csv, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(violations[0].keys()))
                writer.writeheader()
                writer.writerows(violations)

        counts = Counter(v["rule"] for v in violations)
        row = {
            "repository": item["repo"],
            "ecosystem": item["ecosystem"],
            "commit": commit_hash[:12],
            "build_status": "PASS",
            "total_structural_smells": len(violations),
            "long_method_ncss": counts["NcssCount"],
            "cognitive_complexity": counts["CognitiveComplexity"],
            "complex_method_cyclomatic": counts["CyclomaticComplexity"],
            "long_parameter_list": counts["LongParameterList"],
            "god_class": counts["GodClass"] + counts["TooManyMethods"],
        }
        summary_rows.append(row)
        print("  Summary:", row)

    if summary_rows:
        with open(out_dir / "structural_repos_comparison.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
            writer.writeheader()
            writer.writerows(summary_rows)
        with open(out_dir / "structural_repos_comparison.json", "w", encoding="utf-8") as f:
            json.dump(summary_rows, f, indent=2)

    inspect_ismell_feature_envy(out_dir)
    print("\n=== DONE! All results saved to pilot_output/structural_exploration/ ===")


if __name__ == "__main__":
    main()
