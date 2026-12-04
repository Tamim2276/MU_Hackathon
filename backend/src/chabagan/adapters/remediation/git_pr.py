"""Git pull-request remediation (R11, R9): desired state changes through a PR saga, never out of band.

One local repository per run under `<gitops_dir>/<run_id>/<repo>` holds the desired state the GitOps
controller syncs from. A revert is a saga:

    open_pr   branch `revert/<action>-<field>` with a field-level change; the PR record keeps the diff
    ci        the document must parse and satisfy the value rules (a 0 pool limit fails CI)
    approve   the plan step was approved by a human (L1); recorded on the PR
    merge     main moves to the PR head
    sync      when the owning controller would apply it (deny window end, auto-sync delay, Flux interval);
              only then does the live value change (`GitOpsSync` calls `sync`)

Compensation runs the steps done in reverse: undo the sync (live value back), re-apply the previous
revision on main as a new commit, close the PR. Auto-sync is never turned off by this saga, so there is
nothing to re-enable; that is recorded on the PR.

The repository is a small content-addressed store (commits = sha1 of parent + tree + message), so it
needs no `git` binary in the container; every commit, branch and diff is still on disk to inspect.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import yaml

from chabagan.application.ports.remediation import RemediationCommand, RemediationResult
from chabagan.domain.remediation.pull_request import (
    PullRequest,
    base_document,
    ci_errors,
    get_field,
    object_path,
    set_field,
    spec_field,
    sync_plan,
)
from chabagan.domain.telemetry.models import ControllerInfo

MAIN = "main"
BOT = "cha-bagan-ops-bot"


class LiveWorld(Protocol):
    def read(self, run_id: str, target: str, field: str) -> str | None: ...
    def write(self, run_id: str, target: str, field: str, value: str) -> None: ...


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


# desired state of a run: (repo, path, target, field, value), e.g. from the change events
DesiredState = Callable[[str], Sequence[tuple[str | None, str | None, str, str, str]]]


class LocalRepo:
    """A tiny Git-like store: snapshots of the whole tree per commit, named branches, unified diffs."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "objects").mkdir(parents=True, exist_ok=True)

    @property
    def exists(self) -> bool:
        return (self.root / "refs.json").exists()

    def _refs(self) -> dict[str, str]:
        p = self.root / "refs.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _save_refs(self, refs: dict[str, str]) -> None:
        (self.root / "refs.json").write_text(json.dumps(refs, indent=2, sort_keys=True), encoding="utf-8")

    def head(self, branch: str = MAIN) -> str | None:
        return self._refs().get(branch)

    def tree(self, sha: str | None) -> dict[str, str]:
        if sha is None:
            return {}
        return dict(json.loads((self.root / "objects" / f"{sha}.json").read_text(encoding="utf-8"))["tree"])

    def log(self, branch: str = MAIN) -> list[dict[str, Any]]:
        out, sha = [], self.head(branch)
        while sha:
            c = json.loads((self.root / "objects" / f"{sha}.json").read_text(encoding="utf-8"))
            out.append({"sha": sha, "message": c["message"], "author": c["author"], "at": c["at"]})
            sha = c["parent"]
        return out

    def commit(self, branch: str, tree: Mapping[str, str], message: str, author: str, at: datetime) -> str:
        parent = self.head(branch)
        body = {"parent": parent, "tree": dict(sorted(tree.items())), "message": message, "author": author}
        sha = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
        (self.root / "objects" / f"{sha}.json").write_text(
            json.dumps({**body, "at": at.isoformat()}, indent=2), encoding="utf-8"
        )
        refs = self._refs()
        refs[branch] = sha
        self._save_refs(refs)
        if branch == MAIN:
            self._checkout(tree)
        return sha

    def _checkout(self, tree: Mapping[str, str]) -> None:
        """A readable copy of main next to the store, for people to open."""
        for path, text in tree.items():
            f = self.root / "checkout" / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")

    def branch(self, name: str, from_sha: str | None) -> None:
        refs = self._refs()
        if from_sha is not None:
            refs[name] = from_sha
        self._save_refs(refs)
        if name == MAIN and from_sha is not None:  # a merge fast-forwards main
            self._checkout(self.tree(from_sha))

    def delete_branch(self, name: str) -> None:
        refs = self._refs()
        refs.pop(name, None)
        self._save_refs(refs)

    def diff(self, a: str | None, b: str | None) -> list[str]:
        ta, tb = self.tree(a), self.tree(b)
        out: list[str] = []
        for path in sorted(set(ta) | set(tb)):
            if ta.get(path) == tb.get(path):
                continue
            out += list(
                difflib.unified_diff(
                    (ta.get(path) or "").splitlines(),
                    (tb.get(path) or "").splitlines(),
                    f"a/{path}",
                    f"b/{path}",
                    lineterm="",
                    n=1,
                )
            )
        return out


