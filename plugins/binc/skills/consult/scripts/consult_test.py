#!/usr/bin/env python3
"""Self-test of consult.py, which `binc consult --selftest` runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consult import DIGEST_FACTS, today, ConsultParams, Consult  # noqa: E402


def instance_store_cases(repo: Path, consult: Consult, worker: str) -> list[str]:
    """Step 10c: a secondary instance reads and writes the subjects of the primary instance. Return the failed cases.

    consult is the Consult of the primary instance, with the project subject release-process, and worker is
    its Consultant. Each case reports its failure, and the cases after it still run.
    """
    import time

    failed: list[str] = []
    primary = consult.state
    review = second = None

    def keys_case() -> None:
        assert "release-process" in second.keys(), f"a Consult of the review instance lists {second.keys()}"

    def learn_case() -> None:
        before = set(consult.all_facts("release-process"))
        second.learn("release-process", [{"claim": "Each release tag is signed.", "seen": today()}])
        facts = consult.all_facts("release-process")
        new = [facts[fid][1].get("claim") for fid in facts if fid not in before]
        assert new == ["Each release tag is signed."], \
            f"a fact that the review instance learns is not in the subject of the primary instance: {new}"

    def brief_case() -> None:
        lines = second.brief("release-process")
        hired, digest = Path(lines[0]), Path(lines[1])
        assert hired.is_file() and hired.resolve().is_relative_to(review.resolve()), \
            f"the review instance's brief gives the Consultant {hired}, not a personnel file inside {review}"
        assert digest.resolve() == (primary / "consultants" / "release-process" / "digest.md").resolve(), \
            f"the review instance's brief gives the digest {digest}, not the one in the primary folder"
        assert "Each release tag is signed." in digest.read_text(), "the digest lacks the fact of the review instance"
        assert not (review / "consultants").exists(), f"the review instance has a folder {review / 'consultants'}"
        staff = json.loads((primary / "consultants.json").read_text())
        assert staff.get("release-process") == worker, \
            f"the brief of the review instance changed the Consultant of the primary instance: {staff}"

    def add_case() -> None:
        folder = second.add("t12-store", "project", "T12 store", "A subject that a secondary instance adds.")
        assert folder.resolve() == (primary / "consultants" / "t12-store").resolve(), \
            f"a project subject that the review instance adds is in {folder}, not the primary folder"
        assert "t12-store" in consult.keys(), "the primary instance does not list the subject that review added"
        try:
            consult.add("t12-store", "project", "x", "x")
            raise AssertionError("the primary instance added a project subject that the review instance has")
        except SystemExit:
            pass

    def overlay_case() -> None:
        consult.add("t12-shared", "function", "T12 shared", "A shared subject with a project overlay.")
        second.learn("t12-shared", [{"claim": "This project pins version 2.", "seen": today(), "overlay": True}])
        found = [(folder, fact) for folder, fact in consult.all_facts("t12-shared").values()
                 if fact.get("claim") == "This project pins version 2."]
        assert len(found) == 1 and found[0][0].resolve() == (primary / "consultants" / "t12-shared").resolve(), \
            f"the overlay fact of the review instance is not in the primary folder: {found}"

    def answer_case() -> None:
        hired = second.brief("release-process")[0]
        handoff, _, _ = second.record("release-process", hired, {"answer": "Tags are signed."})
        assert handoff.resolve().is_relative_to((review / "handoffs" / "consult").resolve()), \
            f"the answer of the review instance's Consultant is in {handoff}, not in its own handoffs/consult/"

    def race_case() -> None:
        # Two instances write one subject at the same time: each fact keeps its own ID.
        consult.add("t12-race", "project", "T12 race", "Two instances write here at the same time.")
        start = time.time() + 1.5
        code = ("import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "from consult import Consult, ConsultParams; "
                "c = Consult(ConsultParams(project=Path(sys.argv[2]), state=Path(sys.argv[3]))); "
                "time.sleep(max(0.0, float(sys.argv[5]) - time.time())); "
                "[c.learn('t12-race', [{'claim': f'{sys.argv[4]} fact {n}.', 'seen': '2026-12-01'}]) "
                "for n in range(40)]")
        procs = [subprocess.Popen([sys.executable, "-c", code, str(Path(__file__).resolve().parent), str(repo),
                                   str(state), label, str(start)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True)
                 for state, label in ((primary, "primary"), (review, "review"))]
        errors = [proc.communicate(timeout=120)[1].strip()[-300:] for proc in procs]
        assert all(proc.returncode == 0 for proc in procs), f"a writer failed: {errors}"
        log = primary / "consultants" / "t12-race" / "facts.jsonl"
        records = [json.loads(line) for line in log.read_text().splitlines()]
        ids = [record["id"] for record in records]
        claims = {record.get("claim") for record in records}
        assert len(ids) == 80 and len(set(ids)) == 80, \
            f"two instances wrote 80 facts at the same time, and the log has {len(set(ids))} IDs in {len(ids)} lines"
        assert len(claims) == 80, f"the log of the race holds {len(claims)} of the 80 claims"

    cases = (keys_case, learn_case, brief_case, add_case, overlay_case, answer_case, race_case)
    try:
        from binc_state import use_instance

        review, _ = use_instance(repo, "s2", "review")
        second = Consult(ConsultParams(project=repo, state=review))
    except Exception as error:  # noqa: BLE001  # with no instance, each case fails on the same cause
        for case in cases:
            failed.append(case.__name__)
            print(f"consult: FAIL {case.__name__}: no instance: {type(error).__name__}: {error}", file=sys.stderr)
        return failed
    for case in cases:
        try:
            case()
        except (Exception, SystemExit) as error:  # noqa: BLE001  # report each failing case, then fail once
            failed.append(case.__name__)
            detail = str(error) if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            print(f"consult: FAIL {case.__name__}: {detail}", file=sys.stderr)
    return failed


def selftest() -> None:
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    old = (date.today() - timedelta(days=400)).isoformat()
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        repo = base / "repo"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        (repo / "notes.txt").write_text("v1\n")
        git("add", "-A", cwd=repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x", cwd=repo)
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        os.environ["BINC_HOME"] = str(base / "home")
        consult = Consult(ConsultParams(project=repo))

        consult.add("release-process", "project", "Release process", "How this project ships.")
        consult.add("payments-api", "function", "Payments API", "The payments provider's API.")
        assert (base / "home" / "consultants" / "payments-api" / "subject.json").is_file()
        try:
            consult.add("payments-api", "project", "x", "x")
            raise AssertionError("a project subject took a shared key")
        except SystemExit:
            pass

        try:
            consult.learn("release-process", [{"claim": "Tags start with v.", "source": {"ref": "client"}}])
            raise AssertionError("a fact with no seen date passed")
        except SystemExit:
            pass
        fact = {"claim": "Tags start with v.", "seen": today()}
        assert consult.learn("release-process", [fact, fact]) == ["added f1", "refreshed f1"]
        active = [f for _, f in consult.all_facts("release-process").values() if f["status"] == "active"]
        assert len(active) == 1, active

        consult.learn("release-process", [{"claim": "Tags start with r.", "seen": today(), "supersedes": "f1"}])
        consult.learn("release-process", [{"claim": "Release notes go in CHANGES.md.", "seen": today()},
                                          {"claim": "The signing key is abc123.", "seen": today()}])
        consult.retract("release-process", "f3", "wrong file", None, purge=False)
        consult.retract("release-process", "f4", "a secret", None, purge=True)
        digest = consult.digest("release-process").read_text()
        assert "Tags start with r." in digest and "Tags start with v." not in digest, digest
        assert "CHANGES.md" not in digest and "abc123" not in digest, digest
        assert "abc123" not in (consult.state / "consultants" / "release-process" / "facts.jsonl").read_text()

        consult.learn("release-process", [{"claim": "The release branch is main.", "seen": old},
                                          {"claim": "notes.txt holds the version.", "seen": today(),
                                           "source": {"ref": "notes.txt:1"}, "commit": commit}])
        (repo / "notes.txt").write_text("v2\n")
        stale = consult.digest("release-process").read_text().split("## Check before use")[1]
        assert "release branch is main" in stale and "older than 180 days" in stale, stale
        assert "notes.txt holds the version" in stale and "changed after its commit" in stale, stale

        sid = consult.source_add("release-process", "folder", str(base / "missing"), "Read", "Team notes.")
        assert sid == "s1"
        assert "unreachable s1" in consult.brief("release-process")
        worker = consult.brief("release-process")[0]
        assert "CONSULTANT-" in worker and Path(worker).is_file(), worker
        assert consult.brief("release-process")[0] == worker, "a second brief hired another Consultant"
        store_failed = instance_store_cases(repo, consult, worker)
        for _ in range(3):
            consult.record("release-process", worker, {"sources": [{"id": "s1", "status": "unreachable"}]})
        assert any(line.startswith("release-process") and "s1 folder down" in line for line in consult.list()), \
            consult.list()

        output = {"answer": "a", "claims": [{"text": "1", "fact": "f2"}, {"text": "2", "source": {"ref": "x.md"}},
                                            {"text": "3", "fact": "f2"}, {"text": "4"}],
                  "retract": [{"fact": "f2", "reason": "r", "source": {"ref": "y"}}], "report": {"did": "d"}}
        handoff, report, conflicts = consult.record("release-process", worker, output)
        assert report["metrics"]["claim_sourced"] == [3, 4], report
        assert conflicts and handoff.is_file(), conflicts
        assert consult.all_facts("release-process")["f2"][1]["status"] == "active", "a Client fact was retracted"

        consult.add("my-licences", "client", "My licence choices", "The Client's licence choices.")
        proposal = {"new_facts": [{"claim": "Use MIT for tools.", "source": {"ref": "LICENSE"}, "seen": today()}]}
        consult.record("my-licences", worker, proposal)
        assert "Use MIT" not in consult.digest("my-licences").read_text(), "a proposed fact is in the digest"
        consult.approve("my-licences", ["f1"])
        assert "Use MIT" in consult.digest("my-licences").read_text(), "an approved fact is not in the digest"

        for location in ("https://user:pass@host/page", "https://host/page?token=abc"):
            try:
                consult.source_add("payments-api", "url", location, "WebFetch", "x")
                raise AssertionError(f"{location} passed")
            except SystemExit:
                pass

        consult.learn("payments-api", [{"claim": f"Fact number {n}.", "seen": today()} for n in range(130)])
        digest = consult.digest("payments-api").read_text()
        assert digest.count("\n- [f") == DIGEST_FACTS and "10 more active facts" in digest, digest[-300:]
    if store_failed:
        sys.exit(f"consult: selftest failed: {', '.join(store_failed)}")
    print("consult: selftest passed")


if __name__ == "__main__":
    selftest()
