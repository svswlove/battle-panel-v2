# -*- coding: utf-8 -*-
"""app/plugins/paper · 模拟盘域包（批 5 由 app/core/paper 下沉归位）。"""
from app.plugins.paper.broker import (
    COMMISSION_RATE, INITIAL_CASH, MIN_COMMISSION, STAMP_RATE, TRANSFER_RATE,
    PaperBroker, calc_fee,
)
from app.plugins.paper.orders import (
    COND_ACTIVE, COND_TERMINAL, COND_TYPES, MIN_LOT, SIGNAL_NAMES,
    SINGLE_ORDER_CAP_RATIO, ManualOrderError, PaperOrderError,
    PaperOrderService, manual_locked, mark_manual_lock,
)
from app.plugins.paper.service import get_service, reset_service, wanted_codes
from app.plugins.paper.state import (
    PaperPaths, atomic_write_json, audit, backup_file, get_paths, locked,
    now_str, read_json, reset_to_initial,
)

__all__ = [
    "COMMISSION_RATE", "COND_ACTIVE", "COND_TERMINAL", "COND_TYPES", "INITIAL_CASH",
    "MIN_COMMISSION", "MIN_LOT", "ManualOrderError", "PaperBroker", "PaperOrderError",
    "PaperOrderService", "PaperPaths", "SIGNAL_NAMES", "SINGLE_ORDER_CAP_RATIO",
    "STAMP_RATE", "TRANSFER_RATE", "atomic_write_json", "audit", "backup_file",
    "calc_fee", "get_paths", "get_service", "locked", "manual_locked",
    "mark_manual_lock", "now_str", "read_json", "reset_service", "reset_to_initial",
    "wanted_codes",
]
