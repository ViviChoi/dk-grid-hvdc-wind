"""Hardened Energi Data Service bulk client with single-source security guards and atomic caching."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import requests

from dk_grid import config as _config

ALLOWED_EDS_HOSTS: frozenset[str] = frozenset({"api.energidataservice.dk"})
MAX_RETRY_AFTER_SECONDS: int = 360
DATASET_NAME_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]+")
ASCII_DIGITS_RE: re.Pattern[str] = re.compile(r"[0-9]+")
ISO_DATE_RE: re.Pattern[str] = re.compile(r"\d{4}-\d{2}-\d{2}")
COLUMN_NAME_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9_]+")
DEFAULT_MAX_RECORDS: int = 200_000
DEFAULT_MAX_PAGES: int = 40


def validate_eds_base_url(
    base_url: str,
    allowed_hosts: frozenset[str] = ALLOWED_EDS_HOSTS,
) -> str:
    """Validate Energi Data Service base URL against strict HTTPS + closed host allowlist."""
    if not allowed_hosts or not set(allowed_hosts).issubset(ALLOWED_EDS_HOSTS):
        raise ValueError(
            f"allowed_hosts must be a non-empty subset of {sorted(ALLOWED_EDS_HOSTS)}, got {sorted(allowed_hosts)}"
        )
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("EDS base_url must be a non-empty string")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in base_url):
        raise ValueError("Control characters in base_url are disallowed")
    parsed = urlparse(base_url.strip())
    if parsed.scheme != "https":
        raise ValueError(f"Disallowed URL scheme {parsed.scheme!r}; only https is permitted")
    if "@" in parsed.netloc or parsed.username or parsed.password:
        raise ValueError("Embedded credentials or '@' in base_url are disallowed")
    if parsed.hostname not in allowed_hosts:
        raise ValueError(f"Disallowed host {parsed.hostname!r}; expected one of {sorted(allowed_hosts)}")
    if parsed.port not in (None, 443):
        raise ValueError(f"Disallowed port {parsed.port!r}; only 443 is permitted")
    if parsed.params or parsed.query or parsed.fragment:
        raise ValueError("params, query, and fragment are disallowed in base_url")
    if parsed.path not in ("", "/"):
        raise ValueError(f"Unexpected path {parsed.path!r} in base_url")
    return f"https://{parsed.hostname}"


def validate_dataset_name(dataset_name: str) -> str:
    """Validate EDS dataset identifier strictly against ``[A-Za-z0-9_-]+``."""
    if not isinstance(dataset_name, str) or not DATASET_NAME_RE.fullmatch(dataset_name):
        raise ValueError(f"Invalid EDS dataset name: {dataset_name!r}")
    return dataset_name


def validate_api_path(path: str) -> str:
    """Reject protocol-relative, traversal, backslash, and control-character API paths."""
    if (
        not isinstance(path, str)
        or not path.startswith("/")
        or path.startswith("//")
        or "\\" in path
        or "://" in path
        or ".." in path
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
    ):
        raise ValueError(f"Unsafe EDS API path: {path!r}")
    return path


def _validate_iso_date(value: str, label: str) -> str:
    if not isinstance(value, str) or not ISO_DATE_RE.fullmatch(value):
        raise ValueError(f"Invalid {label} date (expected YYYY-MM-DD): {value!r}")
    # Confirm calendar validity (reject e.g. 2025-02-30).
    datetime.strptime(value, "%Y-%m-%d")
    return value


def parse_retry_after(
    header_value: str | None,
    max_seconds: int = MAX_RETRY_AFTER_SECONDS,
) -> int:
    """Parse HTTP ``Retry-After`` using ASCII-only digits or ASCII HTTP-date, capped at ``max_seconds``."""
    if header_value is None:
        return 0
    raw = str(header_value).strip()
    if not raw:
        return 0
    if not raw.isascii():
        raise ValueError(f"Non-ASCII Retry-After header rejected: {raw!r}")
    if ASCII_DIGITS_RE.fullmatch(raw):
        if len(raw) > 10:
            raise ValueError(f"Retry-After digit header too long ({len(raw)} chars)")
        seconds = int(raw)
        if seconds > max_seconds:
            raise RuntimeError(
                f"Server demanded Retry-After={seconds}s exceeding safety cap {max_seconds}s"
            )
        return seconds
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Malformed Retry-After header: {raw!r}") from exc
    if dt is None:
        raise ValueError(f"Malformed Retry-After header: {raw!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = math.ceil((dt - datetime.now(timezone.utc)).total_seconds())
    seconds = max(0, delta)
    if seconds > max_seconds:
        raise RuntimeError(
            f"Server demanded Retry-After={seconds}s (HTTP-date) exceeding safety cap {max_seconds}s"
        )
    return seconds


def resolve_allowed_hosts(eds_cfg: dict[str, Any]) -> frozenset[str]:
    """Fail-closed validation of ``eds.allowed_hosts`` against ``ALLOWED_EDS_HOSTS``."""
    raw_hosts = eds_cfg.get("allowed_hosts")
    if raw_hosts is None:
        return ALLOWED_EDS_HOSTS
    if not isinstance(raw_hosts, (list, tuple, set, frozenset)) or not raw_hosts:
        raise ValueError("eds.allowed_hosts must be a non-empty collection of hostnames")
    if not all(isinstance(h, str) and h.strip() for h in raw_hosts):
        raise ValueError("eds.allowed_hosts entries must be non-empty strings")
    allowed = frozenset(h.strip() for h in raw_hosts)
    if not allowed.issubset(ALLOWED_EDS_HOSTS):
        raise ValueError(
            f"eds.allowed_hosts cannot expand beyond {sorted(ALLOWED_EDS_HOSTS)}: {sorted(allowed)}"
        )
    return allowed


def _canonical_records_df(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Build DataFrame with deterministic deduplication and sorting."""
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    for key_cols in (("HourUTC", "PriceArea"), ("TimeUTC", "PriceArea")):
        if all(col in df.columns for col in key_cols):
            df = (
                df.drop_duplicates(subset=list(key_cols), keep="last")
                .sort_values(list(key_cols), kind="mergesort")
                .reset_index(drop=True)
            )
            return df
    sort_cols = sorted(df.columns)
    try:
        df = df.drop_duplicates().sort_values(sort_cols, kind="mergesort").reset_index(drop=True)
    except TypeError:
        df = df.reset_index(drop=True)
    return df


