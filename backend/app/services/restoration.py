"""修复保护领域服务：对非遗实物进行病害修复，关联文献档案和田野调查。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.business import get_document_titles
from app.store import store


class RestorationService(BaseModuleService):
    MODULE = "restoration"
    ENTITY = "修复记录"
    OPERATION_TERM = "启动修复"
    ACTION_HOLD = None
    LIST_FIELDS = ["修复对象", "病害描述", "修复方案", "施工日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["修复对象", "病害描述", "修复方案"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"启动修复": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        target = values.get("修复对象", "")
        if target:
            docs = get_document_titles()
            if target not in docs:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：修复对象「{target}」未关联已确认文献档案]").strip()
        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        if action == "启动修复":
            entry = store.find(self.MODULE, entry_id)
            if entry:
                # 检查是否有相关田野调查记录了病害
                target = entry.get("修复对象", "")
                survey_record = next(
                    (r for r in store.rows("survey")
                     if r.get("调查对象") == target and r.get("status") == "已确认" and "病害" in str(r.get("发现内容", ""))),
                    None
                )
                if survey_record:
                    entry["备注说明"] = (entry.get("备注说明", "") +
                                         "[参考：田野调查已记录相关病害信息]").strip()
        return super()._run_action(entry_id, action, remark)