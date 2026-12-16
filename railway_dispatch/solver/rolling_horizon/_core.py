# -*- coding: utf-8 -*-
"""
滚动时域调度器 · 叶模块（零包内导入）
======================================
承载：常量 logger（沿用拆包前 __name__ 解析结果）、运行图存储根目录单源、
      两个时间换算函数（模块级单一实现，供 ScheduleState 与编排器共用）。

注意：本文件位于 solver/rolling_horizon/ 内，路径锚须上溯 2 层到仓根
      （拆包前 rolling_horizon.py 位于 solver/ 内，仅需 1 层）。
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("solver.rolling_horizon")

# 运行图存储根目录（唯一来源；save_current_diagram / save_daily_summary / DiagramStore 三处共用）
_DIAGRAM_ROOT = Path(__file__).resolve().parents[2] / "data" / "adjusted_diagrams"


def _time_str_to_seconds(time_str: str) -> int:
    """HH:MM:SS 或 HH:MM → 秒（模块级函数，供 ScheduleState 和编排器共用）"""
    from solver.contract import time_seconds
    return time_seconds(time_str)


def _sec_to_time_str(seconds: int) -> str:
    """秒 → HH:MM:SS（模块级函数）"""
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 0:
        raise ValueError('服务日秒数必须是非负整数')
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def _date_directory(base_dir, date_str):
    """Validate calendar dates before joining an archive path."""
    import re
    from datetime import date
    if not isinstance(date_str, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', date_str):
        raise ValueError('存档日期必须为YYYY-MM-DD')
    date.fromisoformat(date_str)
    year, month, day = date_str.split('-')
    return Path(base_dir) / year / month / day


def _write_json_atomic(path, data):
    """Readers only see a completed archive; failed writes remove their temp file."""
    import json
    import os
    import tempfile
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=Path(path).parent,
                                         prefix='.archive-', suffix='.tmp', delete=False) as stream:
            temporary = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and os.path.exists(temporary): os.unlink(temporary)