def atomic_write_parquet(
    df: pd.DataFrame,
    target: Path,
    allowed_dir: Path,
    compression: str = "snappy",
) -> int:
    """Atomically write a Parquet file strictly inside ``allowed_dir`` and ``REPO_ROOT``."""
    safe_dir = _config.resolve_within_repo(allowed_dir)
    safe_dir.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink parquet target: {target.name}")
    resolved = target.resolve()
    if not resolved.is_relative_to(safe_dir):
        raise ValueError(f"Refusing atomic write outside {safe_dir.name}: {target.name}")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=safe_dir,
            prefix=f".{target.stem}_",
            suffix=".parquet.tmp",
            delete=False,
        ) as tmp_fh:
            tmp_path = Path(tmp_fh.name)
        df.to_parquet(tmp_path, index=False, compression=compression)
        os.replace(tmp_path, resolved)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return int(resolved.stat().st_size)


def _validate_columns(columns: list[str] | None) -> list[str] | None:
    if columns is None:
        return None
    if not isinstance(columns, (list, tuple)):
        raise ValueError(f"columns must be a list/tuple of names or None, got {type(columns).__name__}")
    validated: list[str] = []
    for col in columns:
        if not isinstance(col, str) or not COLUMN_NAME_RE.fullmatch(col):
            raise ValueError(f"Invalid column name: {col!r}")
        validated.append(col)
    return validated


