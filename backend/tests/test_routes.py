"""API路由集成测试：验证所有HTTP接口正常工作。"""
from __future__ import annotations

import pytest


@pytest.fixture
def client(reset_store):
    """创建测试客户端（在store初始化之后）。"""
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


def test_health_check(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True


def test_overview(client):
    response = client.get("/api/overview")
    assert response.status_code == 200
    data = response.json()
    assert "cards" in data
    assert "modules" in data


def test_create_and_list(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True

    response = client.get("/api/heritage_item")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] > 0


def test_create_missing_fields(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "测试"}
    })
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False


def test_run_action(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = response.json()["entry"]["id"]

    response = client.post(f"/api/heritage_item/{eid}/actions", json={"action": "提交确认"})
    assert response.status_code == 200
    assert response.json()["ok"] is True

    response = client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_invalid_module(client):
    response = client.get("/api/nonexistent")
    assert response.status_code == 404


def test_export_csv(client):
    response = client.get("/api/heritage_item/export")
    assert response.status_code == 200
    assert "text/csv" in response.headers.get("content-type", "")


def test_get_entry(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = response.json()["entry"]["id"]

    response = client.get(f"/api/heritage_item/{eid}")
    assert response.status_code == 200
    assert response.json()["项目名称"] == "苏绣"


# ---- 跨模块API测试 ----

def test_business_heritage_items(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "剪纸", "所属类别": "传统美术", "申报地区": "河北省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    response = client.get("/api/business/heritage-items")
    assert response.status_code == 200
    items = response.json()
    assert "剪纸" in items


def test_business_training_quota(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    i_resp = client.post("/api/inheritor", json={
        "values": {"姓名": "李秀兰", "代表技艺": "苏绣", "传承谱系": "第四代", "认定级别": "县级"}
    })
    iid = i_resp.json()["entry"]["id"]
    client.post(f"/api/inheritor/{iid}/actions", json={"action": "认定传承人"})

    response = client.get("/api/business/training-quota?master=李秀兰")
    assert response.status_code == 200
    data = response.json()
    assert data["quota"] == 2


def test_business_funding_priority(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    e_resp = client.post("/api/endangerment", json={
        "values": {"评估项目": "皮影戏", "濒危等级": "严重濒危", "评估依据": "仅存2人", "评估日期": "2026-01-01"}
    })
    eid2 = e_resp.json()["entry"]["id"]
    client.post(f"/api/endangerment/{eid2}/actions", json={"action": "评定等级"})

    response = client.get("/api/business/funding-priority?project=皮影戏")
    assert response.status_code == 200
    data = response.json()
    assert data["priority"] == "高"
    assert data["recommended_funding"] == 500000


def test_business_aggregate(client):
    response = client.get("/api/business/aggregate/2026")
    assert response.status_code == 200
    data = response.json()
    assert data["report_year"] == "2026"
    assert "module_summary" in data


def test_funding_with_endangerment_flow(client):
    """完整工作流：非遗项目 -> 濒危评估 -> 专项经费"""
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    e_resp = client.post("/api/endangerment", json={
        "values": {"评估项目": "皮影戏", "濒危等级": "严重濒危", "评估依据": "仅存2人", "评估日期": "2026-01-01"}
    })
    eeid = e_resp.json()["entry"]["id"]
    client.post(f"/api/endangerment/{eeid}/actions", json={"action": "评定等级"})

    resp = client.post("/api/funding", json={
        "values": {"拨款项目": "皮影戏", "拨付金额": 200000, "用途说明": "抢救性保护", "拨付日期": "2026-02-01"}
    })
    assert resp.json()["ok"] is True
    entry = resp.json()["entry"]
    assert "低于建议" in entry.get("备注说明", "")


def test_heritage_skill_training_flow(client):
    """完整工作流：非遗项目 -> 传承人 -> 技艺实录 -> 授徒"""
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    hid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{hid}/actions", json={"action": "录入项目"})

    i_resp = client.post("/api/inheritor", json={
        "values": {"姓名": "李秀兰", "代表技艺": "苏绣", "传承谱系": "第四代", "认定级别": "省级"}
    })
    iid = i_resp.json()["entry"]["id"]
    client.post(f"/api/inheritor/{iid}/actions", json={"action": "认定传承人"})

    s_resp = client.post("/api/skill_record", json={
        "values": {"关联项目": "苏绣", "记录日期": "2026-01-15", "记录形式": "视频录像", "存储位置": "/videos/suxiu.mp4"}
    })
    assert s_resp.json()["ok"] is True

    t_resp = client.post("/api/training", json={
        "values": {"师傅姓名": "李秀兰", "徒弟姓名": "学徒A", "传授技艺": "苏绣", "学习周期": "3年"}
    })
    assert t_resp.json()["ok"] is True


# ---- 退样处置API测试 ----

def test_sample_disposal_full_flow(client):
    """完整工作流：申请退役 -> 签发取证 -> 预约时段 -> 完成取证 -> 处置，全程幂等可核对。"""
    client.post("/api/product_dev", json={
        "values": {"产品名称": "苏绣丝巾", "融入技艺": "苏绣", "设计稿号": "DES-1001"}
    })

    create = lambda: client.post("/api/sample_disposal", json={
        "values": {"设计稿号": "DES-1001", "退役申请人": "研发部王工", "处置技工": "技工赵师傅",
                   "取证经办人": "产权经办李员"}
    })
    first = create().json()
    assert first["ok"] is True
    cert_id = first["entry"]["id"]
    assert first["entry"]["status"] == "待办"
    assert first["entry"]["凭证编号"]

    # 重复申请退役（如关闭页面后重试）复用同一凭证
    second = create().json()
    assert second["entry"]["id"] == cert_id
    listing = client.get("/api/sample_disposal", params={"设计稿号": "DES-1001"}).json()
    assert listing["total"] == 1

    def act(action, **extra):
        resp = client.post(f"/api/sample_disposal/{cert_id}/actions",
                           json={"action": action, **extra})
        return resp.json()

    # 未签发取证凭据不能预约时段
    assert act("预约到场时段", remark="2026-12-04 14:00-16:00")["ok"] is False
    # 登记员签发可取证凭据，获准人预约唯一到场时段
    assert act("签发取证凭据")["ok"] is True
    booked = act("预约到场时段", remark="2026-12-04 14:00-16:00")
    assert booked["ok"] is True
    assert booked["entry"]["到场时段"] == "2026-12-04 14:00-16:00"
    # 实物留到取证结束，处置凭据暂不可签发
    assert act("签发处置凭据")["ok"] is False
    # 完成取证后时间可核对，随后处置生效
    done = act("完成取证")
    assert done["ok"] is True
    assert done["entry"]["取证时间"]
    assert done["entry"]["证据引用"].startswith("EVID-")
    assert act("签发处置凭据")["ok"] is True
    disposed = act("确认处置")
    assert disposed["ok"] is True
    assert disposed["entry"]["处置时间"] >= disposed["entry"]["取证时间"]
    # 退役生效后停止对新取证开放
    blocked = act("签发取证凭据")
    assert blocked["ok"] is False
    assert "停止对新取证开放" in blocked["message"]

    # 经办人查询：已处置后不可再现场取证
    info = client.get("/api/business/sample-evidence", params={"design_no": "DES-1001"}).json()
    assert info["found"] is True
    assert info["evidence_open"] is False


def test_sample_disposal_rights_link_via_api(client):
    """登记产权时把退样处置凭证关联到原登记草稿。"""
    client.post("/api/rights", json={
        "values": {"权利类型": "外观设计专利", "登记号": "REG-1001", "权利人": "苏州文化公司"}
    })
    client.post("/api/sample_disposal", json={
        "values": {"设计稿号": "DES-1002", "退役申请人": "研发部王工", "处置技工": "技工赵师傅",
                   "关联登记号": "REG-1001"}
    })
    listing = client.get("/api/sample_disposal", params={"设计稿号": "DES-1002"}).json()
    cert = listing["items"][0]
    client.post(f"/api/sample_disposal/{cert['id']}/actions", json={"action": "签发取证凭据"})
    client.post(f"/api/sample_disposal/{cert['id']}/actions",
                json={"action": "预约到场时段", "remark": "2026-12-04 09:00-10:00"})
    client.post(f"/api/sample_disposal/{cert['id']}/actions", json={"action": "完成取证"})

    rights_list = client.get("/api/rights", params={"登记号": "REG-1001"}).json()
    rid = rights_list["items"][0]["id"]
    confirmed = client.post(f"/api/rights/{rid}/actions", json={"action": "登记产权"}).json()
    assert confirmed["ok"] is True
    assert confirmed["entry"]["退样处置凭证"] == cert["凭证编号"]
    assert confirmed["entry"]["证据引用"] == f"EVID-{cert['凭证编号']}"