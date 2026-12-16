# -*- coding: utf-8 -*-
"""
滚动时域调度器 · 运行图存储管理器
==================================
DiagramStore：按日期分类管理调整后的运行图。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from ._core import _DIAGRAM_ROOT, _date_directory
from .state import ScheduleState

# ═══════════════════════════════════════════════════════════════════════════
# 运行图存储管理器
# ═══════════════════════════════════════════════════════════════════════════

class DiagramStore:
    """
    运行图存储管理器——按日期时间分类管理所有调整后的运行图。

    目录结构:
      data/adjusted_diagrams/
        └── YYYY/
            └── MM/
                └── DD/
                    ├── 00_baseline.json
                    ├── 01_HHMMSS_stage1.json
                    ├── 02_HHMMSS_stage2.json
                    └── daily_summary.json

    用法:
      >>> store = DiagramStore()
      >>> store.save(rhs, state, date_str="2026-06-02")
      >>> diagrams = store.list_diagrams("2026-06-02")
      >>> loaded = store.load_latest("2026-06-02")
    """

    def __init__(self, base_dir: Optional[str] = None):
        from pathlib import Path
        if base_dir is None:
            base_dir = str(_DIAGRAM_ROOT)
        self.base_dir = Path(base_dir)

    def save(
        self,
        rhs: "RollingHorizonScheduler",
        state: ScheduleState,
        date_str: str = "",
    ) -> str:
        """保存当前运行图"""
        return rhs.save_current_diagram(state, str(self.base_dir), date_str)

    def save_summary(
        self,
        rhs: "RollingHorizonScheduler",
        state: ScheduleState,
        date_str: str = "",
    ) -> str:
        """保存日终汇总"""
        return rhs.save_daily_summary(state, str(self.base_dir), date_str)

    def list_diagrams(self, date_str: str) -> List[str]:
        """列出指定日期的所有运行图文件"""
        from pathlib import Path
        day_dir = _date_directory(self.base_dir, date_str)
        if not day_dir.exists():
            return []
        files = sorted(day_dir.glob("*.json"))
        return [str(f) for f in files]

    def load_latest(self, date_str: str) -> Optional[Dict]:
        """加载指定日期的最新运行图"""
        files = self.list_diagrams(date_str)
        if not files:
            return None
        # 排除 baseline，取最新阶段
        import re
        stage_files = [f for f in files if re.fullmatch(r'[0-9]+_[0-9]+_stage[0-9]+(?:_[0-9a-f]{8})?\.json', Path(f).name)]
        if not stage_files:
            return None
        # A new basic run can restart at stage 1; "latest" means latest save,
        # not the largest stage number across unrelated resets.
        latest = max(stage_files, key=lambda f: (Path(f).stat().st_mtime_ns,
            int(Path(f).stem.rsplit('stage', 1)[1].split('_')[0])))
        with open(latest, "r", encoding="utf-8") as f:
            return json.load(f)

    def load_baseline(self, date_str: str) -> Optional[Dict]:
        """加载基本运行图"""
        from pathlib import Path
        baseline_path = _date_directory(self.base_dir, date_str) / "00_baseline.json"
        if not baseline_path.exists():
            return None
        with open(baseline_path, "r", encoding="utf-8") as f:
            return json.load(f)
