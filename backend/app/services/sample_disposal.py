"""退样处置领域服务：文创留样退役与现场取证的冲突裁决和全程时间核对。

业务背景：文创开发登记了设计稿号，产品停止试产后留样缺少专门的状态流转。
本模块以「退样处置凭证」承载留样生命周期：

- 研发选择设计稿号申请退役，凭证进入待办；同一设计稿号只存在一张凭证
  （关闭页面重试、重复申请退役都复用原凭证，不会生成第二张）。
- 退役与现场取证同时进入待办时，登记员从同一记录签发「可取证」或「可处置」凭据。
- 获准取证的经办人预约唯一到场时段，实物留到取证结束才允许签发处置凭据。
- 留样只在退役状态生效（已处置）后停止对新取证开放；已处置记录不再签发任何到场凭据。
- 已取证、已处置时间都落在凭证上，可相互核对；已完成的取证证据引用同步归档到
  知识产权登记，即使以后研发退役该留样，也能核查该件当时用于哪次权益登记。
- 若研发先获准处置，关联的产权登记草稿需补充证据，现场取证同步暂停。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# 留样已处置（退役生效）后，一切现场操作凭据都不可再签发。
DISPOSED = "已处置"


class SampleDisposalService(BaseModuleService):
    MODULE = "sample_disposal"
    ENTITY = "退样处置凭证"
    OPERATION_TERM = "申请退役"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "设计稿号", "退役申请人", "处置技工", "取证经办人", "到场时段",
        "凭证编号", "关联登记号", "证据引用", "申请时间", "取证时间", "处置时间",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["设计稿号", "退役申请人", "处置技工"]
    STATUS_ORDER = ["待办", "可取证", "可处置", "已取证", "已处置"]
    ACTION_RULES = {
        "签发取证凭据": "可取证",
        "预约到场时段": "可取证",
        "完成取证": "已取证",
        "签发处置凭据": "可处置",
        "确认处置": "已处置",
    }
    NEGATIVE_ACTIONS: list[str] = []

    # ---- 登记（申请退役） ----

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        design_no = str(values.get("设计稿号") or "").strip()
        if design_no:
            # 幂等：同一设计稿号只保留一张退样处置凭证。
            # 关闭页面重试或重复申请退役时返回原凭证，不生成第二张。
            existing = next(
                (row for row in store.rows(self.MODULE) if row.get("设计稿号") == design_no),
                None,
            )
            if existing is not None:
                return existing, []

        # 设计稿号应对应文创开发中的产品档案
        if design_no and not any(
            row.get("设计稿号") == design_no for row in store.rows("product_dev")
        ):
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：设计稿号「{design_no}」未在文创开发中登记]").strip()

        # 关联登记号应对应知识产权中的登记草稿
        reg_no = str(values.get("关联登记号") or "").strip()
        if reg_no and not any(
            row.get("登记号") == reg_no for row in store.rows("rights")
        ):
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：关联登记号「{reg_no}」未在知识产权中登记]").strip()

        # 系统字段由流程回写，登记时一律清空，避免手工填出假凭据
        values["到场时段"] = ""
        values["证据引用"] = ""
        values["取证时间"] = ""
        values["处置时间"] = ""
        values["申请时间"] = _now()

        entry, missing = super()._create_entry(values)
        if entry is not None:
            entry["凭证编号"] = f"DISP-{entry['id']:04d}"
        return entry, missing

    # ---- 状态流转（冲突裁决与现场操作） ----

    def _run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        status = entry.get("status")
        if action == "签发取证凭据":
            blocked = self._guard_issue_evidence(status)
            if blocked:
                return None, blocked
        elif action == "预约到场时段":
            blocked = self._guard_book_slot(entry, entry_id, status, remark)
            if blocked:
                return None, blocked
        elif action == "完成取证":
            if status != "可取证":
                return None, "须先签发取证凭据，才能登记取证完成"
            if not entry.get("到场时段"):
                return None, "尚未预约到场时段，不能登记取证完成"
            entry["取证时间"] = _now()
            entry["证据引用"] = entry.get("证据引用") or f"EVID-{entry.get('凭证编号')}"
        elif action == "签发处置凭据":
            blocked = self._guard_issue_disposal(entry, status)
            if blocked:
                return None, blocked
        elif action == "确认处置":
            if status != "可处置":
                return None, "须先签发处置凭据，才能确认处置"
            entry["处置时间"] = _now()

        result = super()._run_action(entry_id, action, remark)
        if result[0] is not None and action == "完成取证":
            # 已完成的取证把归档证据引用同步到关联的产权登记，
            # 即使以后研发退役该留样，也能核查该件当时用于哪次权益登记。
            self._sync_rights_evidence(result[0])
        return result

    @staticmethod
    def _guard_issue_evidence(status: str | None) -> str | None:
        if status == DISPOSED:
            return "留样已处置，退役状态已生效，停止对新取证开放，不能签发到场取证凭据"
        if status == "可处置":
            return "研发已获准处置，现场取证已暂停，不能再签发取证凭据"
        if status != "待办":
            return f"当前状态为{status}，取证凭据无需重复签发"
        return None

    def _guard_book_slot(self, entry: dict[str, Any], entry_id: int,
                         status: str | None, remark: str | None) -> str | None:
        if status == DISPOSED:
            return "留样已处置，不能再预约到场时段"
        if status != "可取证":
            return "须先由登记员签发取证凭据，才能预约到场时段"
        slot = (remark or "").strip()
        if not slot:
            return "缺少到场时段，无法预约"
        if entry.get("到场时段"):
            return f"已预约唯一到场时段「{entry['到场时段']}」，不可重复预约"
        clash = next(
            (row for row in store.rows(self.MODULE)
             if row["id"] != entry_id and row.get("到场时段") == slot
             and row.get("status") in ("待办", "可取证", "已取证")),
            None,
        )
        if clash:
            return f"到场时段「{slot}」已被凭证{clash.get('凭证编号')}占用，同一时段只能安排一次现场取证"
        entry["到场时段"] = slot
        return None

    def _guard_issue_disposal(self, entry: dict[str, Any], status: str | None) -> str | None:
        if status == DISPOSED:
            return "留样已处置，同一设计稿不能重复签发处置凭据"
        if status == "可处置":
            return "处置凭据已签发，请勿重复签发"
        if status == "可取证":
            return "取证凭据已签发，实物留到取证结束后才能签发处置凭据"
        if status == "待办":
            # 研发先获准处置：关联的产权登记草稿需补证据，现场取证暂停
            self._flag_rights_drafts(entry)
        return None

    # ---- 跨模块联动 ----

    def _rights_rows_for(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        reg_no = entry.get("关联登记号")
        if not reg_no:
            return []
        return [row for row in store.rows("rights") if row.get("登记号") == reg_no]

    def _flag_rights_drafts(self, entry: dict[str, Any]) -> None:
        mark = "[提醒：留样已获准处置，需补充证据，现场取证已暂停]"
        rows = store.rows("rights")
        changed = False
        for row in rows:
            if row.get("登记号") == entry.get("关联登记号") and row.get("status") in ("草稿", "待确认"):
                if mark not in row.get("备注说明", ""):
                    row["备注说明"] = (row.get("备注说明", "") + mark).strip()
                    changed = True
        if changed:
            store.update_rows("rights", rows)

    def _sync_rights_evidence(self, entry: dict[str, Any]) -> None:
        if not self._rights_rows_for(entry):
            return
        rows = store.rows("rights")
        changed = False
        for row in rows:
            if row.get("登记号") != entry.get("关联登记号"):
                continue
            if not row.get("退样处置凭证"):
                row["退样处置凭证"] = entry.get("凭证编号", "")
                changed = True
            if not row.get("证据引用"):
                row["证据引用"] = entry.get("证据引用", "")
                changed = True
        if changed:
            store.update_rows("rights", rows)
