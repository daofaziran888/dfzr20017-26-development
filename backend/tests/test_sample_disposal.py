"""退样处置凭证测试：留样退役与现场取证的冲突裁决、幂等和时间核对。"""
from __future__ import annotations

import pytest


def _make_product(design_no="DES-1001"):
    from app.services.product_dev import ProductDevService
    svc = ProductDevService()
    entry, _ = svc.create_entry({
        "产品名称": "苏绣丝巾", "融入技艺": "苏绣",
        "设计稿号": design_no, "试产日期": "2026-01-01",
    })
    return entry


def _make_rights(reg_no="REG-1001"):
    from app.services.rights import RightsService
    svc = RightsService()
    entry, _ = svc.create_entry({
        "权利类型": "外观设计专利", "登记号": reg_no,
        "权利人": "苏州文化公司", "保护期限": "10年",
    })
    return entry


def _make_certificate(design_no="DES-1001", reg_no="REG-1001"):
    from app.services.sample_disposal import SampleDisposalService
    svc = SampleDisposalService()
    return svc.create_entry({
        "设计稿号": design_no, "退役申请人": "研发部王工", "处置技工": "技工赵师傅",
        "取证经办人": "产权经办李员", "关联登记号": reg_no,
    })


def _service():
    from app.services.sample_disposal import SampleDisposalService
    return SampleDisposalService()


# ---- 登记与幂等 ----

def test_apply_retirement_creates_certificate():
    _make_product()
    entry, missing = _make_certificate()
    assert not missing
    assert entry["status"] == "待办"
    assert entry["凭证编号"] == f"DISP-{entry['id']:04d}"
    assert entry["申请时间"]


def test_duplicate_retirement_reuses_certificate():
    """关闭页面或重复退役不能给同一设计稿生成第二张处置凭证。"""
    _make_product()
    first, _ = _make_certificate()
    second, _ = _make_certificate()
    assert first["id"] == second["id"]
    assert first["凭证编号"] == second["凭证编号"]

    svc = _service()
    _, total = svc.list_entries(filters={"设计稿号": "DES-1001"})
    assert total == 1


def test_create_clears_system_fields():
    """登记时手工填的时段、时间和证据引用一律清空，由流程回写。"""
    _make_product()
    from app.services.sample_disposal import SampleDisposalService
    svc = SampleDisposalService()
    entry, _ = svc.create_entry({
        "设计稿号": "DES-1001", "退役申请人": "研发部王工", "处置技工": "技工赵师傅",
        "到场时段": "2026-12-04 09:00", "取证时间": "2026-12-04 10:00",
        "处置时间": "2026-12-04 11:00", "证据引用": "EVID-FAKE",
    })
    assert entry["到场时段"] == ""
    assert entry["取证时间"] == ""
    assert entry["处置时间"] == ""
    assert entry["证据引用"] == ""


# ---- 冲突裁决：同一记录发出可取证或可处置凭据 ----

def test_registrar_issues_evidence_credential():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    result, msg = svc.run_action(entry["id"], "签发取证凭据")
    assert result is not None
    assert result["status"] == "可取证"


def test_registrar_issues_disposal_credential_first():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    result, msg = svc.run_action(entry["id"], "签发处置凭据")
    assert result is not None
    assert result["status"] == "可处置"


def test_disposal_first_pauses_evidence():
    """研发先获准处置后，现场取证暂停，不能再签发取证凭据。"""
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发处置凭据")
    result, msg = svc.run_action(entry["id"], "签发取证凭据")
    assert result is None
    assert "暂停" in msg


def test_disposal_first_flags_rights_draft():
    """研发先获准处置，关联的产权登记草稿需补证据。"""
    _make_product()
    rights = _make_rights()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发处置凭据")

    from app.services.rights import RightsService
    rsvc = RightsService()
    draft = rsvc.get_entry(rights["id"])
    assert "需补充证据" in draft["备注说明"]


# ---- 唯一到场时段与实物留存 ----

def test_book_unique_slot():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发取证凭据")
    result, msg = svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    assert result is not None
    assert result["到场时段"] == "2026-12-04 14:00-16:00"

    # 同一凭证不可重复预约
    again, msg = svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 16:00-18:00")
    assert again is None
    assert "唯一到场时段" in msg


