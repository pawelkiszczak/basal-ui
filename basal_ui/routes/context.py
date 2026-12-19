"""Collaborators shared by UI route groups."""

from __future__ import annotations

from _thread import LockType
from collections.abc import Callable
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from ..addons import AddonManager
    from ..backends import Manager as BackendManager
    from ..catalog import Variant
    from ..fetch import FetchManager
    from ..finetune import FineTune
    from ..fleet import Fleet
    from ..gateway import Gateway
    from ..hardware import Hardware
    from ..history import History
    from ..inspect import Inspector
    from ..schedules import Schedules
    from ..settings import KeyFileOwner
    from ..stats import Stats


@dataclass
class AppContext:
    fleet: Fleet
    settings: ModuleType
    stats: Stats
    hardware_fn: Callable[[], Hardware]
    memory_providers: list[str | Callable[..., object]] | None
    feature_refusal: Callable[..., object] = field(init=False)
    hw: Callable[[], Hardware] = field(init=False)
    inspectable: Callable[[Variant, Hardware], str | None] = field(init=False)
    finetune_manager: FineTune = field(init=False)
    calibration_settings: Callable[[Variant], tuple[bool, str, dict, Path | None, dict | None]] = field(init=False)
    resolve_shipped_calibration: Callable[..., tuple[Path, dict]] = field(init=False)
    adapter_calibration_summary: Callable[..., dict] = field(init=False)
    attached_calibration_error: type[Exception] = field(init=False)
    catalog_fn: Callable[..., tuple[list[Variant], str]] = field(init=False)
    gateway: Gateway = field(init=False)
    inspector: Inspector = field(init=False)
    decision_server_lock: LockType = field(init=False)
    preset_fetch_manager: FetchManager = field(init=False)
    examples_fn: Callable[[], list[dict]] = field(init=False)
    downloaded: Callable[..., Path] = field(init=False)
    calibration_fit_settings: Callable[[Variant], tuple[dict, Path]] = field(init=False)
    calibrations_response: Callable[[Variant], dict] = field(init=False)
    schedules: Schedules = field(init=False)
    validate_schedule: Callable[[dict], dict] = field(init=False)
    addon_manager: AddonManager = field(init=False)
    backend_manager: BackendManager = field(init=False)
    ui_version_fn: Callable[[], str] = field(init=False)
    fetch_manager: FetchManager = field(init=False)
    history: History = field(init=False)
    key_file_owner: KeyFileOwner | None = field(init=False)
