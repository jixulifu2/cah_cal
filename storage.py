# -*- coding: utf-8 -*-
"""
CAH 复查记录与档案偏好本地持久化存储模块

存储结构（保存在 App 专属数据目录，Android 升级安装不会丢失数据）：
- cah_profile.json: 患者基础信息（出生日期、性别、常去医院的参考上限记忆、偏好单位）
- cah_records.json: 历次复查化验与体格记录列表（按检查日期排序）
- cah_records_export.csv: 一键导出的表格文件，可用 Excel / WPS 打开
"""

import csv
import json
import os
import uuid
from datetime import datetime
from typing import Dict, List, Optional


DEFAULT_PROFILE: Dict[str, object] = {
    "sex": "female",          # "female" | "male"
    "birth_date": "",         # "YYYY-MM-DD"
    "stage_key": "child",
    "ohp_unit": "nmol/L",     # "nmol/L" | "ng/mL"
    "testo_unit": "nmol/L",   # "nmol/L" | "ng/mL"
    "renin_unit": "μIU/mL",   # "μIU/mL" | "pg/mL" | "ng/mL/h"
    "ad_uln": "",             # 记忆医院雄烯二酮参考上限 (ng/mL)
    "testo_uln": "",          # 记忆医院睾酮参考上限
    "renin_lln": "4.0",       # 记忆医院肾素参考下限
    "renin_uln": "40.0",      # 记忆医院肾素参考上限
}


CSV_EXPORT_COLUMNS = [
    ("check_date", "检查日期"),
    ("age_years_disp", "实际年龄(岁)"),
    ("stage_label", "发育阶段"),
    ("draw_timing_disp", "抽血状态"),
    ("height_cm", "身高(cm)"),
    ("weight_kg", "体重(kg)"),
    ("bmi_disp", "BMI(kg/m²)"),
    ("bsa_disp", "体表面积BSA(m²)"),
    ("bone_age_yr", "骨龄(岁)"),
    ("hc_morning_mg", "氢化可的松-早(mg)"),
    ("hc_noon_mg", "氢化可的松-中(mg)"),
    ("hc_evening_mg", "氢化可的松-晚(mg)"),
    ("hc_total_disp", "氢化可的松总剂量(mg/天)"),
    ("hc_per_m2_disp", "氢化可的松折算(mg/m²/天)"),
    ("fc_daily_mg", "氟氢可的松(mg/天)"),
    ("ohp17_ms_nmol_disp", "质谱17-OHP(nmol/L)"),
    ("ohp17_conv_nmol_disp", "常规17-OHP(nmol/L)"),
    ("ad_ng_ml", "雄烯二酮(ng/mL)"),
    ("testo_disp", "睾酮"),
    ("acth_pg_ml", "ACTH(pg/mL)"),
    ("renin_disp", "肾素浓度"),
    ("na_mmol", "血钠Na+(mmol/L)"),
    ("k_mmol", "血钾K+(mmol/L)"),
    ("bp_disp", "血压(mmHg)"),
    ("hc_verdict_disp", "氢化可的松评估"),
    ("fc_verdict_disp", "氟氢可的松评估"),
]


class CAHStorage:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.profile_path = os.path.join(self.data_dir, "cah_profile.json")
        self.records_path = os.path.join(self.data_dir, "cah_records.json")

    def load_profile(self) -> dict:
        profile = dict(DEFAULT_PROFILE)
        if os.path.exists(self.profile_path):
            try:
                with open(self.profile_path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    profile.update(saved)
            except (OSError, ValueError):
                pass
        return profile

    def save_profile(self, updates: dict) -> dict:
        profile = self.load_profile()
        profile.update(updates)
        self._atomic_write_json(self.profile_path, profile)
        return profile

    def load_records(self) -> List[dict]:
        if not os.path.exists(self.records_path):
            return []
        try:
            with open(self.records_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return self._sort_records(data)
        except (OSError, ValueError):
            pass
        return []

    def add_or_update_record(self, record: dict) -> dict:
        records = self.load_records()
        rec_copy = dict(record)
        if not rec_copy.get("id"):
            rec_copy["id"] = uuid.uuid4().hex[:12]
        rec_copy["saved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        replaced = False
        for idx, existing in enumerate(records):
            if existing.get("id") == rec_copy["id"]:
                records[idx] = rec_copy
                replaced = True
                break
        if not replaced:
            records.append(rec_copy)

        records = self._sort_records(records)
        self._atomic_write_json(self.records_path, records)
        return rec_copy

    def delete_record(self, record_id: str) -> bool:
        records = self.load_records()
        new_records = [r for r in records if r.get("id") != record_id]
        if len(new_records) == len(records):
            return False
        self._atomic_write_json(self.records_path, new_records)
        return True

    def export_csv(self, custom_path: Optional[str] = None) -> str:
        """将所有历史记录导出为带 UTF-8 BOM 的 CSV 文件（方便 Excel/WPS 直接打开不乱码）。"""
        records = self.load_records()
        out_path = custom_path or os.path.join(self.data_dir, "cah_records_export.csv")
        with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([header for _, header in CSV_EXPORT_COLUMNS])
            for rec in records:
                row = [rec.get(key, "") for key, _ in CSV_EXPORT_COLUMNS]
                writer.writerow(row)
        return out_path

    @staticmethod
    def _sort_records(records: List[dict]) -> List[dict]:
        """按检查日期升序排列（便于计算趋势线与生长速度）。"""
        return sorted(
            records,
            key=lambda r: (r.get("check_date") or "", r.get("saved_at") or ""),
        )

    @staticmethod
    def _atomic_write_json(path: str, payload) -> None:
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