def test_slot_clash_across_certificates():
    """同一时段只能安排一次现场取证。"""
    _make_product("DES-1001")
    _make_product("DES-1002")
    first, _ = _make_certificate("DES-1001", "REG-1001")
    second, _ = _make_certificate("DES-1002", "REG-1002")
    svc = _service()
    svc.run_action(first["id"], "签发取证凭据")
    svc.run_action(second["id"], "签发取证凭据")
    svc.run_action(first["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    result, msg = svc.run_action(second["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    assert result is None
    assert "占用" in msg


def test_book_slot_requires_credential_and_value():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    # 未签发取证凭据不能预约
    result, msg = svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 14:00")
    assert result is None
    assert "签发取证凭据" in msg
    # 缺少时段不能预约
    svc.run_action(entry["id"], "签发取证凭据")
    result, msg = svc.run_action(entry["id"], "预约到场时段")
    assert result is None
    assert "缺少到场时段" in msg


def test_sample_kept_until_evidence_done():
    """实物留到取证结束：可取证状态下不能签发处置凭据。"""
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发取证凭据")
    svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    result, msg = svc.run_action(entry["id"], "签发处置凭据")
    assert result is None
    assert "取证结束" in msg


def test_complete_evidence_requires_slot():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发取证凭据")
    result, msg = svc.run_action(entry["id"], "完成取证")
    assert result is None
    assert "预约到场时段" in msg


# ---- 时间核对与退役生效 ----

def test_full_evidence_then_disposal_flow():
    """取证完成后再处置：已取证、已处置时间都能核对。"""
    _make_product()
    rights = _make_rights()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发取证凭据")
    svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    result, _ = svc.run_action(entry["id"], "完成取证")
    assert result["status"] == "已取证"
    assert result["取证时间"]
    assert result["证据引用"] == f"EVID-{result['凭证编号']}"

    # 取证完成后同步到产权登记，保有归档证据引用
    from app.services.rights import RightsService
    rsvc = RightsService()
    draft = rsvc.get_entry(rights["id"])
    assert draft["证据引用"] == result["证据引用"]
    assert draft["退样处置凭证"] == result["凭证编号"]

    result, _ = svc.run_action(entry["id"], "签发处置凭据")
    assert result["status"] == "可处置"
    result, _ = svc.run_action(entry["id"], "确认处置")
    assert result["status"] == "已处置"
    assert result["处置时间"]
    assert result["处置时间"] >= result["取证时间"]
    assert result["pending"] is False


def test_disposed_sample_blocks_new_evidence():
    """留样只在退役状态生效后才停止对新取证开放。"""
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发处置凭据")
    svc.run_action(entry["id"], "确认处置")

    result, msg = svc.run_action(entry["id"], "签发取证凭据")
    assert result is None
    assert "停止对新取证开放" in msg

    result, msg = svc.run_action(entry["id"], "预约到场时段", remark="2026-12-05 09:00")
    assert result is None
    assert "已处置" in msg


def test_disposed_sample_blocks_second_disposal():
    """已处置的同一设计稿不能重复签发处置凭据。"""
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发处置凭据")
    svc.run_action(entry["id"], "确认处置")
    result, msg = svc.run_action(entry["id"], "签发处置凭据")
    assert result is None
    assert "不能重复签发" in msg
    result, msg = svc.run_action(entry["id"], "确认处置")
    assert result is None


def test_confirm_disposal_requires_credential():
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()
    result, msg = svc.run_action(entry["id"], "确认处置")
    assert result is None
    assert "签发处置凭据" in msg


# ---- 产权登记关联退样处置凭证 ----

def test_rights_registration_links_certificate():
    """办理登记产权时，把退样处置凭证关联到原登记草稿。"""
    _make_product()
    rights = _make_rights()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发取证凭据")
    svc.run_action(entry["id"], "预约到场时段", remark="2026-12-04 14:00-16:00")
    svc.run_action(entry["id"], "完成取证")

    from app.services.rights import RightsService
    rsvc = RightsService()
    result, _ = rsvc.run_action(rights["id"], "登记产权")
    assert result["status"] == "已确认"
    assert result["退样处置凭证"] == entry["凭证编号"]
    assert result["证据引用"] == f"EVID-{entry['凭证编号']}"

    # 以后研发退役该留样，登记仍保有归档证据引用
    svc.run_action(entry["id"], "签发处置凭据")
    svc.run_action(entry["id"], "确认处置")
    kept = rsvc.get_entry(rights["id"])
    assert kept["证据引用"] == f"EVID-{entry['凭证编号']}"
    assert kept["退样处置凭证"] == entry["凭证编号"]


def test_rights_registration_without_evidence_needs_supplement():
    """留样已获准处置但未取证时登记产权，提示需补证据。"""
    _make_product()
    rights = _make_rights()
    entry, _ = _make_certificate()
    svc = _service()
    svc.run_action(entry["id"], "签发处置凭据")

    from app.services.rights import RightsService
    rsvc = RightsService()
    result, _ = rsvc.run_action(rights["id"], "登记产权")
    assert result["退样处置凭证"] == entry["凭证编号"]
    assert "需补充证据" in result["备注说明"]


# ---- 跨模块查询：经办人确认是否还可现场取证 ----

def test_sample_evidence_status_lookup():
    from app.business import get_sample_evidence_status
    _make_product()
    entry, _ = _make_certificate()
    svc = _service()

    info = get_sample_evidence_status("DES-1001")
    assert info["found"] is True
    assert info["evidence_open"] is True
    assert info["status"] == "待办"

    svc.run_action(entry["id"], "签发处置凭据")
    svc.run_action(entry["id"], "确认处置")
    info = get_sample_evidence_status("DES-1001")
    assert info["evidence_open"] is False
    assert "停止对新取证开放" in info["message"]
    assert info["处置时间"]

    missing = get_sample_evidence_status("DES-9999")
    assert missing["found"] is False
    assert missing["evidence_open"] is True
