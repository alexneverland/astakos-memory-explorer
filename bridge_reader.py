"""Astakos Follow-up Bridge — strictly read-only snapshot reader (schema v6)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import sys
from threading import Lock
from types import ModuleType
import time
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BRIDGE_PLUGIN_ID = "astakos-followup-bridge"
SUPPORTED_BRIDGE_SCHEMA = 6
LIFETIME_MAX_SENDS = 10
LIFETIME_MAX_LINEAGE_NODES = 64
LIFETIME_MAX_LINEAGE_STEPS = 256
FOLLOWUP_LIMIT = 1000
EVENT_LIMIT = 500
ATTEMPT_LIMIT = 1000
DEFAULT_EVENT_RECHECK_CUTOFF = "20:00"
OPEN_STATUSES = frozenset(
    {"proposed", "active", "blocked", "needs_recheck", "needs_rebind_review", "uncertain_sent"}
)
TERMINAL_STATUSES = frozenset({"completed", "cancelled", "expired"})
ALLOWED_VISIBILITIES = frozenset({"global", "user_private"})
ALLOWED_CHANNELS = frozenset({"telegram", "whatsapp"})
KNOWN_APPLICABLE_CHANNELS = frozenset({"telegram", "whatsapp", "desktop", "discord", "slack", "signal"})
RECONCILIATION_EVENTS = frozenset({
    "REBOUND_UPDATE",
    "REBOUND_MERGE",
    "REBOUND_RESCHEDULED",
    "SPLIT_REBIND_REVIEW",
    "REBIND_RESOLVED",
    "REBIND_RESOLVED_FUTURE_VALID",
    "REBIND_RESOLVED_NEEDS_RECHECK",
    "REBIND_RESOLVED_RESCHEDULED",
    "CANDIDATE_RECONCILED",
    "CANDIDATE_CONFIRMED_END",
    "CANDIDATE_HELD_RECHECK",
    "CANDIDATE_STALE_EXPIRED",
    "CANDIDATE_ORPHAN_QUARANTINE",
    "FACT_VALIDITY_EXPIRED",
    "FACT_ARCHIVED",
    "FACT_FORGOTTEN",
    "FACT_REVOKED",
    "FACT_CONTENT_DRIFT",
    "FACT_FUTURE_VALID",
    "FACT_BECAME_VALID",
    "FACT_MISSING_OR_REVOKED",
    "STRUCTURED_STATUS_COMPLETED",
    "STRUCTURED_STATUS_CANCELLED",
    "BINDING_FIELD_INVALID",
    "DEPENDENCY_FACT_CHANGED",
    "DEPENDENCY_FACT_INVALIDATED",
    "DEPENDENCY_TERMINATED",
    "DEPENDENCY_CYCLE_DETECTED",
    "ASTAKOS_RESTORE_DETECTED",
    "RESTORE_DIVERGENCE_RESOLVED",
    "RESTORE_DIVERGENCE_RESOLVED_FUTURE_VALID",
    "RESTORE_DIVERGENCE_RESOLVED_NEEDS_RECHECK",
    "RESTORE_DIVERGENCE_CANCELLED",
    "DEADLINE_EXPIRED",
    "EVENT_POLICY_EXPIRED",
    "STALE_INACTIVITY_EXPIRED",
})
HOLD_EVENT_TYPES = frozenset({
    "BINDING_FIELD_INVALID",
    "CANDIDATE_HELD_RECHECK",
    "CANDIDATE_ORPHAN_QUARANTINE",
    "DEPENDENCY_CYCLE_DETECTED",
    "DEPENDENCY_FACT_INVALIDATED",
    "ASTAKOS_RESTORE_DETECTED",
    "SPLIT_REBIND_REVIEW",
    "SEND_UNCERTAIN",
})
RESTORE_RESOLVE_EVENTS = frozenset({
    "RESTORE_DIVERGENCE_RESOLVED",
    "RESTORE_DIVERGENCE_RESOLVED_FUTURE_VALID",
    "RESTORE_DIVERGENCE_RESOLVED_NEEDS_RECHECK",
    "RESTORE_DIVERGENCE_CANCELLED",
})
SAFE_EVENT_DETAIL_SCALARS = frozenset({
    "reason",
    "error_code",
    "trigger_kind",
    "next_eval_at_utc",
    "deadline_utc",
    "old_revision",
    "new_revision",
    "bound_revision",
    "revision",
    "valid_until",
    "batch_index",
    "batch_size",
    "explicit_check_rearmed",
    "merged_from_count",
    "field_path",
    "value_type",
    "rule",
    "category",
    "schedule_policy",
    "outcome_checkin",
    "attempt_id",
    "message_id",
    "lease_generation",
    "lease_until_utc",
    "event_policy_expiry",
    "inactivity_days",
    "cleanup_tier",
    "predecessor_followup_id",
    "prior_lifetime_sends",
})
SAFE_EVENT_FACT_ID_KEYS = frozenset({
    "bound_fact_id",
    "new_fact_id",
    "old_fact_id",
    "root_fact_id",
})
SAFE_EVENT_SLOT_KEYS = frozenset({"old_slot_key", "new_slot_key"})

_TRANSPORT_MSG_ID_RE = re.compile(r"^[A-Za-z0-9._:@/+=$#-]{1,128}$")
_MSG_ID_SENTINELS = frozenset({"none", "null", "true", "false", "undefined", "nan"})
_FALLBACK_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{18,}\b"),
    re.compile(r"\b(?:bot)?\d{6,12}:AA[A-Za-z0-9_-]{25,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{14,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:Authorization\s*:\s*)?Bearer\s+[A-Za-z0-9._~+/=-]{16,}\b", re.I),
    re.compile(r"\bAuthorization\s*:\s*Basic\s+[A-Za-z0-9+/=]{12,}\b", re.I),
    re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)"),
    re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|https?)://"
        r"[^/\s:@]{1,64}:[^/\s@]{2,128}@[^\s]+",
        re.I,
    ),
    re.compile(
        r"\b(?:[A-Z][A-Z0-9_]*_)?(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|REFRESH_TOKEN|"
        r"CLIENT_SECRET|PRIVATE_KEY|PASSWORD|AUTH_TOKEN)\s*[:=]\s*[^\s,;'\"]{6,}"
    ),
    re.compile(
        r"(?:\b(?:password|passwd|pwd|passphrase|pin|κωδικ[οό][ςσ]?)"
        r"(?:\s+(?:προσβασης|πρόσβασης|μου|του|της|τησ|μας))?"
        r"\s*(?:(?:ειναι|είναι|is)\s*[:=]?|[:=])\s*['\"]?[^\s,;'\"]{4,}['\"]?)",
        re.I,
    ),
)
_SAFE_CODE_RE = re.compile(r"^[A-Za-z0-9._:/ -]{1,120}$")


def _last_sunday(year: int, month: int) -> datetime:
    if month == 12:
        nxt = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        nxt = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    last_day = nxt - timedelta(days=1)
    offset = (last_day.weekday() - 6) % 7
    return last_day - timedelta(days=offset)


class _EuropeAthensFallback(tzinfo):
    """Exact EU DST rules for Europe/Athens when Windows Python lacks tzdata."""

    @staticmethod
    def _dst_bounds_utc(year: int) -> tuple[datetime, datetime]:
        start = _last_sunday(year, 3).replace(hour=1, minute=0, second=0, microsecond=0, tzinfo=None)
        end = _last_sunday(year, 10).replace(hour=1, minute=0, second=0, microsecond=0, tzinfo=None)
        return start, end

    def _is_dst_utc_naive(self, utc_naive: datetime) -> bool:
        start, end = self._dst_bounds_utc(utc_naive.year)
        return start <= utc_naive < end

    def _is_dst_local(self, dt: datetime | None) -> bool:
        if dt is None:
            return False
        naive = dt.replace(tzinfo=None)
        start_utc, end_utc = self._dst_bounds_utc(naive.year)
        # Spring forward: 01:00 UTC (03:00 EET -> 04:00 EEST)
        local_start = start_utc + timedelta(hours=2)
        # Fall back: 01:00 UTC (04:00 EEST -> 03:00 EET); fold=0 is EEST, fold=1 is EET
        local_end_first = end_utc + timedelta(hours=2)
        local_end_second = end_utc + timedelta(hours=3)
        if local_start <= naive < local_end_first:
            return True
        if local_end_first <= naive < local_end_second:
            return getattr(dt, "fold", 0) == 0
        return False

    def fromutc(self, dt: datetime) -> datetime:
        if dt.tzinfo is not self:
            raise ValueError("fromutc: dt.tzinfo is not self")
        utc_naive = dt.replace(tzinfo=None)
        is_dst = self._is_dst_utc_naive(utc_naive)
        local = utc_naive + timedelta(hours=3 if is_dst else 2)
        # Mark repeated October wall-clock hour (03:00..04:00) with fold=1 when in standard time.
        if not is_dst:
            _, end_utc = self._dst_bounds_utc(utc_naive.year)
            if end_utc <= utc_naive < end_utc + timedelta(hours=1):
                return local.replace(tzinfo=self, fold=1)
        return local.replace(tzinfo=self, fold=0)

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=3 if self._is_dst_local(dt) else 2)

    def dst(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=1 if self._is_dst_local(dt) else 0)

    def tzname(self, dt: datetime | None) -> str:
        return "EEST" if self._is_dst_local(dt) else "EET"

    def __repr__(self) -> str:
        return "ZoneInfo(key='Europe/Athens')"


_ATHENS_FALLBACK = _EuropeAthensFallback()


def athens_tz() -> tzinfo:
    try:
        return ZoneInfo("Europe/Athens")
    except ZoneInfoNotFoundError:
        return _ATHENS_FALLBACK


def _parse_aware_utc_dt(value: Any) -> datetime | None:
    """Strict aware-timestamp parser matching Bridge SendGate._parse_aware_utc_dt verbatim."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def parse_instant(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def to_athens_iso(value: Any) -> str | None:
    dt = parse_instant(value)
    if dt is None:
        return None
    return dt.astimezone(athens_tz()).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("ascii")).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _effective_memory_status(row: dict[str, Any], now_dt: datetime) -> str:
    status = str(row.get("status") or "")
    if status != "active":
        return status
    vf = parse_instant(row.get("valid_from"))
    vu = parse_instant(row.get("valid_until"))
    if vf is None:
        return "expired"
    if vf > now_dt:
        return "future"
    if vu is not None and now_dt >= vu:
        return "expired"
    return "active"


def _load_secret_helpers(home: Path):
    secrets_py = home / "plugins" / BRIDGE_PLUGIN_ID / "astakos_followup_bridge" / "secrets.py"
    if secrets_py.is_file():
        try:
            mod = runpy.run_path(str(secrets_py))
            c_fn = mod.get("contains_secret")
            r_fn = mod.get("redact_secrets")
            if callable(c_fn) and callable(r_fn):
                return c_fn, r_fn
        except Exception:
            pass

    def fallback_contains(text: str) -> bool:
        raw = str(text or "")
        return any(p.search(raw) for p in _FALLBACK_SECRET_PATTERNS)

    def fallback_redact(text: str) -> str:
        out = str(text or "")
        for p in _FALLBACK_SECRET_PATTERNS:
            out = p.sub("[REDACTED_SECRET]", out)
        return out

    return fallback_contains, fallback_redact


def _is_valid_message_id(raw: Any, contains_secret_fn) -> bool:
    if raw is None or isinstance(raw, bool):
        return False
    candidate = str(raw).strip() if not isinstance(raw, int) else (str(raw) if raw > 0 else "")
    if not candidate or len(candidate) > 128 or candidate.lower() in _MSG_ID_SENTINELS:
        return False
    if not _TRANSPORT_MSG_ID_RE.fullmatch(candidate):
        return False
    return not contains_secret_fn(candidate)


def _clean_text(value: Any, redact_fn, *, max_len: int = 240) -> str:
    if value is None:
        return ""
    text = redact_fn(str(value)).strip()
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def _safe_json_obj(raw: Any) -> dict[str, Any]:
    if not raw or not isinstance(raw, str):
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError):
        return {}


def _safe_json_list(raw: Any) -> list[Any]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, list) else []
    except (ValueError, TypeError):
        return []