class EDSClient:
    """Hardened bulk-fetch Energi Data Service client with atomic Parquet caching."""

    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        cache_dir: str | Path | None = None,
        session: requests.Session | None = None,
        max_records: int | None = None,
        max_pages: int | None = None,
        max_retries: int = 1,
    ) -> None:
        config = cfg or _config.load_config()
        eds = config["eds"]
        allowed = resolve_allowed_hosts(eds)
        self.base_url = validate_eds_base_url(eds["base_url"], allowed_hosts=allowed)

        t_connect = float(eds["timeout_connect_seconds"])
        t_read = float(eds["timeout_read_seconds"])
        if not (math.isfinite(t_connect) and t_connect > 0 and math.isfinite(t_read) and t_read > 0):
            raise ValueError(f"Timeouts must be positive finite numbers, got ({t_connect}, {t_read})")
        self.timeout: tuple[float, float] = (t_connect, t_read)

        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError(f"max_retries must be a non-negative integer, got {max_retries!r}")
        self.max_retries = max_retries

        raw_cap = int(eds["max_retry_after_seconds"])
        if raw_cap < 0:
            raise ValueError(f"max_retry_after_seconds must be >= 0, got {raw_cap}")
        self.max_retry_after = min(raw_cap, MAX_RETRY_AFTER_SECONDS)
        self.min_interval = max(float(eds["min_interval_seconds"]), 1.1)

        eff_max_records = int(
            max_records if max_records is not None else eds.get("max_records_per_dataset", DEFAULT_MAX_RECORDS)
        )
        eff_max_pages = int(max_pages if max_pages is not None else eds.get("max_pages", DEFAULT_MAX_PAGES))
        if eff_max_records <= 0 or eff_max_pages <= 0:
            raise ValueError(f"Pagination caps must be positive: max_records={eff_max_records}, max_pages={eff_max_pages}")
        self.max_records = eff_max_records
        self.max_pages = eff_max_pages

        target_cache = cache_dir if cache_dir is not None else (_config.REPO_ROOT / "data" / "raw")
        self.cache_dir: Path = _config.resolve_within_repo(target_cache)

        self._owns_session = session is None
        self.session = session if session is not None else requests.Session()
        if self._owns_session:
            self.session.headers.update({"User-Agent": "dk-grid-benchmark/0.1 (research; bulk-cache)"})
        self._last_request_ts = 0.0
        self.http_calls = 0
        self.cache_hits = 0

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def __enter__(self) -> EDSClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _pace(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)

    def _cache_path(
        self,
        dataset_name: str,
        start: str,
        end: str,
        filter_dict: dict[str, Any] | None = None,
        columns: list[str] | None = None,
    ) -> Path:
        safe_name = validate_dataset_name(dataset_name)
        safe_start = _validate_iso_date(start, "start")
        safe_end = _validate_iso_date(end, "end")
        if safe_end < safe_start:
            raise ValueError(f"end date {safe_end} precedes start date {safe_start}")
        if filter_dict is not None and not isinstance(filter_dict, dict):
            raise ValueError(f"filter_dict must be a dict or None, got {type(filter_dict).__name__}")
        validated_cols = _validate_columns(columns)
        norm_cols = sorted(set(validated_cols)) if validated_cols else None

        # Keep legacy filter-only hash when columns is None/empty so existing raw caches stay warm.
        if norm_cols is not None:
            key_payload = json.dumps(
                {"columns": norm_cols, "filter": filter_dict},
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            key_hash8 = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()[:8]
            filename = f"{safe_name}_{safe_start}_{safe_end}_{key_hash8}.parquet"
        elif filter_dict is not None:
            filter_json = json.dumps(filter_dict, sort_keys=True, separators=(",", ":"), allow_nan=False)
            filter_hash8 = hashlib.sha256(filter_json.encode("utf-8")).hexdigest()[:8]
            filename = f"{safe_name}_{safe_start}_{safe_end}_{filter_hash8}.parquet"
        else:
            filename = f"{safe_name}_{safe_start}_{safe_end}.parquet"
        candidate_raw = self.cache_dir / filename
        if candidate_raw.is_symlink():
            raise ValueError(f"Refusing symlink cache target: {filename}")
        candidate = candidate_raw.resolve()
        if not candidate.is_relative_to(self.cache_dir):
            raise ValueError(f"Cache path escapes cache_dir: {filename}")
        return candidate

    def _get_json_page(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        safe_path = validate_api_path(path)
        url = f"{self.base_url}{safe_path}"
        for attempt in range(self.max_retries + 1):
            self._pace()
            self._last_request_ts = time.monotonic()
            self.http_calls += 1
            resp = self.session.get(
                url,
                params=params,
                timeout=self.timeout,
                allow_redirects=False,
            )
            if 300 <= resp.status_code < 400:
                raise RuntimeError(
                    f"Redirect HTTP {resp.status_code} refused for {safe_path} "
                    f"(location={resp.headers.get('Location')!r})"
                )
            if resp.status_code in (429, 503):
                wait_s = parse_retry_after(resp.headers.get("Retry-After"), self.max_retry_after)
                if attempt < self.max_retries:
                    time.sleep(max(wait_s, 2))
                    continue
                raise RuntimeError(
                    f"EDS HTTP {resp.status_code} persisted for {safe_path} after waiting {wait_s}s"
                )
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise RuntimeError(f"Unexpected JSON root type {type(payload).__name__} from {safe_path}")
            return payload
        raise RuntimeError(f"Exhausted retries for {safe_path}")

    def _atomic_write_parquet(self, df: pd.DataFrame, target: Path) -> None:
        atomic_write_parquet(df, target, allowed_dir=self.cache_dir, compression="snappy")

    def fetch_dataset(
        self,
        dataset_name: str,
        start: str,
        end: str,
        filter_dict: dict[str, Any] | None = None,
        columns: list[str] | None = None,
        use_cache: bool = True,
        refresh: bool = False,
    ) -> pd.DataFrame:
        """Fetch one dataset (single ``limit=0`` bulk call by default) with bounded pagination and atomic cache."""
        safe_name = validate_dataset_name(dataset_name)
        safe_start = _validate_iso_date(start, "start")
        safe_end = _validate_iso_date(end, "end")
        validated_cols = _validate_columns(columns)
        cache_path = self._cache_path(
            safe_name, safe_start, safe_end, filter_dict=filter_dict, columns=validated_cols
        )

        if use_cache and not refresh and cache_path.exists():
            self.cache_hits += 1
            return pd.read_parquet(cache_path)

        params: dict[str, Any] = {"start": safe_start, "end": safe_end, "limit": 0}
        if filter_dict is not None:
            params["filter"] = json.dumps(
                filter_dict, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        if validated_cols:
            params["columns"] = ",".join(validated_cols)

        payload = self._get_json_page(f"/dataset/{safe_name}", params=params)
        records = payload.get("records")
        if not isinstance(records, list):
            raise RuntimeError(f"{safe_name}: expected 'records' list in response payload")
        total = payload.get("total")
        if total is not None:
            if isinstance(total, bool) or not isinstance(total, int) or total < 0:
                raise RuntimeError(f"{safe_name}: invalid 'total' value {total!r}")
            if total > self.max_records:
                raise RuntimeError(
                    f"{safe_name}: total={total} exceeds MAX_RECORDS={self.max_records}"
                )

        all_records: list[dict[str, Any]] = list(records)
        if len(all_records) > self.max_records:
            raise RuntimeError(
                f"{safe_name}: returned {len(all_records)} records exceeding MAX_RECORDS={self.max_records}"
            )

        page_size = len(records)
        page = 1
        while total is not None and len(all_records) < total:
            if page_size == 0:
                raise RuntimeError(
                    f"{safe_name}: premature empty page at {len(all_records)}/{total} records"
                )
            page += 1
            if page > self.max_pages:
                raise RuntimeError(
                    f"{safe_name}: pagination exceeded MAX_PAGES={self.max_pages} "
                    f"({len(all_records)}/{total} records fetched)"
                )
            next_params = dict(params)
            next_params["offset"] = len(all_records)
            next_params["limit"] = page_size
            next_payload = self._get_json_page(f"/dataset/{safe_name}", params=next_params)
            next_records = next_payload.get("records")
            if not isinstance(next_records, list) or not next_records:
                raise RuntimeError(
                    f"{safe_name}: incomplete pagination at offset {len(all_records)}/{total}"
                )
            all_records.extend(next_records)
            if len(all_records) > self.max_records:
                raise RuntimeError(
                    f"{safe_name}: fetched {len(all_records)} records exceeding MAX_RECORDS={self.max_records}"
                )

        df = _canonical_records_df(all_records)
        if use_cache:
            self._atomic_write_parquet(df, cache_path)
        return df
