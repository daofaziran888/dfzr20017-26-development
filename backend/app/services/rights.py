"""知识产权领域服务：登记非遗知识产权，关联合作协议与退样处置凭证。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RightsService(BaseModuleService):
    MODULE = "rights"
    ENTITY = "产权登记"
    OPERATION_TERM = "登记产权"
    ACTION_HOLD = None
    LIST_FIELDS = ["权利类型", "登记号", "权利人", "保护期限", "退样处置凭证", "证据引用", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["权利类型", "登记号", "权利人"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记产权": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        right_holder = values.get("权利人", "")
        if right_holder:
            # 检查权利人是否有确认的合作协议
            cooperation = [r for r in store.rows("cooperation")
                           if r.get("合作方") == right_holder and r.get("status") == "已确认"]
            if not cooperation:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：权利人「{right_holder}」未在已确认合作协议中找到]").strip()
        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        result = super()._run_action(entry_id, action, remark)
        entry = result[0]
        if entry is not None and action == "登记产权":
            # 办理登记产权时，把退样处置凭证关联到原登记草稿：
            # 已完成的取证继续保有归档证据引用；留样已获准处置但未取证的，提示补证据。
            self._link_disposal_certificate(entry)
        return result

    @staticmethod
    def _link_disposal_certificate(entry: dict[str, Any]) -> None:
        reg_no = entry.get("登记号")
        if not reg_no:
            return
        cert = next(
            (row for row in store.rows("sample_disposal")
             if row.get("关联登记号") == reg_no),
            None,
        )
        if cert is None:
            return
        entry["退样处置凭证"] = cert.get("凭证编号", "")
        if cert.get("证据引用"):
            entry["证据引用"] = cert["证据引用"]
        elif cert.get("status") in ("可处置", "已处置"):
            mark = "[提醒：留样已获准处置，需补充证据]"
            if mark not in entry.get("备注说明", ""):
                entry["备注说明"] = (entry.get("备注说明", "") + mark).strip()