def _parse_yaml_readonly(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    raw = path.read_text(encoding="utf-8-sig")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(raw)
        return loaded if isinstance(loaded, dict) else None
    except Exception:
        return None


_LEGACY_SUPPORTED_BRIDGE_POLICY = frozenset({"0.1.0-rc.8", "0.1.0-rc.9", "0.1.0-rc.10", "0.1.0-rc.11", "0.1.0-rc.12"})
_CAPABILITIES_FILENAME = "astakos_capabilities.json"
_CAPABILITY_CONTRACT_VERSION = 1
_AUTHORITATIVE_POLICY_VERSION = 1
_EXPECTED_MEMORY_SCHEMA = 3
_EXPECTED_COMPANION_ENTRY = "astakos_followup_bridge.companion:Companion"
_EXPECTED_LIVE_STATUS_METHOD = "live_status"
_EXPECTED_AUTO_SIGNATURE_ENTRY = "astakos_followup_bridge.candidates:_signature"
_MAX_CAPABILITIES_BYTES = 65536
_BRIDGE_IMPORT_LOCK = Lock()


def _parse_json_no_duplicates(raw: str) -> Any:
    def _no_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate_json_key")
            obj[key] = value
        return obj

    def _bad_const(_token: str) -> Any:
        raise ValueError("non_finite_json_constant")

    return json.loads(raw, object_pairs_hook=_no_dups, parse_constant=_bad_const)


def _evaluate_bridge_policy_compatibility(
    root: Path,
    metadata: Mapping[str, Any],
) -> tuple[bool, str, str, str]:
    """Validate Bridge capability contract with bounded legacy release-version fallback.

    Returns ``(compatible, reason, source, cache_salt)``.
    If ``astakos_capabilities.json`` exists or its path is unsafe/symlinked, NEVER fall back
    to the legacy version allowlist — fail closed instead.
    """
    if metadata.get("name") != BRIDGE_PLUGIN_ID:
        return False, "bridge_policy_unsupported", "none", ""
    version = str(metadata.get("version") or "")
    caps_path = root / _CAPABILITIES_FILENAME
    if os.path.lexists(caps_path):
        if caps_path.is_symlink() or not caps_path.is_file():
            return False, "bridge_policy_unavailable", "capability_manifest", ""
        try:
            if caps_path.resolve() != caps_path:
                return False, "bridge_policy_unavailable", "capability_manifest", ""
            with caps_path.open("rb") as fh:
                raw_bytes = fh.read(_MAX_CAPABILITIES_BYTES + 1)
        except OSError:
            return False, "bridge_policy_unavailable", "capability_manifest", ""
        if len(raw_bytes) > _MAX_CAPABILITIES_BYTES:
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        try:
            payload = _parse_json_no_duplicates(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        if not isinstance(payload, Mapping):
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        cv = payload.get("contract_version")
        if type(cv) is not int or cv != _CAPABILITY_CONTRACT_VERSION:
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        if payload.get("plugin") != BRIDGE_PLUGIN_ID:
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        schema = payload.get("schema")
        if (
            not isinstance(schema, Mapping)
            or type(schema.get("bridge_db")) is not int
            or schema.get("bridge_db") != SUPPORTED_BRIDGE_SCHEMA
            or type(schema.get("memory_db")) is not int
            or schema.get("memory_db") != _EXPECTED_MEMORY_SCHEMA
        ):
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        caps = payload.get("capabilities")
        ap = caps.get("authoritative_policy_status") if isinstance(caps, Mapping) else None
        if (
            not isinstance(ap, Mapping)
            or type(ap.get("version")) is not int
            or ap.get("version") != _AUTHORITATIVE_POLICY_VERSION
            or ap.get("companion_entry") != _EXPECTED_COMPANION_ENTRY
            or ap.get("live_status_method") != _EXPECTED_LIVE_STATUS_METHOD
            or ap.get("auto_signature_entry") != _EXPECTED_AUTO_SIGNATURE_ENTRY
            or ap.get("readonly_safe") is not True
        ):
            return False, "bridge_policy_unsupported", "capability_manifest", ""
        return True, "ok", "capability_manifest", _sha256_text(raw_bytes.decode("utf-8"))

    # Genuinely absent: bounded legacy version allowlist fallback only.
    if version in _LEGACY_SUPPORTED_BRIDGE_POLICY:
        return True, "ok", "legacy_version_allowlist", "legacy"
    return False, "bridge_policy_unsupported", "legacy_version_allowlist", ""


def _bridge_authoritative_auto_signature(cls, bridge) -> Optional[str]:
    """Read the authoritative M5 automatic policy signature from the loaded Bridge package."""
    pkg_name = cls.__module__.rsplit(".", 1)[0]
    with _BRIDGE_IMPORT_LOCK:
        cand_mod = sys.modules.get(pkg_name + ".candidates")
        if cand_mod is None:
            bytecode = sys.dont_write_bytecode
            sys.dont_write_bytecode = True
            try:
                cand_mod = importlib.import_module(".candidates", pkg_name)
            except Exception:
                return None
            finally:
                sys.dont_write_bytecode = bytecode
    sig_fn = getattr(cand_mod, "_signature", None)
    if not callable(sig_fn):
        return None
    try:
        sig = sig_fn(bridge)
        return sig if isinstance(sig, str) and sig else None
    except Exception:
        return None


def _bridge_companion(home: Path):
    """Use the installed Bridge policy code without registering or opening the plugin."""
    root = home.resolve() / "plugins" / BRIDGE_PLUGIN_ID
    manifest = root / "plugin.yaml"
    if root.resolve() != root or manifest.resolve() != manifest:
        return None, "bridge_policy_unavailable"
    if not manifest.is_file():
        return None, "bridge_policy_unavailable"
    metadata = _parse_yaml_readonly(manifest) or {}
    version = str(metadata.get("version") or "")
    compat, reason, _source, cache_salt = _evaluate_bridge_policy_compatibility(root, metadata)
    if not compat:
        return None, reason
    source_dir = root / "astakos_followup_bridge"
    if source_dir.resolve() != source_dir:
        return None, "bridge_policy_unavailable"
    name = "_explorer_bridge_" + _sha256_text(f"{source_dir}:{version}:{cache_salt}")
    with _BRIDGE_IMPORT_LOCK:
        loaded = sys.modules.get(name + ".companion")
        if loaded is not None:
            cls = loaded.Companion
            if not (callable(getattr(cls, "load", None)) and callable(getattr(cls, "live_status", None)) and callable(getattr(cls, "_live_key", None))):
                return None, "bridge_policy_unavailable"
            return cls, None
        source = source_dir / "companion.py"
        if not source.is_file() or source.resolve() != source:
            return None, "bridge_policy_unavailable"
        package = ModuleType(name)
        package.__path__ = [str(source_dir)]
        sys.modules[name] = package
        bytecode = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            cls = importlib.import_module(".companion", name).Companion
            if not (callable(getattr(cls, "load", None)) and callable(getattr(cls, "live_status", None)) and callable(getattr(cls, "_live_key", None))):
                for entry in list(sys.modules):
                    if entry == name or entry.startswith(name + "."):
                        sys.modules.pop(entry, None)
                return None, "bridge_policy_unavailable"
            return cls, None
        except Exception:
            for entry in list(sys.modules):
                if entry == name or entry.startswith(name + "."):
                    sys.modules.pop(entry, None)
            return None, "bridge_policy_unavailable"
        finally:
            sys.dont_write_bytecode = bytecode


def _bridge_live_status(conn, home, read_setting, profile_id, owner, channel):
    try:
        cls, reason = _bridge_companion(home)
        if cls is None:
            return {"available": False, "mode": "unknown", "reason": reason}
        bridge = cls.load(home, read_setting)
        if (bridge.profile_id, bridge.owner, bridge.channel) != (profile_id, owner, channel):
            return {"available": False, "mode": "unknown", "reason": "bridge_identity_mismatch"}
        key = bridge._live_key()
        row = conn.execute("SELECT v FROM kv WHERE k = ?", (key,)).fetchone()
        value = row["v"] if row is not None else None

        class ReadOnlyGrant:
            def get_kv(self, requested):
                return value if requested == key else None

        status = bridge.live_status(ReadOnlyGrant())
        matched = status["mode"] == "live" or status["pilot_exhausted"]
        if not (bridge.live_delivery_enabled and bridge.cron_enabled and bridge.channel == "telegram"):
            consent = "disabled"
        elif not value or value == "off":
            consent = "off"
        elif status["pilot_exhausted"]:
            consent = "exhausted"
        else:
            consent = "valid" if matched else "invalid"
        return {
            "available": True,
            "mode": status["mode"],
            "continuous": status["continuous"],
            "pilot_remaining_dms": status["pilot_remaining_dms"],
            "pilot_exhausted": status["pilot_exhausted"],
            "policy_hash_matched": matched if row is not None else None,
            "consent_status": consent,
            "automatic_post_event_outcome_checkin": getattr(bridge, "automatic_post_event_outcome_checkin", False),
            "automatic_adaptive_outcome_checkin": getattr(bridge, "automatic_adaptive_outcome_checkin", False),
            "_authoritative_auto_signature": _bridge_authoritative_auto_signature(cls, bridge),
        }
    except Exception:
        return {"available": False, "mode": "unknown", "reason": "bridge_policy_unavailable"}


def read_bridge_config(home: Path, profile_id: str, owner_user_id: str) -> dict[str, Any]:
    """Read Bridge settings read-only without exposing owner_id, recipient, or credentials."""
    home = Path(home)
    cfg = _parse_yaml_readonly(home / "config.yaml")
    if cfg is None:
        return {"available": False, "reason": "config_unavailable"}
    plugins = cfg.get("plugins") or {}
    if not isinstance(plugins, dict):
        return {"available": False, "reason": "plugins_config_missing"}
    enabled_list = plugins.get("enabled") or ()
    disabled_list = plugins.get("disabled") or ()
    enabled = BRIDGE_PLUGIN_ID in enabled_list and BRIDGE_PLUGIN_ID not in disabled_list
    entry = (plugins.get("entries") or {}).get(BRIDGE_PLUGIN_ID) or {}
    settings = (entry.get("settings") or {}) if isinstance(entry, dict) else {}
    legacy = (entry.get("config") or {}) if isinstance(entry, dict) else {}

    def read_setting(key: str, default: Any = None) -> Any:
        if isinstance(settings, dict) and key in settings:
            return settings[key]
        if isinstance(legacy, dict) and key in legacy:
            return legacy[key]
        return default

    owner = str(read_setting("owner_id", "") or "").strip()
    channel = str(read_setting("channel", "") or "").strip().lower()
    recipient = str(read_setting("recipient", "") or "").strip()
    language = str(read_setting("language", "el") or "el").strip().lower()
    cron_enabled = read_setting("cron_enabled", False) is True
    live_ceiling = read_setting("live_delivery_enabled", False) is True
    continuous_ceiling = read_setting("continuous_delivery_enabled", False) is True
    show_details = read_setting("show_notification_details", False) is True
    show_questions = read_setting("show_notification_questions", False) is True
    detect = read_setting("automatic_detection", False) is True
    create = read_setting("automatic_creation", False) is True
    enroll = read_setting("automatic_enrollment", False) is True
    include_unscoped = read_setting("automatic_include_unscoped", False) is True
    post_event_checkin = read_setting("automatic_post_event_outcome_checkin", False) is True
    adaptive_checkin = read_setting("automatic_adaptive_outcome_checkin", False) is True
    raw_hours = read_setting("automatic_recheck_hours", {})
    recheck_hours = dict(raw_hours) if isinstance(raw_hours, dict) else {}
    safe_recheck_hours = {
        str(k): v
        for k, v in recheck_hours.items()
        if isinstance(k, str)
        and _SAFE_CODE_RE.fullmatch(k)
        and isinstance(v, (int, float))
        and not isinstance(v, bool)
    }
    cutoff = str(read_setting("automatic_event_recheck_cutoff", DEFAULT_EVENT_RECHECK_CUTOFF) or DEFAULT_EVENT_RECHECK_CUTOFF)
    tz_name = str(read_setting("timezone", "Europe/Athens") or "Europe/Athens").strip()
    try:
        quiet_start = int(read_setting("quiet_start_hour", 23))
        quiet_end = int(read_setting("quiet_end_hour", 8))
        cooldown_min = int(read_setting("cooldown_minutes", 90))
    except (ValueError, TypeError):
        return {"available": False, "reason": "config_invalid", "plugin_enabled": enabled}

    # Verify owner_links read-only
    links_ok = False
    links_path = home / "astakos_memory" / "owner-links.json"
    if links_path.is_file():
        try:
            links = json.loads(links_path.read_text(encoding="utf-8-sig"))
            if isinstance(links, dict) and channel in ALLOWED_CHANNELS and recipient and owner:
                links_ok = links.get(channel, {}).get(recipient) == owner
        except Exception:
            links_ok = False

    identity_ok = bool(owner and owner == owner_user_id and channel in ALLOWED_CHANNELS and recipient and links_ok)
    if not identity_ok:
        return {
            "available": False,
            "reason": "bridge_identity_mismatch",
            "plugin_enabled": enabled,
        }

    auto_ceiling = int(detect) + int(create) + int(enroll) if not ((create and not detect) or (enroll and not create)) else 0
    warnings: list[str] = []
    mem_cfg_path = home / "astakos_memory" / "config.json"
    if not include_unscoped and mem_cfg_path.is_file():
        try:
            mem_cfg = json.loads(mem_cfg_path.read_text(encoding="utf-8-sig"))
            if isinstance(mem_cfg, dict) and mem_cfg.get("shared_owner_channels") is True:
                warnings.append("shared_owner_channels_requires_include_unscoped")
        except Exception:
            pass

    scope_id = _fingerprint([profile_id, owner, channel])
    sig_fields: list[Any] = [recipient, auto_ceiling, include_unscoped, recheck_hours]
    if cutoff != DEFAULT_EVENT_RECHECK_CUTOFF:
        sig_fields.append(cutoff)
    if (tz_name, quiet_start, quiet_end) != ("Europe/Athens", 23, 8):
        sig_fields.append({"gate": [tz_name, quiet_start, quiet_end]})
    if post_event_checkin:
        sig_fields.append("post-event-outcome-checkin-v1")
    if adaptive_checkin:
        sig_fields.append("adaptive-outcome-checkin-v1")
    auto_signature = _fingerprint(sig_fields)
    if enabled:
        cls, _ = _bridge_companion(home)
        if cls is not None:
            try:
                bridge_obj = cls.load(home, read_setting)
                if (bridge_obj.profile_id, bridge_obj.owner, bridge_obj.channel) == (profile_id, owner, channel):
                    auth_sig = _bridge_authoritative_auto_signature(cls, bridge_obj)
                    if auth_sig is not None:
                        auto_signature = auth_sig
            except Exception:
                pass

    review_kv_key = "m4_review:" + hashlib.sha256(_canonical_json([profile_id, owner, channel]).encode()).hexdigest()
    policy_kv_key = "m5_policy:" + scope_id

    return {
        "available": True,
        "plugin_enabled": enabled,
        "channel": channel,
        "language": language,
        "cron_enabled": cron_enabled,
        "live_delivery_enabled": live_ceiling,
        "continuous_delivery_enabled": continuous_ceiling,
        "show_notification_details": show_details,
        "show_notification_questions": show_questions,
        "automatic_ceiling": auto_ceiling,
        "automatic_include_unscoped": include_unscoped,
        "automatic_recheck_hours": safe_recheck_hours,
        "quiet_hours": {"start": quiet_start, "end": quiet_end, "timezone": tz_name},
        "cooldown_minutes": cooldown_min,
        "warnings": warnings,
        # Internal lookup keys — MUST be stripped before returning JSON to the browser.
        "_scope_id": scope_id,
        "_auto_signature": auto_signature,
        "_live_status": lambda conn: (
            _bridge_live_status(conn, home, read_setting, profile_id, owner, channel)
            if enabled else {"available": False, "mode": "unknown", "reason": "bridge_plugin_disabled"}
        ),
        "_review_kv_key": review_kv_key,
        "_policy_kv_key": policy_kv_key,
    }


def read_bridge_cron(home: Path, contains_secret_fn, redact_fn) -> dict[str, Any]:
    """Read safe operational metadata for the Bridge cron job without exposing prompts/errors/logs."""
    home = Path(home)
    jobs_path = home / "cron" / "jobs.json"
    if not jobs_path.is_file():
        return {"available": False, "reason": "cron_jobs_missing"}
    try:
        data = json.loads(jobs_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {"available": False, "reason": "cron_jobs_unreadable"}

    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    if not isinstance(jobs, list):
        return {"available": False, "reason": "cron_jobs_invalid"}

    job = None
    for entry in jobs:
        if not isinstance(entry, dict):
            continue
        script = str(entry.get("script") or "").lower()
        name = str(entry.get("name") or "").lower()
        if script == "bridge-tick.py" or "astakos follow-up bridge" in name:
            job = entry
            break
    if job is None:
        return {"available": False, "reason": "bridge_cron_job_not_found"}

    sched = job.get("schedule")
    sched_display = ""
    if isinstance(sched, dict):
        sched_display = str(sched.get("display") or sched.get("expr") or "")
    elif isinstance(sched, str):
        sched_display = sched
    if not sched_display and job.get("schedule_display"):
        sched_display = str(job.get("schedule_display"))

    paused_reason = ""
    raw_paused = job.get("paused_reason")
    if isinstance(raw_paused, str) and raw_paused.strip() and not contains_secret_fn(raw_paused):
        paused_reason = _clean_text(raw_paused, redact_fn, max_len=120)

    last_status = job.get("last_status")
    safe_status = str(last_status) if isinstance(last_status, str) and _SAFE_CODE_RE.fullmatch(last_status) else None
    has_error = bool(job.get("last_error") or job.get("last_delivery_error") or safe_status in {"error", "failed"})

    out: dict[str, Any] = {
        "available": True,
        "job_id": str(job.get("id") or "") if isinstance(job.get("id"), str) else "",
        "name": _clean_text(job.get("name") or "Astakos Follow-up Bridge", redact_fn, max_len=100),
        "schedule_display": sched_display if _SAFE_CODE_RE.fullmatch(sched_display.replace("*", "x").replace("/", "x")) else sched_display[:40],
        "enabled": bool(job.get("enabled")) if "enabled" in job else None,
        "state": str(job.get("state") or "") if isinstance(job.get("state"), str) else None,
        "paused": bool(job.get("paused")) if "paused" in job else (job.get("state") == "paused"),
        "paused_reason": paused_reason or None,
        "timezone": str(job.get("timezone") or "Europe/Athens"),
        "last_run_at": to_athens_iso(job.get("last_run_at")),
        "next_run_at": to_athens_iso(job.get("next_run_at")),
        "last_status": safe_status,
        "failure_streak": int(job.get("failure_streak") or 0) if type(job.get("failure_streak")) is int else None,
        "last_run_silent": bool(job.get("last_run_silent")) if isinstance(job.get("last_run_silent"), bool) else None,
        "has_error": has_error,
        "last_execution": None,
    }

    # Optional read-only executions.db lookup for latest execution outcome (no raw error strings).
    exec_db = home / "cron" / "executions.db"
    if out["job_id"] and exec_db.is_file():
        conn = None
        try:
            conn = sqlite3.connect(exec_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            row = conn.execute(
                "SELECT status, started_at, finished_at, scheduled_instant, delivery_outcome, error "
                "FROM executions WHERE job_id = ? ORDER BY COALESCE(finished_at, started_at, claimed_at) DESC LIMIT 1",
                (out["job_id"],),
            ).fetchone()
            if row is not None:
                ex_status = row["status"]
                safe_ex_status = str(ex_status) if isinstance(ex_status, str) and _SAFE_CODE_RE.fullmatch(ex_status) else None
                deliv_out = row["delivery_outcome"]
                safe_deliv_out = str(deliv_out) if isinstance(deliv_out, str) and _SAFE_CODE_RE.fullmatch(deliv_out) else None
                out["last_execution"] = {
                    "status": safe_ex_status,
                    "started_at": to_athens_iso(row["started_at"]),
                    "finished_at": to_athens_iso(row["finished_at"]),
                    "scheduled_instant": to_athens_iso(row["scheduled_instant"]),
                    "delivery_outcome": safe_deliv_out,
                    "has_error": bool(row["error"]),
                }
        except Exception:
            out["last_execution"] = None
        finally:
            if conn is not None:
                conn.close()

    return out


def _lookup_additional_authorized_facts(
    home: Path,
    policy: dict[str, Any],
    ctx: Any,
    fact_ids: set[str],
    now_dt: datetime,
    *,
    verified_channels: tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Targeted read-only lookup when the main Memory snapshot was truncated."""
    if not fact_ids:
        return {}
    db = home / "astakos_memory" / "astakos_memory.db"
    if not db.is_file():
        return {}
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        if verified_channels is not None:
            id_sql, id_args = policy["sql_read_filter"](ctx, alias="f")
            if verified_channels:
                cph = ",".join("?" for _ in verified_channels)
                where = f"({id_sql}) AND (COALESCE(TRIM(f.applicable_channel), '') = '' OR LOWER(TRIM(f.applicable_channel)) IN ({cph}))"
                args = (*id_args, *verified_channels)
            else:
                where = f"({id_sql}) AND COALESCE(TRIM(f.applicable_channel), '') = ''"
                args = id_args
        else:
            where, args = policy["sql_retrieval_filter"](ctx, alias="f")
        result: dict[str, dict[str, Any]] = {}
        ids_list = sorted(fact_ids)
        for offset in range(0, len(ids_list), 200):
            chunk = ids_list[offset : offset + 200]
            placeholders = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT id, profile_id, owner_user_id, visibility, scope, session_id, applicable_channel, "
                f"entity, attribute, slot_key, content, status, revision, "
                f"valid_from, valid_until, superseded_by "
                f"FROM facts f WHERE ({where}) AND status IN ('active','superseded','archived') "
                f"AND f.id IN ({placeholders})",
                (*args, *chunk),
            ):
                item = dict(row)
                ok_read, _ = policy["can_read_fact"](ctx, item)
                if not ok_read:
                    continue
                app_ch = str(item.get("applicable_channel") or "").strip().lower()
                if verified_channels is not None and app_ch and app_ch not in verified_channels:
                    continue
                item["effective_status"] = _effective_memory_status(item, now_dt)
                result[item["id"]] = item
        return result
    except Exception:
        return {}
    finally:
        conn.close()


def _classify_attempt_delivery_state(status: str, message_id: Any, contains_secret_fn) -> str:
    st = str(status or "").strip().lower()
    if st == "sent":
        return "confirmed" if _is_valid_message_id(message_id, contains_secret_fn) else "attempted_unconfirmed"
    if st == "claimed":
        return "attempted_unconfirmed"
    if st == "uncertain":
        return "uncertain_unconfirmed"
    if st == "refused":
        return "refused"
    if st == "failed":
        return "failed"
    return "attempted_unconfirmed"


def _sanitize_event_detail(
    raw_json: str,
    *,
    auth_facts: dict[str, dict[str, Any]],
    source_authorized: bool,
    contains_secret_fn,
    redact_fn,
) -> tuple[dict[str, Any], bool]:
    obj = _safe_json_obj(raw_json)
    out: dict[str, Any] = {}
    redacted_any = False
    for key, val in obj.items():
        if key in SAFE_EVENT_DETAIL_SCALARS:
            if isinstance(val, (int, float, bool)) or val is None:
                out[key] = val
            elif isinstance(val, str):
                if key in {"next_eval_at_utc", "deadline_utc", "valid_until", "lease_until_utc", "event_policy_expiry"}:
                    out[key] = to_athens_iso(val) or _clean_text(val, redact_fn, max_len=64)
                else:
                    out[key] = _clean_text(val, redact_fn, max_len=140)
        elif key in SAFE_EVENT_FACT_ID_KEYS:
            if isinstance(val, str) and val in auth_facts:
                out[key] = val
            elif val:
                out[key] = None
                redacted_any = True
        elif key in SAFE_EVENT_SLOT_KEYS:
            if source_authorized and isinstance(val, str) and not contains_secret_fn(val):
                out[key] = _clean_text(val, redact_fn, max_len=120)
            elif val:
                redacted_any = True
    return out, redacted_any


def _event_severity(event_type: str) -> str:
    et = str(event_type or "").upper()
    if any(tok in et for tok in ("FAILED", "ERROR", "CYCLE", "MISSING_OR_REVOKED", "ABORTED")):
        return "error"
    if any(tok in et for tok in ("UNCERTAIN", "RESTORE", "INVALID", "HELD", "EXPIRED", "QUARANTINE", "DRIFT", "SPLIT", "REFUSED")):
        return "warning"
    return "info"


OPERATIONAL_BUCKETS = (
    "actionable_scheduled",
    "awaiting_outcome_exhausted",
    "uncertain_review",
    "held_or_blocked",
    "expired_or_archived",
    "completed",
    "cancelled",
)


def _lifetime_delivery_account_ro(
    conn: sqlite3.Connection,
    fu: dict[str, Any],
) -> dict[str, Any]:
    """Read-only unified lifetime delivery account matching BridgeStore._lifetime_delivery_account_tx."""
    prof = str(fu.get("profile_id") or "")
    owner = str(fu.get("owner_user_id") or "")
    ch = str(fu.get("delivery_channel") or "")
    seen: dict[str, int] = {}
    seen_dks: set[str] = set()
    seen_children_of: set[str] = set()
    seen_preds: set[str] = set()
    queue: list[tuple[str, str]] = []
    lineage_complete = True

    def _parse_cond(raw: Any) -> tuple[dict[str, Any] | None, bool]:
        if raw is None or raw == "":
            return {}, True
        if isinstance(raw, dict):
            return raw, True
        if not isinstance(raw, str):
            return None, False
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            return None, False
        return (obj, True) if isinstance(obj, dict) else (None, False)

    def _enqueue(row: sqlite3.Row) -> None:
        nonlocal lineage_complete
        rid = str(row["id"] or "")
        if not rid or rid in seen:
            return
        if len(seen) >= LIFETIME_MAX_LINEAGE_NODES:
            lineage_complete = False
            return
        seen[rid] = max(0, int(row["sends_count"] or 0))
        rdk = str(row["dedup_key"] or "").strip()
        if rdk and rdk not in seen_dks:
            seen_dks.add(rdk)
            queue.append(("dk", rdk))
        c_obj, ok_cond = _parse_cond(row["condition_json"])
        if not ok_cond or c_obj is None:
            lineage_complete = False
        else:
            raw_pred = c_obj.get("predecessor_followup_id")
            if raw_pred is not None and not isinstance(raw_pred, str):
                lineage_complete = False
            else:
                pred = str(raw_pred or "").strip()
                if pred and pred not in seen and pred not in seen_preds:
                    seen_preds.add(pred)
                    queue.append(("pred", pred))
        if rid not in seen_children_of:
            seen_children_of.add(rid)
            queue.append(("child", rid))

    fid = str(fu.get("id") or "").strip()
    if fid:
        r0 = conn.execute(
            "SELECT id, dedup_key, sends_count, condition_json FROM followups "
            "WHERE id = ? AND profile_id = ? AND owner_user_id = ? AND delivery_channel = ?",
            (fid, prof, owner, ch),
        ).fetchone()
        if r0 is not None:
            _enqueue(r0)

    dk = str(fu.get("dedup_key") or "").strip()
    if dk and dk not in seen_dks:
        seen_dks.add(dk)
        queue.append(("dk", dk))

    steps = 0
    while queue and steps < LIFETIME_MAX_LINEAGE_STEPS:
        kind, target = queue.pop(0)
        steps += 1
        if kind == "dk":
            rows = conn.execute(
                "SELECT id, dedup_key, sends_count, condition_json FROM followups "
                "WHERE profile_id = ? AND owner_user_id = ? AND delivery_channel = ? AND dedup_key = ?",
                (prof, owner, ch, target),
            ).fetchall()
            for row in rows:
                _enqueue(row)
                if not lineage_complete and len(seen) >= LIFETIME_MAX_LINEAGE_NODES:
                    break
        elif kind == "pred":
            if target in seen:
                continue
            row = conn.execute(
                "SELECT id, dedup_key, sends_count, condition_json FROM followups "
                "WHERE id = ? AND profile_id = ? AND owner_user_id = ? AND delivery_channel = ?",
                (target, prof, owner, ch),
            ).fetchone()
            if row is None:
                lineage_complete = False
            else:
                _enqueue(row)
        elif kind == "child":
            try:
                crows = conn.execute(
                    "SELECT id, dedup_key, sends_count, condition_json FROM followups "
                    "WHERE profile_id = ? AND owner_user_id = ? AND delivery_channel = ? "
                    "AND json_extract(condition_json, '$.predecessor_followup_id') = ?",
                    (prof, owner, ch, target),
                ).fetchall()
            except sqlite3.OperationalError:
                crows = []
                all_rows = conn.execute(
                    "SELECT id, dedup_key, sends_count, condition_json FROM followups "
                    "WHERE profile_id = ? AND owner_user_id = ? AND delivery_channel = ?",
                    (prof, owner, ch),
                ).fetchall()
                for ar in all_rows:
                    c_obj, ok_cond = _parse_cond(ar["condition_json"])
                    if not ok_cond or c_obj is None:
                        lineage_complete = False
                        continue
                    if str(c_obj.get("predecessor_followup_id") or "").strip() == target:
                        crows.append(ar)
            for crow in crows:
                _enqueue(crow)
                if not lineage_complete and len(seen) >= LIFETIME_MAX_LINEAGE_NODES:
                    break

    if queue:
        lineage_complete = False

    committed_sends = sum(seen.values())
    reserved_attempts = 0
    if seen:
        ids = list(seen.keys())
        ph = ",".join("?" for _ in ids)
        legacy_settled = _verified_legacy_settled_uncertain_attempts_ro(conn, ids)
        att_rows = conn.execute(
            f"SELECT attempt_id, status FROM delivery_attempts "
            f"WHERE followup_id IN ({ph}) AND status IN ('claimed', 'uncertain')",
            ids,
        ).fetchall()
        for ar in att_rows:
            if str(ar["status"] or "") == "uncertain" and str(ar["attempt_id"] or "") in legacy_settled:
                continue
            reserved_attempts += 1

    total_used = committed_sends + reserved_attempts
    return {
        "committed_sends": committed_sends,
        "reserved_attempts": reserved_attempts,
        "total_used": total_used,
        "lineage_complete": lineage_complete,
        "exhausted": (not lineage_complete) or (total_used >= LIFETIME_MAX_SENDS),
    }


def _verified_legacy_settled_uncertain_attempts_ro(
    conn: sqlite3.Connection,
    followup_ids: list[str] | tuple[str, ...],
) -> dict[str, tuple[str, str, str]]:
    """Read-only parity check matching BridgeStore._verified_legacy_settled_uncertain_attempts_tx.

    Returns {attempt_id: (followup_id, message_id, finished_at_iso)} ONLY when exact persisted
    receipt evidence proves an origin/main 'uncertain' attempt row was already committed to
    followups.sends_count by UNCERTAIN_RESOLVED_SENT. Fails closed on any ambiguity or conflict.
    """
    clean_ids = [str(fid).strip() for fid in followup_ids if str(fid or "").strip()]
    if not clean_ids:
        return {}
    ph = ",".join("?" for _ in clean_ids)
    cand_rows = conn.execute(
        f"SELECT attempt_id, followup_id, bound_fact_id, bound_revision, "
        f"target_channel, created_at_utc, finished_at_utc "
        f"FROM delivery_attempts "
        f"WHERE followup_id IN ({ph}) AND status = 'uncertain' "
        f"ORDER BY created_at_utc ASC, attempt_id ASC",
        clean_ids,
    ).fetchall()
    if not cand_rows:
        return {}

    unc_by_fu: dict[str, list[sqlite3.Row]] = {}
    for ar in cand_rows:
        unc_by_fu.setdefault(str(ar["followup_id"]), []).append(ar)

    verified: dict[str, tuple[str, str, str]] = {}
    for fid, unc_rows in unc_by_fu.items():
        fu = conn.execute(
            "SELECT status, sends_count, last_sent_msg_id, last_sent_at_utc, "
            "last_sent_fact_id, last_sent_revision, bound_fact_id, "
            "bound_revision, delivery_channel "
            "FROM followups WHERE id = ?",
            (fid,),
        ).fetchone()
        if fu is None or str(fu["status"] or "") != "completed":
            continue
        if int(fu["sends_count"] or 0) < 1:
            continue
        rec_msg = str(fu["last_sent_msg_id"] or "").strip()
        if not rec_msg:
            continue

        ev_row = conn.execute(
            "SELECT ts_utc, detail_json FROM followup_events "
            "WHERE followup_id = ? "
            "  AND event_type = 'UNCERTAIN_RESOLVED_SENT' "
            "  AND old_status = 'uncertain_sent' "
            "  AND new_status = 'completed' "
            "ORDER BY id DESC LIMIT 1",
            (fid,),
        ).fetchone()
        if ev_row is None:
            continue
        try:
            detail = json.loads(ev_row["detail_json"] or "{}")
        except (ValueError, TypeError):
            continue
        if not isinstance(detail, dict):
            continue
        if str(detail.get("message_id") or "").strip() != rec_msg:
            continue
        if str(detail.get("settled_attempt_id") or "").strip():
            continue

        already_sent = conn.execute(
            "SELECT 1 FROM delivery_attempts "
            "WHERE followup_id = ? AND status = 'sent' AND message_id = ? LIMIT 1",
            (fid, rec_msg),
        ).fetchone()
        if already_sent is not None:
            continue

        unc_by_id = {str(ar["attempt_id"]): ar for ar in unc_rows}
        eff_finished = str(fu["last_sent_at_utc"] or ev_row["ts_utc"] or "").strip()
        ev_id_raw = detail.get("evidence_id")

        if ev_id_raw is not None:
            if not (isinstance(ev_id_raw, int) and not isinstance(ev_id_raw, bool) and ev_id_raw > 0):
                continue
            dre = conn.execute(
                "SELECT attempt_id, target_channel, message_id "
                "FROM delivery_receipt_evidence "
                "WHERE id = ? AND followup_id = ? AND evidence_kind = 'late_confirmed_receipt'",
                (ev_id_raw, fid),
            ).fetchone()
            if dre is None or str(dre["message_id"] or "").strip() != rec_msg:
                continue
            att_id = str(dre["attempt_id"] or "").strip()
            ar = unc_by_id.get(att_id)
            if ar is None:
                continue
            if str(dre["target_channel"] or "").strip().lower() != str(ar["target_channel"] or "").strip().lower():
                continue
            verified[att_id] = (fid, rec_msg, eff_finished)
            continue

        dre_matches = conn.execute(
            "SELECT DISTINCT attempt_id, target_channel "
            "FROM delivery_receipt_evidence "
            "WHERE followup_id = ? AND evidence_kind = 'late_confirmed_receipt' AND message_id = ?",
            (fid, rec_msg),
        ).fetchall()
        matched_ids = [
            str(r["attempt_id"] or "").strip()
            for r in dre_matches
            if str(r["attempt_id"] or "").strip() in unc_by_id
            and str(r["target_channel"] or "").strip().lower()
            == str(unc_by_id[str(r["attempt_id"] or "").strip()]["target_channel"] or "").strip().lower()
        ]
        if dre_matches:
            unique_ids = sorted(set(matched_ids))
            if len(unique_ids) == 1:
                verified[unique_ids[0]] = (fid, rec_msg, eff_finished)
            continue

        if len(unc_rows) != 1:
            continue
        ar = unc_rows[0]
        exp_fact_id = str(fu["last_sent_fact_id"] or fu["bound_fact_id"] or "")
        exp_rev = fu["last_sent_revision"] if fu["last_sent_revision"] is not None else fu["bound_revision"]
        if exp_rev is None:
            continue
        if str(ar["bound_fact_id"] or "") != exp_fact_id:
            continue
        if int(ar["bound_revision"]) != int(exp_rev):
            continue
        if str(ar["target_channel"] or "").strip().lower() != str(fu["delivery_channel"] or "").strip().lower():
            continue
        ev_dt = _parse_aware_utc_dt(ev_row["ts_utc"])
        att_dt = _parse_aware_utc_dt(ar["created_at_utc"])
        if ev_dt is None or att_dt is None or ev_dt < att_dt:
            continue
        verified[str(ar["attempt_id"])] = (fid, rec_msg, eff_finished)

    return verified


def _classify_operational_bucket(
    status: str,
    sends_count: int,
    max_sends: int,
    *,
    has_restore_hold: bool,
    has_uncertain_attempt: bool = False,
    validity_expired: bool = False,
    deadline_expired: bool = False,
    policy_expired: bool = False,
    future_valid: bool = False,
    budget_exhausted: bool | None = None,
) -> str:
    """Classify a follow-up into one mutually exclusive operational bucket aligned with SendGate."""
    if status == "expired":
        return "expired_or_archived"
    if status == "completed":
        return "completed"
    if status == "cancelled":
        return "cancelled"
    if has_restore_hold:
        return "held_or_blocked"
    if status == "uncertain_sent" or has_uncertain_attempt:
        return "uncertain_review"
    if validity_expired or deadline_expired or policy_expired:
        return "expired_or_archived"
    if status in {"proposed", "blocked", "needs_recheck", "needs_rebind_review"} or future_valid:
        return "held_or_blocked"
    if status == "active":
        exhausted = budget_exhausted if budget_exhausted is not None else (max_sends > 0 and sends_count >= max_sends)
        if exhausted:
            return "awaiting_outcome_exhausted"
        return "actionable_scheduled"
    return "held_or_blocked"


def _event_category(event_type: str) -> str:
    et = str(event_type or "").upper()
    if et in {"SENT", "CLAIMED", "SEND_UNCERTAIN", "SEND_ABORTED_PRE_DISPATCH", "LATE_DELIVERY_EVIDENCE_RECORDED",
              "UNCERTAIN_RESOLVED_SENT", "UNCERTAIN_RESOLVED_CANCELLED", "UNCERTAIN_CLOSED_IN_SHADOW"}:
        return "delivery"
    if et in {"OWNER_SCHEDULE_CHANGED", "REVIEW_ENROLLED", "REVIEW_UNENROLLED", "LEASE_EXPIRED_RECLAIMED"}:
        return "scheduling"
    if et in {"STRUCTURED_STATUS_COMPLETED", "STRUCTURED_STATUS_CANCELLED"}:
        return "completion"
    if et in RECONCILIATION_EVENTS:
        return "reconciliation"
    if et in {"COMPLETED", "CANCELLED", "TEST_CLEANUP_CANCELLED", "DEADLINE_EXPIRED", "CANDIDATE_CONFIRMED_END"}:
        return "completion"
    return "state"


def bridge_snapshot(
    home: Path,
    memory_snap: dict[str, Any],
    policy: dict[str, Any],
    ctx: Any,
    now: str | None = None,
    *,
    verified_channels: tuple[str, ...] | frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Read an independent, fail-closed snapshot of Bridge schema v6."""
    start = time.perf_counter()
    home = Path(home)
    now_iso = now or datetime.now(timezone.utc).isoformat()
    now_dt = parse_instant(now_iso) or datetime.now(timezone.utc)
    now_athens = now_dt.astimezone(athens_tz()).isoformat()
    norm_vchs: tuple[str, ...] | None = None
    if verified_channels is not None:
        norm_vchs = tuple(sorted({
            str(ch).strip().lower() for ch in verified_channels
            if isinstance(ch, str) and str(ch).strip().lower() in KNOWN_APPLICABLE_CHANNELS
        }))
    vch_set = set(norm_vchs) if norm_vchs is not None else set()

    if not getattr(ctx, "profile_id", "") or not getattr(ctx, "user_id", ""):
        return {
            "status": "unavailable",
            "reason": "bridge_scope_unavailable",
            "display_timezone": "Europe/Athens",
            "as_of": now_athens,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }

    contains_secret_fn, redact_fn = _load_secret_helpers(home)
    db_path = home / "plugin-data" / BRIDGE_PLUGIN_ID / "bridge.db"
    if not db_path.is_file():
        return {
            "status": "unavailable",
            "reason": "bridge_db_missing",
            "display_timezone": "Europe/Athens",
            "as_of": now_athens,
            "cron": read_bridge_cron(home, contains_secret_fn, redact_fn),
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }

    cfg = read_bridge_config(home, ctx.profile_id, ctx.user_id)
    cron = read_bridge_cron(home, contains_secret_fn, redact_fn)

    conn = None
    try:
        # Strict read-only URI mode; never instantiate BridgeStore or trigger migrations.
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN")

        ver_row = conn.execute("SELECT value FROM cursor_meta WHERE key = 'schema_version'").fetchone()
        if not ver_row or str(ver_row["value"]) != str(SUPPORTED_BRIDGE_SCHEMA):
            return {
                "status": "unavailable",
                "reason": "unsupported_schema",
                "schema": ver_row["value"] if ver_row else None,
                "display_timezone": "Europe/Athens",
                "as_of": now_athens,
                "cron": cron,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            }

        quick_check = str(conn.execute("PRAGMA quick_check").fetchone()[0])

        # Strict fail-closed owner/profile/visibility filter.
        # In channel-neutral mode (norm_vchs is None), restricted followups are excluded.
        # In owner-wide inspection mode, only channels explicitly verified for this owner
        # in owner-links.json are permitted — foreign owners, other profiles, sessions, and
        # unverified channels remain strictly excluded.
        if norm_vchs:
            cph = ",".join("?" for _ in norm_vchs)
            ch_sql = f"(COALESCE(TRIM(applicable_channel), '') = '' OR LOWER(TRIM(applicable_channel)) IN ({cph}))"
            ch_args: tuple[Any, ...] = norm_vchs
        else:
            ch_sql = "COALESCE(TRIM(applicable_channel), '') = ''"
            ch_args = ()

        raw_fu_rows = conn.execute(
            f"""
            SELECT id, profile_id, owner_user_id, visibility, origin_channel, applicable_channel,
                   delivery_channel, root_fact_id, bound_fact_id, bound_revision, bound_slot_key,
                   bound_content_sha256, bound_valid_from_utc, bound_valid_until_utc,
                   bound_entity, bound_attribute, title, trigger_kind, condition_json,
                   dependency_followup_id, dependency_fact_id, timezone, next_eval_at_utc,
                   deadline_utc, status, close_reason, closed_from_channel, sends_count,
                   max_sends, last_sent_at_utc, last_sent_msg_id, last_sent_fact_id,
                   last_sent_revision, last_sent_summary, backoff_step, lease_owner,
                   lease_until_utc, lease_generation, state_version, created_at_utc, updated_at_utc
            FROM followups
            WHERE profile_id = ?
              AND owner_user_id = ?
              AND visibility IN ('global', 'user_private')
              AND {ch_sql}
            ORDER BY updated_at_utc DESC, id ASC
            LIMIT ?
            """,
            (ctx.profile_id, ctx.user_id, *ch_args, FOLLOWUP_LIMIT + 1),
        ).fetchall()

        followups_truncated = len(raw_fu_rows) > FOLLOWUP_LIMIT
        raw_fus = []
        for r in raw_fu_rows[:FOLLOWUP_LIMIT]:
            app_ch = str(r["applicable_channel"] or "").strip().lower()
            if (
                r["profile_id"] != ctx.profile_id
                or r["owner_user_id"] != ctx.user_id
                or r["visibility"] not in ALLOWED_VISIBILITIES
            ):
                continue
            if app_ch and (norm_vchs is None or app_ch not in vch_set):
                continue
            raw_fus.append(dict(r))
        fu_ids = [r["id"] for r in raw_fus]
        fu_id_set = set(fu_ids)

        # Fetch links, attempts, receipt evidence, and events strictly for authorized followups.
        raw_links: list[dict[str, Any]] = []
        raw_attempts: list[dict[str, Any]] = []
        raw_evidence: list[dict[str, Any]] = []
        raw_events: list[dict[str, Any]] = []
        attempts_truncated = False
        events_truncated = False

        if fu_ids:
            ph = ",".join("?" for _ in fu_ids)
            raw_links = [
                dict(r) for r in conn.execute(
                    f"SELECT followup_id, fact_id, role, fact_revision, linked_at_utc "
                    f"FROM followup_fact_links WHERE followup_id IN ({ph}) "
                    f"ORDER BY linked_at_utc DESC, fact_id ASC",
                    tuple(fu_ids),
                ).fetchall()
            ]
            # OMIT target_recipient unconditionally.
            att_rows = conn.execute(
                f"SELECT attempt_id, followup_id, bound_fact_id, bound_revision, target_channel, "
                f"status, message_id, error_code, created_at_utc, finished_at_utc, worker_id, lease_generation "
                f"FROM delivery_attempts WHERE followup_id IN ({ph}) "
                f"ORDER BY created_at_utc DESC, attempt_id ASC LIMIT ?",
                (*fu_ids, ATTEMPT_LIMIT + 1),
            ).fetchall()
            attempts_truncated = len(att_rows) > ATTEMPT_LIMIT
            raw_attempts = [dict(r) for r in att_rows[:ATTEMPT_LIMIT]]

            # OMIT target_recipient unconditionally.
            raw_evidence = [
                dict(r) for r in conn.execute(
                    f"SELECT id, attempt_id, followup_id, target_channel, evidence_kind, "
                    f"message_id, error_code, raw_outcome, observed_at_utc, recorded_at_utc "
                    f"FROM delivery_receipt_evidence WHERE followup_id IN ({ph}) "
                    f"ORDER BY id DESC LIMIT 500",
                    tuple(fu_ids),
                ).fetchall()
            ]

            ev_rows = conn.execute(
                f"SELECT id, followup_id, ts_utc, event_type, actor, source_channel, "
                f"curator_log_id, old_status, new_status, detail_json "
                f"FROM followup_events WHERE followup_id IN ({ph}) "
                f"ORDER BY id DESC LIMIT ?",
                (*fu_ids, EVENT_LIMIT + 1),
            ).fetchall()
            events_truncated = len(ev_rows) > EVENT_LIMIT
            raw_events = [dict(r) for r in ev_rows[:EVENT_LIMIT]]

        # Build authorized non-forgotten Memory fact index.
        auth_facts: dict[str, dict[str, Any]] = {}
        for f in (memory_snap.get("facts") or []):
            fid = f.get("id")
            if fid and f.get("status") in {"active", "superseded", "archived"}:
                auth_facts[fid] = f

        if memory_snap.get("truncated"):
            needed: set[str] = set()
            for r in raw_fus:
                for key in ("bound_fact_id", "root_fact_id", "dependency_fact_id", "last_sent_fact_id"):
                    val = r.get(key)
                    if val and val not in auth_facts:
                        needed.add(val)
            for lk in raw_links:
                fid = lk.get("fact_id")
                if fid and fid not in auth_facts:
                    needed.add(fid)
            if needed:
                auth_facts.update(
                    _lookup_additional_authorized_facts(
                        home, policy, ctx, needed, now_dt, verified_channels=norm_vchs,
                    )
                )

        # Pending restore divergence state per authorized followup (computed over all restore events).
        restore_pending_ids: set[str] = set()
        if fu_ids:
            ph = ",".join("?" for _ in fu_ids)
            last_restore_ev: dict[str, str] = {}
            for row in conn.execute(
                f"SELECT followup_id, event_type FROM followup_events "
                f"WHERE followup_id IN ({ph}) AND event_type IN ({','.join('?' for _ in (RESTORE_RESOLVE_EVENTS | {'ASTAKOS_RESTORE_DETECTED'}))}) "
                f"ORDER BY id ASC",
                (*fu_ids, *(RESTORE_RESOLVE_EVENTS | {"ASTAKOS_RESTORE_DETECTED"})),
            ):
                last_restore_ev[row["followup_id"]] = row["event_type"]
            restore_pending_ids = {
                fid for fid, et in last_restore_ev.items() if et == "ASTAKOS_RESTORE_DETECTED"
            }

        # Group attempts/evidence/links/events by followup for per-case summaries.
        attempts_by_fu: dict[str, list[dict[str, Any]]] = {}
        delivery_counters = {
            "confirmed": 0,
            "attempted_unconfirmed": 0,
            "uncertain_unconfirmed": 0,
            "refused": 0,
            "failed": 0,
            "late_confirmed_receipt": 0,
            "late_error_report": 0,
            "late_timeout_report": 0,
            "scheduled_open": 0,
        }
        attempts_out: list[dict[str, Any]] = []
        fu_source_ok: dict[str, bool] = {}
        for r in raw_fus:
            bf = r.get("bound_fact_id")
            fu_source_ok[r["id"]] = bool(bf and bf in auth_facts)

        legacy_settled_map = _verified_legacy_settled_uncertain_attempts_ro(conn, fu_ids) if fu_ids else {}
        uncertain_attempt_fu_ids: set[str] = set()
        if fu_ids:
            ph = ",".join("?" for _ in fu_ids)
            for ur in conn.execute(
                f"SELECT attempt_id, followup_id FROM delivery_attempts "
                f"WHERE followup_id IN ({ph}) AND status = 'uncertain'",
                tuple(fu_ids),
            ).fetchall():
                if str(ur["attempt_id"]) not in legacy_settled_map:
                    uncertain_attempt_fu_ids.add(str(ur["followup_id"]))
        for a in raw_attempts:
            legacy_entry = legacy_settled_map.get(str(a["attempt_id"]))
            if legacy_entry is not None:
                _leg_fid, leg_msg, _leg_ts = legacy_entry
                d_state = _classify_attempt_delivery_state("sent", leg_msg, contains_secret_fn)
                eff_msg_id = leg_msg if _is_valid_message_id(leg_msg, contains_secret_fn) else None
            else:
                d_state = _classify_attempt_delivery_state(a.get("status"), a.get("message_id"), contains_secret_fn)
                eff_msg_id = a["message_id"] if _is_valid_message_id(a.get("message_id"), contains_secret_fn) else None
            delivery_counters[d_state] = delivery_counters.get(d_state, 0) + 1
            src_ok = fu_source_ok.get(a["followup_id"], False)
            bf = a.get("bound_fact_id")
            item = {
                "attempt_id": a["attempt_id"],
                "followup_id": a["followup_id"],
                "bound_fact_id": bf if (src_ok and bf in auth_facts) else None,
                "bound_revision": a.get("bound_revision"),
                "target_channel": a.get("target_channel") or "",
                "status": a.get("status") or "",
                "delivery_state": d_state,
                "legacy_settled": legacy_entry is not None,
                "message_id": eff_msg_id,
                "error_code": _clean_text(a.get("error_code"), redact_fn, max_len=100) or None,
                "created_at": to_athens_iso(a.get("created_at_utc")),
                "finished_at": to_athens_iso(a.get("finished_at_utc")),
                "lease_generation": a.get("lease_generation"),
            }
            attempts_out.append(item)
            attempts_by_fu.setdefault(a["followup_id"], []).append(item)

        evidence_out: list[dict[str, Any]] = []
        evidence_by_fu: dict[str, list[dict[str, Any]]] = {}
        for ev in raw_evidence:
            kind = str(ev.get("evidence_kind") or "")
            if kind in delivery_counters:
                delivery_counters[kind] += 1
            item = {
                "id": ev["id"],
                "attempt_id": ev["attempt_id"],
                "followup_id": ev["followup_id"],
                "target_channel": ev.get("target_channel") or "",
                "evidence_kind": kind,
                "message_id": ev["message_id"] if _is_valid_message_id(ev.get("message_id"), contains_secret_fn) else None,
                "error_code": _clean_text(ev.get("error_code"), redact_fn, max_len=100) or None,
                "raw_outcome": _clean_text(ev.get("raw_outcome"), redact_fn, max_len=160) or None,
                "observed_at": to_athens_iso(ev.get("observed_at_utc")),
                "recorded_at": to_athens_iso(ev.get("recorded_at_utc")),
            }
            evidence_out.append(item)
            evidence_by_fu.setdefault(ev["followup_id"], []).append(item)

        links_by_fu: dict[str, list[dict[str, Any]]] = {}
        for lk in raw_links:
            fid = lk.get("fact_id")
            accessible = bool(fid and fid in auth_facts)
            fact_meta = auth_facts.get(fid) if accessible else None
            links_by_fu.setdefault(lk["followup_id"], []).append({
                "role": lk["role"],
                "fact_id": fid if accessible else None,
                "accessible": accessible,
                "ref_state": "authorized" if accessible else "missing_or_unauthorized",
                "linked_revision": lk.get("fact_revision"),
                "current_revision": fact_meta.get("revision") if fact_meta else None,
                "fact_effective_status": fact_meta.get("effective_status") if fact_meta else None,
                "linked_at": to_athens_iso(lk.get("linked_at_utc")),
            })

        events_out: list[dict[str, Any]] = []
        reconciliation_outcomes: dict[str, int] = {}
        hold_event_counts: dict[str, int] = {}
        latest_hold_reason_by_fu: dict[str, str] = {}
        latest_expiry_reason_by_fu: dict[str, str] = {}
        expiry_event_types = frozenset({
            "DEADLINE_EXPIRED",
            "EVENT_POLICY_EXPIRED",
            "STALE_INACTIVITY_EXPIRED",
            "FACT_VALIDITY_EXPIRED",
            "CANDIDATE_STALE_EXPIRED",
        })
        for ev in raw_events:
            et = str(ev.get("event_type") or "")
            src_ok = fu_source_ok.get(ev["followup_id"], False)
            detail, detail_redacted = _sanitize_event_detail(
                ev.get("detail_json") or "{}",
                auth_facts=auth_facts,
                source_authorized=src_ok,
                contains_secret_fn=contains_secret_fn,
                redact_fn=redact_fn,
            )
            if et in RECONCILIATION_EVENTS:
                reconciliation_outcomes[et] = reconciliation_outcomes.get(et, 0) + 1
            if et in HOLD_EVENT_TYPES:
                hold_event_counts[et] = hold_event_counts.get(et, 0) + 1
                if ev["followup_id"] not in latest_hold_reason_by_fu:
                    hr = detail.get("reason")
                    latest_hold_reason_by_fu[ev["followup_id"]] = str(hr) if isinstance(hr, str) and hr else et
            if et in expiry_event_types and ev["followup_id"] not in latest_expiry_reason_by_fu:
                er = detail.get("reason")
                latest_expiry_reason_by_fu[ev["followup_id"]] = str(er) if isinstance(er, str) and er else et
            events_out.append({
                "id": ev["id"],
                "followup_id": ev["followup_id"],
                "ts": to_athens_iso(ev.get("ts_utc")),
                "event_type": et,
                "category": _event_category(et),
                "severity": _event_severity(et),
                "actor": _clean_text(ev.get("actor"), redact_fn, max_len=60),
                "source_channel": ev.get("source_channel") or "",
                "old_status": ev.get("old_status"),
                "new_status": ev.get("new_status"),
                "detail": detail,
                "detail_redacted": detail_redacted,
            })

        # Candidate cases linked to authorized followups (only when verified config supplies scope_id).
        candidate_by_fu: dict[str, dict[str, Any]] = {}
        recent_candidates: list[dict[str, Any]] = []
        candidate_diag: dict[str, Any] = {"available": False, "reason": "bridge_config_unavailable"}
        operational_mode: dict[str, Any] = {"available": False, "reason": "bridge_config_unavailable"}
        review_telemetry: dict[str, Any] = {"available": False, "reason": "bridge_config_unavailable"}

        if cfg.get("available"):
            scope_id = cfg["_scope_id"]
            auto_sig = cfg["_auto_signature"]

            # Candidate diagnostics (aggregate counts + safe linked case metadata)
            cand_rows = conn.execute(
                "SELECT decision, reason, category, COUNT(*) AS n FROM candidate_cases WHERE scope = ? GROUP BY decision, reason, category",
                (scope_id,),
            ).fetchall()
            decisions: dict[str, int] = {}
            rejections: dict[str, int] = {}
            reasons_by_decision: dict[str, dict[str, int]] = {}
            categories: dict[str, int] = {}
            checkin_cand_decisions: dict[str, int] = {}
            checkin_cand_reasons: dict[str, dict[str, int]] = {}
            for r in cand_rows:
                dec = str(r["decision"])
                n_val = int(r["n"])
                rsn = _clean_text(r["reason"] or "unspecified", redact_fn, max_len=120) or "unspecified"
                cat = str(r["category"] or "").strip() or "unspecified"
                decisions[dec] = decisions.get(dec, 0) + n_val
                categories[cat] = categories.get(cat, 0) + n_val
                dec_reasons = reasons_by_decision.setdefault(dec, {})
                dec_reasons[rsn] = dec_reasons.get(rsn, 0) + n_val
                if dec == "rejected":
                    rejections[rsn] = rejections.get(rsn, 0) + n_val
                if cat == "outcome_checkin":
                    checkin_cand_decisions[dec] = checkin_cand_decisions.get(dec, 0) + n_val
                    ci_reasons = checkin_cand_reasons.setdefault(dec, {})
                    ci_reasons[rsn] = ci_reasons.get(rsn, 0) + n_val

            # Attach candidate metadata only to authorized followups.
            if fu_ids:
                ph = ",".join("?" for _ in fu_ids)
                for crow in conn.execute(
                    f"SELECT id, followup_id, semantic, category, trigger_kind, decision, reason, "
                    f"classifier, schedule_policy, next_eval_at, deadline, state_version, created_at, updated_at "
                    f"FROM candidate_cases WHERE scope = ? AND followup_id IN ({ph}) "
                    f"ORDER BY updated_at DESC",
                    (scope_id, *fu_ids),
                ):
                    fid_link = crow["followup_id"]
                    if fid_link and fid_link not in candidate_by_fu:
                        candidate_by_fu[fid_link] = {
                            "id": crow["id"],
                            "decision": crow["decision"],
                            "reason": crow["reason"],
                            "category": crow["category"],
                            "semantic": crow["semantic"],
                            "classifier": crow["classifier"],
                            "schedule_policy": crow["schedule_policy"],
                            "trigger_kind": crow["trigger_kind"],
                            "next_eval_at": to_athens_iso(crow["next_eval_at"]),
                            "deadline": to_athens_iso(crow["deadline"]),
                            "created_at": to_athens_iso(crow["created_at"]),
                            "updated_at": to_athens_iso(crow["updated_at"]),
                        }

            # Bounded recent candidate cases for Live Activity (safe metadata only, zero prose).
            for rcrow in conn.execute(
                "SELECT id, source_fact_id, decision, reason, category, trigger_kind, "
                "state_version, followup_id, created_at, updated_at "
                "FROM candidate_cases WHERE scope = ? "
                "ORDER BY updated_at DESC, id ASC LIMIT 100",
                (scope_id,),
            ):
                rc_fid = rcrow["followup_id"]
                rc_sfid = rcrow["source_fact_id"]
                recent_candidates.append({
                    "id": rcrow["id"],
                    "decision": rcrow["decision"],
                    "reason": _clean_text(rcrow["reason"], redact_fn, max_len=120),
                    "category": rcrow["category"] or "",
                    "trigger_kind": rcrow["trigger_kind"] or "",
                    "state_version": int(rcrow["state_version"] or 1),
                    "followup_id": rc_fid if (rc_fid and rc_fid in fu_id_set) else None,
                    "source_fact_id": rc_sfid if (rc_sfid and rc_sfid in auth_facts) else None,
                    "source_authorized": bool(rc_sfid and rc_sfid in auth_facts),
                    "created_at": to_athens_iso(rcrow["created_at"]),
                    "updated_at": to_athens_iso(rcrow["updated_at"]),
                })

            # Read kv entries strictly server-side; NEVER expose raw tokens, nonces, or hashes.
            live_status = dict(cfg["_live_status"](conn))
            auth_auto_sig = live_status.pop("_authoritative_auto_signature", None)
            effective_auto_sig = auth_auto_sig or auto_sig
            policy_unsupported = live_status.get("reason") == "bridge_policy_unsupported"
            m5_raw = conn.execute("SELECT v FROM kv WHERE k = ?", (cfg["_policy_kv_key"],)).fetchone()
            m5_state = _safe_json_obj(m5_raw["v"]) if m5_raw else None
            m5_active_grant = bool(
                not policy_unsupported
                and m5_state
                and cfg["channel"] == "telegram"
                and not m5_state.get("restore_hold")
                and m5_state.get("signature") == effective_auto_sig
                and 0 < int(m5_state.get("level") or 0) <= int(cfg["automatic_ceiling"])
            )
            auto_status = (
                "unknown" if policy_unsupported
                else ("unavailable" if m5_state is None
                      else ("restore_hold" if m5_state.get("restore_hold")
                            else ("enabled" if m5_active_grant else "disabled")))
            )

            candidate_diag = {
                "available": True,
                "detected": sum(decisions.values()),
                "decisions": decisions,
                "rejections": rejections,
                "reasons_by_decision": reasons_by_decision,
                "categories": categories,
                "automatic_status": auto_status,
                "automatic_level": int(m5_state.get("level") or 0) if m5_active_grant else 0,
                "automatic_ceiling": cfg["automatic_ceiling"],
                "processing_failures": int(m5_state.get("processing_failures") or 0) if m5_state is not None and "processing_failures" in m5_state else (0 if m5_state is not None else None),
                "last_page_size": int(m5_state["last_page_size"]) if m5_state is not None and isinstance(m5_state.get("last_page_size"), int) else None,
                "cursor": int(m5_state["cursor"]) if m5_state is not None and isinstance(m5_state.get("cursor"), int) else None,
                "sequence": int(m5_state["sequence"]) if m5_state is not None and isinstance(m5_state.get("sequence"), int) else None,
                "sweep_pending": bool(m5_state.get("sweep_pending")) if m5_state is not None and "sweep_pending" in m5_state else None,
                "restore_hold": bool(m5_state.get("restore_hold")) if m5_state is not None else False,
            }

            operational_mode = {
                **live_status,
                "plugin_enabled": cfg["plugin_enabled"],
                "channel": cfg["channel"],
                "language": cfg["language"],
                "cron_enabled": cfg["cron_enabled"],
                "live_delivery_enabled": cfg["live_delivery_enabled"],
                "continuous_delivery_enabled": cfg["continuous_delivery_enabled"],
                "show_notification_details": cfg["show_notification_details"],
                "show_notification_questions": cfg["show_notification_questions"],
                "automatic_status": auto_status,
                "automatic_level": candidate_diag["automatic_level"],
                "automatic_ceiling": cfg["automatic_ceiling"],
                "automatic_include_unscoped": cfg["automatic_include_unscoped"],
                "automatic_recheck_hours": cfg.get("automatic_recheck_hours") or {},
                "quiet_hours": cfg["quiet_hours"],
                "cooldown_minutes": cfg["cooldown_minutes"],
                "warnings": list(cfg["warnings"]),
            }

            m4_raw = conn.execute("SELECT v FROM kv WHERE k = ?", (cfg["_review_kv_key"],)).fetchone()
            m4_state = _safe_json_obj(m4_raw["v"]) if m4_raw else None
            if m4_state is not None:
                m4_items = m4_state.get("items") if isinstance(m4_state.get("items"), dict) else {}
                item_outcomes: dict[str, int] = {}
                for iv in m4_items.values():
                    if isinstance(iv, dict) and isinstance(iv.get("outcome"), str):
                        oc = iv["outcome"]
                        item_outcomes[oc] = item_outcomes.get(oc, 0) + 1
                review_telemetry = {
                    "available": True,
                    "wakeups": int(m4_state.get("wakeups") or 0),
                    "review_claims": int(m4_state.get("review_claims") or 0),
                    "evaluations": int(m4_state.get("evaluations") or 0),
                    "measured_calls": int(m4_state.get("measured_calls") or 0),
                    "total_tokens": int(m4_state.get("total_tokens") or 0),
                    "generation": int(m4_state.get("generation") or 0),
                    "batch_in_flight": bool(m4_state.get("batch")),
                    "autonomous_held_item_ticks": m4_state.get("autonomous_held_item_ticks") if "autonomous_held_item_ticks" in m4_state else None,
                    "autonomous_otherwise_eligible_item_ticks": m4_state.get("autonomous_otherwise_eligible_item_ticks") if "autonomous_otherwise_eligible_item_ticks" in m4_state else None,
                    "item_outcomes": item_outcomes,
                }
        else:
            operational_mode = {"available": False, "mode": "unknown", "reason": cfg.get("reason", "config_unavailable")}

        # Owner delivery reservation (omit reservation_token; intersect followup IDs with authorized set).
        res_row = conn.execute(
            "SELECT status, delivery_channel, followup_ids_json, reserved_at_utc, lease_until_utc, updated_at_utc "
            "FROM owner_delivery_reservations WHERE profile_id = ? AND owner_user_id = ?",
            (ctx.profile_id, ctx.user_id),
        ).fetchone()
        reservation = None
        if res_row is not None:
            raw_fids = _safe_json_list(res_row["followup_ids_json"])
            visible_fids = [fid for fid in raw_fids if isinstance(fid, str) and fid in fu_id_set]
            reservation = {
                "status": res_row["status"],
                "delivery_channel": res_row["delivery_channel"],
                "followup_ids": visible_fids,
                "hidden_followup_count": max(0, len(raw_fids) - len(visible_fids)),
                "reserved_at": to_athens_iso(res_row["reserved_at_utc"]),
                "lease_until": to_athens_iso(res_row["lease_until_utc"]),
                "updated_at": to_athens_iso(res_row["updated_at_utc"]),
            }

        # Sanitized cursor_meta (strip hash suffixes only? keep short safe key labels).
        cursors = []
        for crow in conn.execute("SELECT key, value, updated_at FROM cursor_meta ORDER BY key"):
            k = str(crow["key"])
            display_key = k.split(":", 1)[0] if ":" in k else k
            cursors.append({
                "key": display_key,
                "value": str(crow["value"]),
                "updated_at": to_athens_iso(crow["updated_at"]),
            })

        # Build sanitized followup objects with strict source-fact fail-closed redaction.
        status_counts: dict[str, int] = {}
        channel_counts: dict[str, int] = {}
        operational_buckets: dict[str, int] = {k: 0 for k in OPERATIONAL_BUCKETS}
        delivery_counters["actionable_scheduled"] = 0
        followups_out: list[dict[str, Any]] = []
        upcoming_actions: list[dict[str, Any]] = []
        source_redacted_count = 0

        for r in raw_fus:
            fid = r["id"]
            st = str(r.get("status") or "")
            app_ch = str(r.get("applicable_channel") or "").strip().lower()
            ch_bucket = app_ch or "channel-neutral"
            status_counts[st] = status_counts.get(st, 0) + 1
            channel_counts[ch_bucket] = channel_counts.get(ch_bucket, 0) + 1
            if st in OPEN_STATUSES and r.get("next_eval_at_utc"):
                delivery_counters["scheduled_open"] += 1

            raw_bf = r.get("bound_fact_id")
            src_fact = auth_facts.get(raw_bf) if raw_bf else None
            src_ok = src_fact is not None
            if not src_ok:
                source_redacted_count += 1
                source_state = "missing_or_unauthorized"
                title = None
                last_sent_summary = ""
                bound_fact_id = None
                root_fact_id = None
                bound_slot_key = ""
                bound_entity = ""
                bound_attribute = ""
                src_eff_status = None
                src_cur_rev = None
                src_sup_by = None
                last_sent_fact_id = None
                dep_fact_id = None
            else:
                eff = src_fact.get("effective_status")
                cur_rev = src_fact.get("revision")
                sha_match = _sha256_text(src_fact.get("content") or "") == str(r.get("bound_content_sha256") or "")
                if eff == "active":
                    source_state = "bound_current" if (cur_rev == r.get("bound_revision") and sha_match) else "revision_changed"
                else:
                    source_state = str(eff or "unavailable")
                title = _clean_text(r.get("title"), redact_fn, max_len=240)
                bound_fact_id = raw_bf
                raw_root = r.get("root_fact_id")
                root_fact_id = raw_root if (raw_root and raw_root in auth_facts) else None
                bound_slot_key = _clean_text(r.get("bound_slot_key"), redact_fn, max_len=120)
                bound_entity = _clean_text(r.get("bound_entity"), redact_fn, max_len=120)
                bound_attribute = _clean_text(r.get("bound_attribute"), redact_fn, max_len=120)
                src_eff_status = eff
                src_cur_rev = cur_rev
                raw_sup = src_fact.get("superseded_by")
                src_sup_by = raw_sup if (raw_sup and raw_sup in auth_facts) else None
                raw_lsf = r.get("last_sent_fact_id")
                last_sent_fact_id = raw_lsf if (raw_lsf and raw_lsf in auth_facts) else None
                last_sent_summary = _clean_text(r.get("last_sent_summary"), redact_fn, max_len=200) if last_sent_fact_id else ""
                raw_df = r.get("dependency_fact_id")
                dep_fact_id = raw_df if (raw_df and raw_df in auth_facts) else None

            # Strip recipient and bridge_m5_grant unconditionally.
            cond = _safe_json_obj(r.get("condition_json"))
            binding_rule = cond.get("binding") if isinstance(cond.get("binding"), dict) else None
            safe_cond = {
                "category": cond.get("category") if isinstance(cond.get("category"), str) else None,
                "bridge_m4_review": cond.get("bridge_m4_review") is True,
                "bridge_m4_enrollment": cond.get("bridge_m4_enrollment") if isinstance(cond.get("bridge_m4_enrollment"), (str, bool, int)) else None,
                "event_policy_expiry": (
                    _parse_aware_utc_dt(cond.get("event_policy_expiry")).astimezone(athens_tz()).isoformat()
                    if _parse_aware_utc_dt(cond.get("event_policy_expiry")) is not None
                    else None
                ),
                "binding_field_path": str(binding_rule.get("field_path")) if binding_rule and isinstance(binding_rule.get("field_path"), str) else None,
                "has_dependency_rule": isinstance(cond.get("dependency"), dict) or bool(r.get("dependency_followup_id") or r.get("dependency_fact_id")),
            }

            fu_attempts = attempts_by_fu.get(fid, [])
            if fu_attempts:
                latest_delivery_state = fu_attempts[0]["delivery_state"]
            elif st == "uncertain_sent":
                latest_delivery_state = "uncertain_unconfirmed"
            elif st in OPEN_STATUSES and r.get("next_eval_at_utc"):
                latest_delivery_state = "scheduled"
            else:
                latest_delivery_state = "none"

            next_eval_dt = parse_instant(r.get("next_eval_at_utc"))
            is_due = bool(st in OPEN_STATUSES and next_eval_dt is not None and next_eval_dt <= now_dt)
            lease_until_dt = parse_instant(r.get("lease_until_utc"))
            has_active_lease = bool(r.get("lease_owner") and lease_until_dt is not None and lease_until_dt > now_dt)
            has_restore_hold = fid in restore_pending_ids
            raw_dep_fu = r.get("dependency_followup_id")
            dep_fu_id = raw_dep_fu if (raw_dep_fu and raw_dep_fu in fu_id_set) else None

            last_sent_msg_id = r.get("last_sent_msg_id")
            safe_last_msg_id = last_sent_msg_id if _is_valid_message_id(last_sent_msg_id, contains_secret_fn) else None
            sends_count_val = int(r.get("sends_count") or 0)
            max_sends_val = int(r.get("max_sends") or 0)
            has_uncertain_attempt = fid in uncertain_attempt_fu_ids
            bound_vu_dt = parse_instant(r.get("bound_valid_until_utc"))
            validity_expired = bool(bound_vu_dt is not None and bound_vu_dt <= now_dt)
            bound_vf_dt = parse_instant(r.get("bound_valid_from_utc"))
            future_valid = bool(bound_vf_dt is not None and bound_vf_dt > now_dt)
            send_on_deadline = (
                str(r.get("trigger_kind") or "") == "deadline_no_reply"
                and bool(cond.get("send_on_deadline_passed"))
            )
            deadline_dt = parse_instant(r.get("deadline_utc"))
            deadline_expired = bool(deadline_dt is not None and deadline_dt <= now_dt and not send_on_deadline)
            raw_policy_exp = cond.get("event_policy_expiry")
            policy_expiry_dt = _parse_aware_utc_dt(raw_policy_exp) if raw_policy_exp is not None else None
            policy_expired = bool(raw_policy_exp is not None and (policy_expiry_dt is None or policy_expiry_dt <= now_dt))
            # Match SendGate unified lifetime delivery accounting (fails closed on incomplete lineage).
            lifetime_acct = _lifetime_delivery_account_ro(conn, r)
            budget_exhausted = bool(
                lifetime_acct["exhausted"]
                or (max_sends_val > 0 and sends_count_val >= max_sends_val)
            )
            op_bucket = _classify_operational_bucket(
                st,
                sends_count_val,
                max_sends_val,
                has_restore_hold=has_restore_hold,
                has_uncertain_attempt=has_uncertain_attempt,
                validity_expired=validity_expired,
                deadline_expired=deadline_expired,
                policy_expired=policy_expired,
                future_valid=future_valid,
                budget_exhausted=budget_exhausted,
            )
            pending_expiry_reconcile = bool(st in OPEN_STATUSES and op_bucket == "expired_or_archived")
            operational_buckets[op_bucket] = operational_buckets.get(op_bucket, 0) + 1
            if op_bucket == "actionable_scheduled" and r.get("next_eval_at_utc"):
                delivery_counters["actionable_scheduled"] += 1

            cand_meta = candidate_by_fu.get(fid)
            raw_category = (cand_meta.get("category") if cand_meta else None) or safe_cond.get("category") or ""
            fu_category = _clean_text(raw_category, redact_fn, max_len=64)
            is_outcome_checkin = (fu_category == "outcome_checkin")
            scheduling_reason = None
            if cand_meta:
                if cand_meta.get("schedule_policy"):
                    scheduling_reason = _clean_text(cand_meta["schedule_policy"], redact_fn, max_len=120) or None
                elif cand_meta.get("decision") in {"eligible", "enrolled"} and cand_meta.get("reason"):
                    scheduling_reason = _clean_text(cand_meta["reason"], redact_fn, max_len=120) or None
            hold_reason = None
            if has_restore_hold:
                hold_reason = "restore_divergence"
            elif cand_meta and cand_meta.get("decision") in {"proposed", "rejected", "stale"} and cand_meta.get("reason"):
                hold_reason = _clean_text(cand_meta["reason"], redact_fn, max_len=120) or None
            elif fid in latest_hold_reason_by_fu and st in {"blocked", "needs_recheck", "needs_rebind_review", "uncertain_sent"}:
                hold_reason = latest_hold_reason_by_fu[fid]
            close_reason_clean = _clean_text(r.get("close_reason"), redact_fn, max_len=120)
            expiry_reason = None
            if st == "expired" and close_reason_clean:
                expiry_reason = close_reason_clean
            elif close_reason_clean and any(tok in close_reason_clean.lower() for tok in ("expir", "stale", "deadline")):
                expiry_reason = close_reason_clean
            elif fid in latest_expiry_reason_by_fu and (st in {"expired", "cancelled"} or pending_expiry_reconcile):
                expiry_reason = latest_expiry_reason_by_fu[fid]

            fu_obj = {
                "id": fid,
                "visibility": r["visibility"],
                "applicable_channel": app_ch,
                "origin_channel": r.get("origin_channel") or "",
                "delivery_channel": r.get("delivery_channel") or "",
                "status": st,
                "category": fu_category,
                "is_outcome_checkin": is_outcome_checkin,
                "scheduling_reason": scheduling_reason,
                "hold_reason": hold_reason,
                "expiry_reason": expiry_reason,
                "operational_bucket": op_bucket,
                "budget_exhausted": budget_exhausted,
                "lifetime_sends_used": lifetime_acct["total_used"],
                "lifetime_committed_sends": lifetime_acct["committed_sends"],
                "lifetime_reserved_attempts": lifetime_acct["reserved_attempts"],
                "lifetime_lineage_complete": lifetime_acct["lineage_complete"],
                "policy_expired": policy_expired,
                "deadline_expired": deadline_expired,
                "validity_expired": validity_expired,
                "future_valid": future_valid,
                "has_uncertain_attempt": has_uncertain_attempt,
                "pending_expiry_reconcile": pending_expiry_reconcile,
                "is_open": st in OPEN_STATUSES,
                "close_reason": close_reason_clean,
                "closed_from_channel": r.get("closed_from_channel") or "",
                "title": title,
                "title_redacted": not src_ok,
                "trigger_kind": r.get("trigger_kind") or "",
                "timezone": r.get("timezone") or "Europe/Athens",
                "next_eval_at": to_athens_iso(r.get("next_eval_at_utc")),
                "deadline": to_athens_iso(r.get("deadline_utc")),
                "is_due": is_due,
                "sends_count": int(r.get("sends_count") or 0),
                "max_sends": int(r.get("max_sends") or 0),
                "backoff_step": int(r.get("backoff_step") or 0),
                "last_sent_at": to_athens_iso(r.get("last_sent_at_utc")),
                "last_sent_msg_id": safe_last_msg_id,
                "last_sent_fact_id": last_sent_fact_id,
                "last_sent_revision": r.get("last_sent_revision"),
                "last_sent_summary": last_sent_summary,
                "latest_delivery_state": latest_delivery_state,
                "attempt_count": len(fu_attempts),
                "receipt_evidence_count": len(evidence_by_fu.get(fid, [])),
                "has_active_lease": has_active_lease,
                "lease_until": to_athens_iso(r.get("lease_until_utc")) if has_active_lease else None,
                "lease_generation": int(r.get("lease_generation") or 0),
                "has_restore_hold": has_restore_hold,
                "state_version": int(r.get("state_version") or 1),
                "source_authorized": src_ok,
                "source_fact_accessible": src_ok,
                "source_state": source_state,
                "bound_fact_id": bound_fact_id,
                "bound_revision": r.get("bound_revision"),
                "bound_slot_key": bound_slot_key,
                "bound_entity": bound_entity,
                "bound_attribute": bound_attribute,
                "bound_valid_from": to_athens_iso(r.get("bound_valid_from_utc")),
                "bound_valid_until": to_athens_iso(r.get("bound_valid_until_utc")),
                "source_fact_effective_status": src_eff_status,
                "source_fact_current_revision": src_cur_rev,
                "source_superseded_by": src_sup_by,
                "root_fact_id": root_fact_id,
                "dependency_followup_id": dep_fu_id,
                "dependency_fact_id": dep_fact_id,
                "condition": safe_cond,
                "fact_links": links_by_fu.get(fid, []),
                "candidate": cand_meta,
                "created_at": to_athens_iso(r.get("created_at_utc")),
                "updated_at": to_athens_iso(r.get("updated_at_utc")),
            }
            followups_out.append(fu_obj)
            if op_bucket == "actionable_scheduled" and fu_obj["next_eval_at"]:
                upcoming_actions.append({
                    "followup_id": fid,
                    "title": title,
                    "title_redacted": not src_ok,
                    "status": st,
                    "category": fu_category,
                    "is_outcome_checkin": is_outcome_checkin,
                    "operational_bucket": op_bucket,
                    "applicable_channel": app_ch,
                    "trigger_kind": fu_obj["trigger_kind"],
                    "delivery_channel": fu_obj["delivery_channel"],
                    "next_eval_at": fu_obj["next_eval_at"],
                    "deadline": fu_obj["deadline"],
                    "is_due": is_due,
                    "sends_count": fu_obj["sends_count"],
                    "max_sends": fu_obj["max_sends"],
                    "latest_delivery_state": latest_delivery_state,
                    "source_authorized": src_ok,
                })

        upcoming_actions.sort(key=lambda item: (item["next_eval_at"] or "", item["followup_id"]))

        hold_reasons = {
            "blocked": status_counts.get("blocked", 0),
            "needs_recheck": status_counts.get("needs_recheck", 0),
            "needs_rebind_review": status_counts.get("needs_rebind_review", 0),
            "uncertain_sent": status_counts.get("uncertain_sent", 0),
            "restore_divergence": len(restore_pending_ids),
            "reservation_quarantined": 1 if (reservation and reservation["status"] == "quarantined") else 0,
            "source_redacted": source_redacted_count,
            "events": hold_event_counts,
        }

        checkin_fus = [f for f in followups_out if f.get("is_outcome_checkin")]
        checkin_buckets: dict[str, int] = {}
        checkin_statuses: dict[str, int] = {}
        checkin_delivery: dict[str, int] = {}
        for cf in checkin_fus:
            cb = cf["operational_bucket"]
            checkin_buckets[cb] = checkin_buckets.get(cb, 0) + 1
            cs = cf["status"]
            checkin_statuses[cs] = checkin_statuses.get(cs, 0) + 1
            cd = cf["latest_delivery_state"]
            checkin_delivery[cd] = checkin_delivery.get(cd, 0) + 1
        recheck_hours_cfg = cfg.get("automatic_recheck_hours") if cfg.get("available") else None
        checkin_policy_hours = (
            recheck_hours_cfg.get("outcome_checkin")
            if isinstance(recheck_hours_cfg, dict) and "outcome_checkin" in recheck_hours_cfg
            else None
        )
        outcome_checkin_summary = {
            "available": True,
            "policy_recheck_hours": checkin_policy_hours,
            "followup_count": len(checkin_fus),
            "statuses": checkin_statuses,
            "operational_buckets": checkin_buckets,
            "delivery_states": checkin_delivery,
            "candidate_decisions": checkin_cand_decisions if cfg.get("available") else None,
            "candidate_reasons_by_decision": checkin_cand_reasons if cfg.get("available") else None,
            "note": (
                "Διακρίνονται επιβεβαιωμένη αποστολή (receipt), απόπειρα χωρίς επιβεβαίωση, αβέβαιη αποστολή και μη διαθέσιμη τηλεμετρία υποψηφίων. "
                "Δεν ανακατασκευάζονται ελλείποντα συμβάντα."
            ),
        }

        scope_desc = (
            f"Owner-wide • {', '.join(norm_vchs)}"
            if norm_vchs is not None
            else "Local linked owner • channel-neutral only"
        )
        return {
            "status": "ok",
            "schema": SUPPORTED_BRIDGE_SCHEMA,
            "display_timezone": "Europe/Athens",
            "scope": scope_desc,
            "verified_channels": list(norm_vchs) if norm_vchs is not None else [],
            "as_of": now_athens,
            "independent_snapshot": True,
            "db_health": {
                "quick_check": quick_check,
                "size_bytes": db_path.stat().st_size,
                "wal_present": Path(str(db_path) + "-wal").is_file(),
                "file_mtime": to_athens_iso(datetime.fromtimestamp(db_path.stat().st_mtime, tz=timezone.utc).isoformat()),
            },
            "operational_mode": operational_mode,
            "cron": cron,
            "statuses": status_counts,
            "operational_buckets": operational_buckets,
            "channels": channel_counts,
            "followups": followups_out,
            "upcoming_actions": upcoming_actions,
            "attempts": attempts_out,
            "receipt_evidence": evidence_out,
            "events": events_out,
            "recent_candidates": recent_candidates,
            "reservation": reservation,
            "delivery_counters": delivery_counters,
            "reconciliation_outcomes": reconciliation_outcomes,
            "hold_reasons": hold_reasons,
            "candidate_diagnostics": candidate_diag,
            "outcome_checkin_summary": outcome_checkin_summary,
            "review_telemetry": review_telemetry,
            "cursors": cursors,
            "truncated": followups_truncated,
            "attempts_truncated": attempts_truncated,
            "events_truncated": events_truncated,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }
    except Exception:
        return {
            "status": "unavailable",
            "reason": "bridge_read_error",
            "display_timezone": "Europe/Athens",
            "as_of": now_athens,
            "cron": cron,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }
    finally:
        if conn is not None:
            conn.close()


def safe_check_summary(bridge_snap: dict[str, Any]) -> dict[str, Any]:
    """Return aggregate-only Bridge summary safe for CLI --check output (no titles/content/secrets)."""
    if bridge_snap.get("status") != "ok":
        return {
            "status": bridge_snap.get("status"),
            "reason": bridge_snap.get("reason"),
            "duration_ms": bridge_snap.get("duration_ms"),
        }
    op = bridge_snap.get("operational_mode") or {}
    cron = bridge_snap.get("cron") or {}
    cand = bridge_snap.get("candidate_diagnostics") or {}
    return {
        "status": "ok",
        "schema": bridge_snap.get("schema"),
        "quick_check": (bridge_snap.get("db_health") or {}).get("quick_check"),
        "mode": op.get("mode") if op.get("available") else "unavailable",
        "continuous": op.get("continuous") if op.get("available") else None,
        "cron_status": cron.get("last_status") if cron.get("available") else "unavailable",
        "verified_channels": bridge_snap.get("verified_channels") or [],
        "statuses": bridge_snap.get("statuses"),
        "operational_buckets": bridge_snap.get("operational_buckets") or {},
        "channels": bridge_snap.get("channels") or {},
        "delivery_counters": bridge_snap.get("delivery_counters"),
        "candidates_detected": cand.get("detected") if cand.get("available") else None,
        "outcome_checkin_followups": (bridge_snap.get("outcome_checkin_summary") or {}).get("followup_count"),
        "recent_candidates_count": len(bridge_snap.get("recent_candidates") or []),
        "source_redacted": (bridge_snap.get("hold_reasons") or {}).get("source_redacted"),
        "duration_ms": bridge_snap.get("duration_ms"),
    }