def _dump(doc: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(doc), sort_keys=False, default_flow_style=False)


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.rsplit(".", 1)[-1]).strip("-").lower()


class GitPullRequest:
    name = "git_pr"
    out_of_band = False

    def __init__(
        self,
        root: Path,
        world: LiveWorld,
        desired_state: DesiredState,
        controllers: Callable[[str], Sequence[ControllerInfo]],
        clock: Clock,
        value_rules: Mapping[str, Mapping[str, float]] | None = None,
        sync_delay_seconds: int = 30,
    ) -> None:
        self.root = Path(root)
        self._world = world
        self._desired = desired_state
        self._controllers = controllers
        self._clock = clock
        self._rules = dict(value_rules or {})
        self._delay = int(sync_delay_seconds)

    # ---- repository and PR records --------------------------------------------------------------------

    def _run_dir(self, run_id: str) -> Path:
        return self.root / re.sub(r"[^A-Za-z0-9_.-]", "_", run_id)

    def repo(self, run_id: str, repo: str) -> LocalRepo:
        r = LocalRepo(self._run_dir(run_id) / re.sub(r"[^A-Za-z0-9_.-]", "-", repo))
        if not r.exists:
            self._seed(run_id, repo, r)
        return r

    def _seed(self, run_id: str, repo: str, r: LocalRepo) -> None:
        """Import the desired state: one document per object, every field at its current Git value."""
        docs: dict[str, dict[str, Any]] = {}
        for rep, path, target, field, value in self._desired(run_id):
            if (rep or repo) != repo:
                continue
            p = path or object_path(target)
            docs.setdefault(p, base_document(target))
            docs[p] = set_field(docs[p], spec_field(field), value)
        tree = {p: _dump(d) for p, d in docs.items()}
        r.commit(MAIN, tree, "import desired state", BOT, self._clock.now(run_id))

    def _pr_dir(self, run_id: str) -> Path:
        d = self._run_dir(run_id) / "pull-requests"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(self, pr: PullRequest) -> PullRequest:
        body = asdict(pr)
        for k, v in body.items():
            if isinstance(v, datetime):
                body[k] = v.isoformat()
        (self._pr_dir(pr.run_id) / f"{pr.id}.json").write_text(json.dumps(body, indent=2), encoding="utf-8")
        return pr

    @staticmethod
    def _load(path: Path) -> PullRequest:
        raw = json.loads(path.read_text(encoding="utf-8"))
        for k in ("created_at", "merged_at", "sync_due_at", "synced_at"):
            if raw.get(k):
                raw[k] = datetime.fromisoformat(raw[k])
        return PullRequest(**raw)

    def pull_requests(self, run_id: str) -> list[PullRequest]:
        d = self._run_dir(run_id) / "pull-requests"
        return [self._load(p) for p in sorted(d.glob("PR-*.json"))] if d.exists() else []

    def by_key(self, run_id: str, key: str) -> PullRequest | None:
        return next((p for p in self.pull_requests(run_id) if p.idempotency_key == key), None)

    def _locate(self, run_id: str, target: str) -> tuple[str, str]:
        """(repo, path) of a target in the desired state; the mesh repo layout when it was never changed."""
        rows = list(self._desired(run_id))
        for rep, path, t, _, _ in rows:
            if t == target and rep and path:
                return rep, path
        repos = [rep for rep, *_ in rows if rep]
        return (repos[0] if repos else "infra/mesh"), object_path(target)

    # ---- Remediation port -----------------------------------------------------------------------------

    def read_live(self, run_id: str, target: str, field: str) -> str | None:
        return self._world.read(run_id, target, field)

    def dry_run(self, cmd: RemediationCommand) -> RemediationResult:
        repo_name, path = self._locate(cmd.run_id, cmd.target)
        r = self.repo(cmd.run_id, repo_name)
        doc = yaml.safe_load(r.tree(r.head()).get(path, "")) or base_document(cmd.target)
        return RemediationResult(ok=True, before=get_field(doc, spec_field(cmd.field)), after=cmd.to_value)

    def apply(self, cmd: RemediationCommand) -> RemediationResult:
        done = self.by_key(cmd.run_id, cmd.idempotency_key)
        if done is not None:  # the same step again (crash, retry): no second PR
            return self._result(done, replayed=True)
        now = self._clock.now(cmd.run_id)
        repo_name, path = self._locate(cmd.run_id, cmd.target)
        r = self.repo(cmd.run_id, repo_name)
        base = r.head()
        tree = r.tree(base)
        doc = yaml.safe_load(tree.get(path, "")) or base_document(cmd.target)
        previous = get_field(doc, spec_field(cmd.field))
        new_doc = set_field(doc, spec_field(cmd.field), cmd.to_value)
        branch = f"revert/{cmd.action_id}-{_slug(cmd.field)}"
        r.branch(branch, base)
        message = f"revert {cmd.target} {cmd.field} {previous} -> {cmd.to_value} (action {cmd.action_id})"
        head = r.commit(branch, {**tree, path: _dump(new_doc)}, message, BOT, now)
        number = len(self.pull_requests(cmd.run_id)) + 1
        pr = PullRequest(
            id=f"PR-{number:04d}",
            run_id=cmd.run_id,
            action_id=cmd.action_id,
            idempotency_key=cmd.idempotency_key,
            repo=repo_name,
            path=path,
            target=cmd.target,
            field=cmd.field,
            previous=previous,
            value=cmd.to_value,
            branch=branch,
            base_sha=base or "",
            head_sha=head,
            title=f"Revert {cmd.field.rsplit('.', 1)[-1]} on {cmd.target} to {cmd.to_value}",
            body=(
                f"Field-level revert proposed by the incident plan (action {cmd.action_id}).\n"
                f"{cmd.target} {cmd.field}: {previous} -> {cmd.to_value}. Only this field changes; "
                "later commits on the same object (an EMERGENCY change included) are kept."
            ),
            status="open",
            created_at=now,
            diff=r.diff(base, head),
            steps=["open_pr"],
        )
        self._save(pr)

        errors = ci_errors(new_doc, self._rules)  # ci: YAML + schema + value rules
        if errors:
            pr = self._save(replace(pr, status="ci_failed", ci_report=errors, steps=[*pr.steps, "ci"]))
            closed = self._undo(pr, "CI failed")
            return RemediationResult(
                ok=False,
                before=previous,
                after=previous,
                handle=closed.id,
                error=f"CI rejected {closed.id}: {'; '.join(errors)}; PR closed (compensated)",
            )
        pr = replace(pr, status="ci_passed", ci_report=["yaml: parses", "schema: ok", "value rules: ok"])
        pr = replace(pr, status="approved", steps=[*pr.steps, "ci", "approve"])
        pr = replace(pr, notes=[*pr.notes, "approved through the plan's human approval (L1)"])
        r.branch(MAIN, head)  # merge: fast-forward main to the PR head
        plan = sync_plan(self._controllers(cmd.run_id), repo_name, path, now, self._delay)
        pr = self._save(
            replace(
                pr,
                status="merged",
                merged_at=now,
                steps=[*pr.steps, "merge"],
                sync_due_at=plan.due_at,
                sync_reason=plan.reason,
                sync_controller=plan.controller,
                notes=[*pr.notes, "auto-sync left on: nothing to re-enable on compensation"],
            )
        )
        return self._result(pr)

    def sync(self, run_id: str, key: str, now: datetime) -> RemediationResult | None:
        """Apply a merged PR to the live world once its controller would have synced it; None = not yet."""
        pr = self.by_key(run_id, key)
        if pr is None or pr.status != "merged":
            return self._result(pr) if pr is not None and pr.status == "synced" else None
        if pr.sync_due_at is not None and now < pr.sync_due_at:
            return None
        self._world.write(run_id, pr.target, pr.field, pr.value)
        pr = self._save(replace(pr, status="synced", synced_at=now, steps=[*pr.steps, "sync"]))
        return self._result(pr)

    def compensate(self, cmd: RemediationCommand) -> RemediationResult:
        pr = self.by_key(cmd.run_id, cmd.idempotency_key)
        if pr is None or pr.status in ("closed", "reverted"):
            return RemediationResult(ok=True, before=None, after=None, handle=pr.id if pr else None)
        undone = self._undo(pr, "compensation")
        return RemediationResult(ok=True, before=pr.value, after=pr.previous, handle=undone.id)

    # ---- helpers --------------------------------------------------------------------------------------

    def _undo(self, pr: PullRequest, why: str) -> PullRequest:
        """Run the saga's completed steps backwards: undo sync, re-apply previous revision, close the PR."""
        now = self._clock.now(pr.run_id)
        notes = list(pr.notes)
        r = self.repo(pr.run_id, pr.repo)
        for step in reversed(pr.steps):
            if step == "sync" and pr.previous is not None:
                self._world.write(pr.run_id, pr.target, pr.field, pr.previous)
                notes.append(f"undo sync: live {pr.field} back to {pr.previous}")
            elif step == "merge":
                tree = r.tree(r.head())
                doc = yaml.safe_load(tree.get(pr.path, "")) or base_document(pr.target)
                if pr.previous is not None:
                    doc = set_field(doc, spec_field(pr.field), pr.previous)
                r.commit(
                    MAIN,
                    {**tree, pr.path: _dump(doc)},
                    f"re-apply previous revision of {pr.field} ({pr.id} {why})",
                    BOT,
                    now,
                )
                notes.append(f"undo merge: previous revision of {pr.field} re-applied on main")
            elif step == "open_pr":
                r.delete_branch(pr.branch)
                notes.append(f"undo open: {pr.id} closed, branch {pr.branch} deleted")
        status = "reverted" if "merge" in pr.steps else "closed"
        return self._save(replace(pr, status=status, notes=notes))

    def _result(self, pr: PullRequest, replayed: bool = False) -> RemediationResult:
        if pr.status in ("closed", "ci_failed"):
            return RemediationResult(
                ok=False,
                before=pr.previous,
                after=pr.previous,
                handle=pr.id,
                error=f"{pr.id} {pr.status}",
                replayed=replayed,
            )
        pending = None
        if pr.status == "merged":
            due = pr.sync_due_at.isoformat() if pr.sync_due_at else "now"
            pending = f"{pr.id} merged; sync due {due}: {pr.sync_reason}"
        return RemediationResult(
            ok=True, before=pr.previous, after=pr.value, handle=pr.id, replayed=replayed, pending=pending
        )


