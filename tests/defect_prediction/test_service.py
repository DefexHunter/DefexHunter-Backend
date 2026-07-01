import asyncio
import threading

import pytest


@pytest.mark.asyncio
async def test_predict_batch_does_not_block_event_loop(monkeypatch):
    from app.modules.defect_prediction import service

    started = threading.Event()
    release = threading.Event()

    def slow_prediction(files, model=None):
        started.set()
        release.wait(timeout=2)
        return [
            {
                "file_path": files[0]["file_path"],
                "defect_probability": 0.75,
                "is_defective": True,
                "source": "test",
            }
        ]

    monkeypatch.setattr(service, "predict_files_batch", slow_prediction)
    task = asyncio.create_task(
        service.predict_batch("project", [{"file_path": "main.py", "metrics": {}}])
    )

    try:
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.01)
        assert started.is_set()
        assert not task.done()
    finally:
        release.set()

    assert (await task).total_files == 1
