"""One journaled publication boundary for the independently refreshed dashboard views."""
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re

from .publication_primitives import atomic, writer, safe_public


class PublicationHold(ValueError):
    """The canonical state or reviewed input differs from the request."""


def require(condition, message):
    if not condition:
        raise PublicationHold(message)


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def digest(raw):
    return sha256(raw).hexdigest() if raw is not None else None


def file_hash(path):
    safe_public(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def optional(path):
    safe_public(path)
    return path.read_bytes() if path.exists() else None


def check_sha(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None, "Invalid SHA-256")
    return value


def immutable(path, data):
    existing = optional(path)
    if existing is None:
        atomic(path, data)
    else:
        require(existing == data, f"Immutable dashboard artifact differs: {path}")


class DashboardPublication:
    """Keep a single commit pointer, canonical HTML, and immutable per-view snapshots."""

    def __init__(self, owner, html):
        self.owner, self.html = map(safe_public, (owner, html))
        self.pointer = self.owner / "current.json"
        self.pending = self.owner / "pending.json"

    def snapshot(self, view, digest_value):
        require(view in ("rankings", "injuries"), "Unknown dashboard view")
        path = self.owner / "snapshots" / view / check_sha(digest_value) / f"{view}.json"
        return safe_public(path)

    def bundle(self, pointer):
        require(set(pointer) == {"generation", "receipt_sha256"}, "Invalid dashboard pointer fields")
        return safe_public(self.owner / "generations" / check_sha(pointer["generation"]))

    def generation(self, raw):
        if raw is None:
            return None
        pointer = json.loads(raw)
        root = self.bundle(pointer)
        receipt_raw = optional(root / "receipt.json")
        require(digest(receipt_raw) == check_sha(pointer["receipt_sha256"]), "Dashboard receipt hash differs")
        receipt = json.loads(receipt_raw)
        require(receipt["schema_version"] == 1 and receipt["generation"] == pointer["generation"],
                "Dashboard generation differs from its receipt")
        outputs = receipt["views"]
        require(set(outputs) == {"rankings", "injuries"} and outputs["rankings"], "Invalid dashboard receipt views")
        require(digest(encoded(outputs)) == receipt["pair_sha256"]
                and digest(encoded([receipt["pair_sha256"], receipt["request_sha256"]])) == receipt["generation"],
                "Dashboard snapshot pair differs from receipt generation")
        require(file_hash(root / "den_fantasy.html") == receipt["html_sha256"], "Immutable dashboard HTML differs")
        for view, summary in outputs.items():
            if summary:
                require(file_hash(self.snapshot(view, summary["file_sha256"])) == summary["file_sha256"],
                        f"Immutable {view} snapshot differs")
        return receipt

    def projection(self, expected):
        safe_public(self.html)
        actual = file_hash(self.html) if self.html.exists() else None
        require(actual == (expected["html_sha256"] if expected else None), "Canonical dashboard HTML differs")

    def read_current(self):
        require(optional(self.pending) is None, "Unfinished dashboard promotion requires recovery")
        raw = optional(self.pointer)
        receipt = self.generation(raw)
        self.projection(receipt)
        require(optional(self.pending) is None and optional(self.pointer) == raw, "Dashboard advanced during readback")
        return {"pointer_sha256": digest(raw), "receipt": receipt}

    def has_prior_generation(self, receipt, identifier):
        seen = set()
        while receipt:
            previous = receipt["previous_pointer"]
            if receipt["pair_sha256"] == identifier:
                return True
            require(receipt["generation"] not in seen, "Dashboard receipt chain has a cycle")
            seen.add(receipt["generation"])
            receipt = self.generation(encoded(previous)) if previous else None
        return False

    def render_inputs(self, operation, previous, inputs, validate, compose):
        """Authenticate new inputs. Carry the other committed snapshot by immutable reference."""
        refs = {}
        for view in ("rankings", "injuries"):
            prior = previous["views"][view] if previous else None
            submitted = inputs.get(view)
            if (operation, view) in (("3004", "rankings"), ("3001", "injuries")) and previous:
                require(view not in inputs, f"{operation} must carry the committed {view} snapshot")
            if submitted:
                refs[view] = validate(view, submitted)
            elif prior:
                refs[view] = (self.snapshot(view, prior["file_sha256"]), prior["file_sha256"])
            else:
                refs[view] = (None, None)
        rankings, rank_hash = refs["rankings"]
        injuries, injury_hash = refs["injuries"]
        require(rankings is not None, "An authenticated Rankings snapshot is required")
        html, pair = compose(rankings, injuries, rank_hash, injury_hash, published=True)
        if previous:
            for view, old in previous["views"].items():
                if old:
                    before, after = old["period"], pair[view]["period"]
                    require((after["season"], after["reporting_week"]) >= (before["season"], before["reporting_week"]),
                            f"{view} reporting period would move backward")
        return refs, pair, html

    def promote(self, request, request_sha256, authorize, validate, compose):
        """Commit a reviewed request. Replays never create another generation."""
        require(request["schema_version"] == 1 and request["operation"] in ("3001", "3004"),
                "Unknown dashboard publication request")
        operation, inputs = request["operation"], request["inputs"]
        required = "rankings" if operation == "3001" else "injuries"
        require(required in inputs and bool(inputs[required]) and set(inputs) <= {"rankings", "injuries"},
                "Dashboard request does not supply the operation's snapshot")
        require(operation != "3004" or set(inputs) == {"injuries"}, "3004 may supply only an Injuries snapshot")
        check_sha(request_sha256)
        authorize()
        safe_public(self.owner)
        safe_public(self.owner / "writer.lease")
        with writer(self.owner):
            state = self.read_current()
            previous = state["receipt"]
            if previous and previous["request_sha256"] == request_sha256:
                return {**state, "status": "already_published"}
            require(request["expected_pointer_sha256"] == state["pointer_sha256"], "Expected dashboard pointer differs")
            require(operation != "3004" or previous is not None, "3004 requires a committed Rankings snapshot")
            refs, pair, html = self.render_inputs(operation, previous, inputs, validate, compose)
            pair_sha = digest(encoded(pair))
            if previous and pair_sha == previous["pair_sha256"]:
                return {**state, "status": "already_published"}
            require(not self.has_prior_generation(previous, pair_sha), "Snapshot pair is already in dashboard publication history")
            identity = digest(encoded([pair_sha, request_sha256]))
            before_raw = optional(self.pointer)
            require(digest(before_raw) == state["pointer_sha256"], "Dashboard pointer changed while rendering")
            receipt = {"schema_version": 1, "generation": identity, "pair_sha256": pair_sha, "operation": operation,
                       "request_sha256": request_sha256, "approval_reference": request["approval"]["reference"],
                       "views": pair, "approved_inputs": inputs, "html_sha256": digest(html),
                       "previous_pointer": json.loads(before_raw) if before_raw else None}
            for view, (path, expected) in refs.items():
                if path is not None:
                    raw = safe_public(path).read_bytes()
                    require(digest(raw) == expected, f"{view} snapshot changed while rendering")
                    target = self.snapshot(view, expected)
                    if path != target:
                        immutable(target, raw)
            root = safe_public(self.owner / "generations" / identity)
            for name, value in (("den_fantasy.html", html), ("receipt.json", encoded(receipt))):
                path = safe_public(root / name)
                immutable(path, value)
            following = {"generation": identity, "receipt_sha256": digest(encoded(receipt))}
            after_raw = encoded(following)
            authorize()
            for view, submitted in inputs.items():
                if submitted:
                    require(validate(view, submitted) == refs[view], f"Admitted {view} changed at commit")
            authorize()
            self.projection(previous)
            require(optional(self.pointer) == before_raw, "Dashboard pointer changed at commit")
            journal = encoded({"schema_version": 1, "request_sha256": request_sha256,
                               "before": receipt["previous_pointer"], "after": following})
            atomic(self.pending, journal)
            atomic(self.html, html)
            self.projection(receipt)
            atomic(self.pointer, after_raw)
            require(self.generation(optional(self.pointer)) == receipt, "Canonical receipt readback differs")
            self.pending.unlink()
            return {**self.read_current(), "status": "published"}

    def recover(self, expected_journal_sha256):
        """Finish a committed readback or restore the old HTML from its immutable copy."""
        check_sha(expected_journal_sha256)
        safe_public(self.owner / "writer.lease")
        with writer(self.owner):
            raw = optional(self.pending)
            require(digest(raw) == expected_journal_sha256, "Pending dashboard journal changed")
            journal = json.loads(raw)
            require(journal["schema_version"] == 1, "Unsupported dashboard journal")
            before, after = journal["before"], journal["after"]
            old_raw = encoded(before) if before else None
            new_raw = encoded(after)
            old, new = self.generation(old_raw), self.generation(new_raw)
            require(new["previous_pointer"] == before and new["request_sha256"] == journal["request_sha256"],
                    "Pending dashboard journal is inconsistent with the staged receipt")
            current = optional(self.pointer)
            require(current in (old_raw, new_raw), "Dashboard pointer is outside the pending transaction")
            if current == new_raw:
                self.projection(new)
                status = "committed"
            else:
                actual = file_hash(self.html) if self.html.exists() else None
                prior_hash = old["html_sha256"] if old else None
                require(actual in (prior_hash, new["html_sha256"]), "Unexpected dashboard HTML during recovery")
                if actual != prior_hash:
                    if old:
                        atomic(self.html, (self.bundle(before) / "den_fantasy.html").read_bytes())
                    else:
                        self.html.unlink()
                self.projection(old)
                status = "rolled_back"
            self.pending.unlink()
            return {**self.read_current(), "status": status}
