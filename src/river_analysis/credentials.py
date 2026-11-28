# -*- coding: utf-8 -*-
"""
river_analysis.credentials
==========================

Unified, secret-safe credential configuration and provider validation for
satellite data acquisition (Copernicus CDSE, USGS EarthExplorer M2M,
Microsoft Planetary Computer, and Google Earth Engine).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

_SECRET_MASK = "***REDACTED***"


def _default_user_creds_path() -> str:
    return str(Path.home() / ".config" / "river_analysis" / "api_credentials.json")


def _normalize_creds_dict(raw: Dict[str, Any]) -> Dict[str, str]:
    """Extracts flat canonical credential keys from either flat or nested JSON structures."""
    cdse_json = raw.get("copernicus_cdse") or raw.get("cdse") or {}
    usgs_json = raw.get("usgs_m2m") or raw.get("usgs") or {}
    pc_json = raw.get("planetary_computer") or raw.get("pc") or {}
    gee_json = raw.get("gee") or raw.get("google_earth_engine") or {}
    pairs = {
        "cdse_client_id": _first_non_empty(raw.get("cdse_client_id"), cdse_json.get("client_id")),
        "cdse_client_secret": _first_non_empty(raw.get("cdse_client_secret"), cdse_json.get("client_secret")),
        "cdse_username": _first_non_empty(raw.get("cdse_username"), cdse_json.get("username")),
        "cdse_password": _first_non_empty(raw.get("cdse_password"), cdse_json.get("password")),
        "usgs_username": _first_non_empty(raw.get("usgs_username"), usgs_json.get("username")),
        "usgs_token": _first_non_empty(
            raw.get("usgs_token"), raw.get("usgs_app_token"), raw.get("usgs_application_token"),
            usgs_json.get("application_token"), usgs_json.get("token"), usgs_json.get("app_token"),
        ),
        "usgs_password": _first_non_empty(raw.get("usgs_password"), usgs_json.get("password")),
        "pc_subscription_key": _first_non_empty(
            raw.get("pc_subscription_key"), pc_json.get("subscription_key"), pc_json.get("key")
        ),
        "gee_project": _first_non_empty(raw.get("gee_project"), gee_json.get("project")),
        "gee_service_account": _first_non_empty(raw.get("gee_service_account"), gee_json.get("service_account")),
        "gee_key_file": _first_non_empty(raw.get("gee_key_file"), gee_json.get("key_file")),
    }
    return {k: v for k, v in pairs.items() if v}


def _clean_str(val: Optional[Any]) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _first_non_empty(*candidates: Optional[Any]) -> str:
    for c in candidates:
        s = _clean_str(c)
        if s:
            return s
    return ""


@dataclass
class CredentialsConfig:
    """
    Unified API credentials container with strict secret redaction and
    multi-source precedence resolution:
      1. Explicit constructor / method arguments
      2. Environment variables (`CDSE_*`, `USGS_*`, `PC_SDK_SUBSCRIPTION_KEY`,
         `GEE_PROJECT`, `GEE_SERVICE_ACCOUNT`, `GEE_KEY_FILE`, `RIVER_ANALYSIS_CREDS`)
      3. Explicit JSON credentials file path
      4. Default user file `~/.config/river_analysis/api_credentials.json`
    """

    cdse_client_id: str = ""
    cdse_client_secret: str = ""
    cdse_username: str = ""
    cdse_password: str = ""
    usgs_username: str = ""
    usgs_token: str = ""
    usgs_password: str = ""
    pc_subscription_key: str = ""
    gee_project: str = ""
    gee_service_account: str = ""
    gee_key_file: str = ""
    credentials_file: Optional[str] = None

    def __repr__(self) -> str:
        def _mask(val: str, is_secret: bool = True) -> str:
            if not val:
                return "''"
            return repr(_SECRET_MASK) if is_secret else repr(val)

        return (
            "CredentialsConfig("
            f"cdse_client_id={_mask(self.cdse_client_id, False)}, "
            f"cdse_client_secret={_mask(self.cdse_client_secret, True)}, "
            f"cdse_username={_mask(self.cdse_username, False)}, "
            f"cdse_password={_mask(self.cdse_password, True)}, "
            f"usgs_username={_mask(self.usgs_username, False)}, "
            f"usgs_token={_mask(self.usgs_token, True)}, "
            f"usgs_password={_mask(self.usgs_password, True)}, "
            f"pc_subscription_key={_mask(self.pc_subscription_key, True)}, "
            f"gee_project={_mask(self.gee_project, False)}, "
            f"gee_service_account={_mask(self.gee_service_account, False)}, "
            f"gee_key_file={_mask(self.gee_key_file, False)}"
            ")"
        )

    def redacted_dict(self) -> Dict[str, Any]:
        """Returns a dictionary copy with all secrets and tokens masked."""
        return {
            "cdse_client_id": self.cdse_client_id,
            "cdse_client_secret": _SECRET_MASK if self.cdse_client_secret else "",
            "cdse_username": self.cdse_username,
            "cdse_password": _SECRET_MASK if self.cdse_password else "",
            "usgs_username": self.usgs_username,
            "usgs_token": _SECRET_MASK if self.usgs_token else "",
            "usgs_password": _SECRET_MASK if self.usgs_password else "",
            "pc_subscription_key": _SECRET_MASK if self.pc_subscription_key else "",
            "gee_project": self.gee_project,
            "gee_service_account": self.gee_service_account,
            "gee_key_file": self.gee_key_file,
            "credentials_file": self.credentials_file or "",
        }

    @classmethod
    def resolve(
        cls,
        *,
        cdse_client_id: Optional[str] = None,
        cdse_client_secret: Optional[str] = None,
        cdse_username: Optional[str] = None,
        cdse_password: Optional[str] = None,
        usgs_username: Optional[str] = None,
        usgs_token: Optional[str] = None,
        usgs_password: Optional[str] = None,
        pc_subscription_key: Optional[str] = None,
        gee_project: Optional[str] = None,
        gee_service_account: Optional[str] = None,
        gee_key_file: Optional[str] = None,
        credentials_file: Optional[str] = None,
    ) -> "CredentialsConfig":
        """
        Resolves credentials using strict precedence:
          explicit args -> environment variables -> explicit JSON file ->
          ~/.config/river_analysis/api_credentials.json
        """
        file_data: Dict[str, str] = {}
        resolved_file: Optional[str] = None

        # Merge lowest-priority -> highest-priority JSON configs after normalizing flat/nested keys.
        candidate_files: List[str] = [_default_user_creds_path()]
        env_creds_file = os.environ.get("RIVER_ANALYSIS_CREDS")
        if env_creds_file:
            candidate_files.append(os.path.expanduser(env_creds_file))
        if credentials_file:
            candidate_files.append(os.path.expanduser(str(credentials_file)))

        for path in candidate_files:
            if path and os.path.isfile(path):
                with open(path, "r", encoding="utf-8-sig") as fh:
                    parsed = json.load(fh)
                if not isinstance(parsed, dict):
                    raise ValueError(f"Credentials JSON must be an object: {path}")
                file_data.update(_normalize_creds_dict(parsed))
                resolved_file = path

        env = os.environ

        return cls(
            cdse_client_id=_first_non_empty(
                cdse_client_id,
                env.get("CDSE_CLIENT_ID"),
                file_data.get("cdse_client_id"),
            ),
            cdse_client_secret=_first_non_empty(
                cdse_client_secret,
                env.get("CDSE_CLIENT_SECRET"),
                file_data.get("cdse_client_secret"),
            ),
            cdse_username=_first_non_empty(
                cdse_username,
                env.get("CDSE_USERNAME"),
                file_data.get("cdse_username"),
            ),
            cdse_password=_first_non_empty(
                cdse_password,
                env.get("CDSE_PASSWORD"),
                file_data.get("cdse_password"),
            ),
            usgs_username=_first_non_empty(
                usgs_username,
                env.get("USGS_USERNAME"),
                file_data.get("usgs_username"),
            ),
            usgs_token=_first_non_empty(
                usgs_token,
                env.get("USGS_TOKEN"),
                env.get("USGS_APPLICATION_TOKEN"),
                env.get("USGS_APP_TOKEN"),
                file_data.get("usgs_token"),
            ),
            usgs_password=_first_non_empty(
                usgs_password,
                env.get("USGS_PASSWORD"),
                file_data.get("usgs_password"),
            ),
            pc_subscription_key=_first_non_empty(
                pc_subscription_key,
                env.get("PC_SDK_SUBSCRIPTION_KEY"),
                env.get("PLANETARY_COMPUTER_API_KEY"),
                file_data.get("pc_subscription_key"),
            ),
            gee_project=_first_non_empty(
                gee_project,
                env.get("GEE_PROJECT"),
                env.get("GOOGLE_CLOUD_PROJECT"),
                file_data.get("gee_project"),
            ),
            gee_service_account=_first_non_empty(
                gee_service_account,
                env.get("GEE_SERVICE_ACCOUNT"),
                file_data.get("gee_service_account"),
            ),
            gee_key_file=_first_non_empty(
                gee_key_file,
                env.get("GEE_KEY_FILE"),
                env.get("GOOGLE_APPLICATION_CREDENTIALS"),
                file_data.get("gee_key_file"),
            ),
            credentials_file=resolved_file,
        )

    def has_cdse(self) -> bool:
        has_oauth = bool(self.cdse_client_id and self.cdse_client_secret and self.cdse_client_id != "cdse-public")
        has_user_pass = bool(self.cdse_username and self.cdse_password)
        return has_oauth or has_user_pass

    def has_usgs(self) -> bool:
        return bool(self.usgs_username and (self.usgs_token or self.usgs_password))

    def has_pc(self) -> bool:
        return bool(self.pc_subscription_key)

    def has_gee(self) -> bool:
        if self.gee_service_account and self.gee_key_file:
            return os.path.isfile(self.gee_key_file)
        return bool(self.gee_project)

    def validate_for_provider(self, provider: str) -> None:
        """
        Validates that required credentials are configured for `provider`.
        Raises ValueError with clear remediation guidance if missing.
        """
        p = _clean_str(provider).lower()
        if p in ("nogee_stac", "stac", "local_tiles", "local"):
            return
        if p in ("cdse", "copernicus", "copernicus_cdse"):
            if not self.has_cdse():
                raise ValueError(
                    "Copernicus CDSE credentials missing: provide (cdse_client_id + cdse_client_secret) "
                    "or (cdse_username + cdse_password), or set CDSE_CLIENT_ID / CDSE_CLIENT_SECRET env vars."
                )
            return
        if p in ("usgs", "usgs_m2m", "m2m"):
            if not self.has_usgs():
                raise ValueError(
                    "USGS EarthExplorer M2M credentials missing: provide (usgs_username + usgs_token) "
                    "(or usgs_password), or set USGS_USERNAME / USGS_TOKEN env vars."
                )
            return
        if p in ("m2m_download", "direct_download"):
            if not (self.has_cdse() or self.has_usgs()):
                raise ValueError(
                    "Direct M2M download requires at least one of Copernicus CDSE or USGS M2M credentials."
                )
            return
        if p in ("pc", "planetary_computer"):
            if not self.has_pc():
                raise ValueError(
                    "Microsoft Planetary Computer subscription key missing: provide pc_subscription_key "
                    "or set PC_SDK_SUBSCRIPTION_KEY."
                )
            return
        if p in ("gee", "earth_engine", "google_earth_engine"):
            if self.gee_service_account and self.gee_key_file and not os.path.isfile(self.gee_key_file):
                raise ValueError(f"GEE service account key file does not exist: {self.gee_key_file}")
            if not self.has_gee():
                raise ValueError(
                    "Google Earth Engine configuration missing: provide gee_project (or GEE_PROJECT env var) "
                    "or (gee_service_account + gee_key_file)."
                )
            return
        raise ValueError(
            f"Unknown provider {provider!r}. Expected one of: "
            "'cdse', 'usgs_m2m', 'm2m_download', 'planetary_computer', 'gee', 'nogee_stac', 'local_tiles'."
        )

    def provider_status(self) -> Dict[str, bool]:
        """Returns boolean readiness flags per provider without exposing secrets."""
        return {
            "nogee_stac": True,
            "local_tiles": True,
            "cdse": self.has_cdse(),
            "usgs_m2m": self.has_usgs(),
            "planetary_computer": self.has_pc(),
            "gee": self.has_gee(),
        }
