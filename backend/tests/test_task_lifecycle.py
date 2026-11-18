"""验证 Stage 0 异步任务闭环：创建 → 执行 → 查询，状态与事件历史正确。"""


def test_sample_task_lifecycle(client):
    # 1. 创建任务
    create_resp = client.post("/api/tasks", json={"task_type": "SAMPLE", "input": {"k": "v"}})
    assert create_resp.status_code == 202
    task_id = create_resp.json()["task_id"]

    # eager 模式下任务已同步执行完成
    # 2. 查询详情
    detail = client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["task_id"] == task_id
    assert body["task_type"] == "SAMPLE"
    assert body["status"] == "SUCCEEDED"
    assert body["business_result_code"] == "SAMPLE_DONE"
    assert body["output_refs"] is not None
    assert body["output_refs"]["input_echo"] == {"k": "v"}

    # 3. 事件历史存在且包含终态
    events = body["events"]
    assert len(events) >= 2
    statuses = [e["to_status"] for e in events]
    assert "RUNNING" in statuses
    assert "SUCCEEDED" in statuses

    # 4. 列表接口可见
    listing = client.get("/api/tasks")
    assert listing.status_code == 200
    assert listing.json()["total"] >= 1
    assert any(item["task_id"] == task_id for item in listing.json()["items"])


def test_unsupported_task_type_rejected(client):
    resp = client.post("/api/tasks", json={"task_type": "NOT_EXIST"})
    assert resp.status_code == 400
    assert resp.json()["error"]["error_code"] == "UNSUPPORTED_TASK_TYPE"


def test_task_not_found(client):
    resp = client.get("/api/tasks/task_does_not_exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["error_code"] == "TASK_NOT_FOUND"