class RoutedRemediation:
    """One port, two paths: Git PRs for `open_revert_pr`, the simulated cluster for everything else."""

    def __init__(
        self, default: Any, git: GitPullRequest, git_types: frozenset[str] = frozenset({"open_revert_pr"})
    ):
        self.default = default
        self.git = git
        self.git_types = git_types
        self.name = getattr(default, "name", "simulated_cluster")
        self.out_of_band = getattr(default, "out_of_band", True)

    def _pick(self, cmd: RemediationCommand) -> Any:
        return self.git if cmd.type in self.git_types else self.default

    def read_live(self, run_id: str, target: str, field: str) -> str | None:
        return self.default.read_live(run_id, target, field)

    def dry_run(self, cmd: RemediationCommand) -> RemediationResult:
        return self._pick(cmd).dry_run(cmd)

    def apply(self, cmd: RemediationCommand) -> RemediationResult:
        return self._pick(cmd).apply(cmd)

    def compensate(self, cmd: RemediationCommand) -> RemediationResult:
        return self._pick(cmd).compensate(cmd)

    def sync(self, run_id: str, key: str, now: datetime) -> RemediationResult | None:
        return self.git.sync(run_id, key, now)

    def pull_requests(self, run_id: str) -> list[PullRequest]:
        return self.git.pull_requests(run_id)

    def by_key(self, run_id: str, key: str) -> PullRequest | None:
        return self.git.by_key(run_id, key)
