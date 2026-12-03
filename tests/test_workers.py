import threading
import time

from vani.core.workers import JobRunner


def ticker(ticks: int, delay: float = 0.02, counter: list | None = None):
    def fn(progress, cancel):
        for i in range(ticks):
            cancel.check()
            time.sleep(delay)
            if counter is not None:
                counter.append(i)
            progress(int((i + 1) / ticks * 100), f"tick {i + 1}")
        return "ok"
    return fn


def test_progress_and_result_on_main_thread(qtbot):
    runner = JobRunner()
    seen_threads = set()
    values = []

    def on_progress(pct, label):
        seen_threads.add(threading.current_thread().name)
        values.append(pct)

    job = runner.submit(ticker(20), name="tick")
    job.signals.progress.connect(on_progress)
    with qtbot.waitSignal(job.signals.finished, timeout=5000) as blocker:
        pass
    assert blocker.args == ["ok"]
    qtbot.waitUntil(lambda: bool(values) and values[-1] == 100, timeout=2000)
    assert seen_threads == {threading.main_thread().name}
    qtbot.waitUntil(lambda: not runner.running(), timeout=2000)


def test_pause_holds_then_resume(qtbot):
    runner = JobRunner()
    counter = []
    job = runner.submit(ticker(40, 0.02, counter), name="pause")
    qtbot.waitUntil(lambda: len(counter) >= 3, timeout=3000)
    runner.pause(job.id)
    time.sleep(0.1)
    held = len(counter)
    time.sleep(0.3)
    assert len(counter) <= held + 1  # at most the tick already in flight
    runner.resume(job.id)
    with qtbot.waitSignal(job.signals.finished, timeout=5000):
        pass
    assert len(counter) == 40


def test_cancel_within_one_second(qtbot):
    runner = JobRunner()
    job = runner.submit(ticker(500, 0.02), name="cancel")
    qtbot.wait(100)
    start = time.monotonic()
    with qtbot.waitSignal(job.signals.cancelled, timeout=1000):
        runner.cancel(job.id)
    assert time.monotonic() - start < 1.0
    assert job.state == "cancelled"


def test_cancel_while_paused(qtbot):
    runner = JobRunner()
    job = runner.submit(ticker(500, 0.02), name="paused-cancel")
    qtbot.wait(100)
    runner.pause(job.id)
    qtbot.wait(100)
    with qtbot.waitSignal(job.signals.cancelled, timeout=1000):
        runner.cancel(job.id)


def test_exception_emits_failed(qtbot):
    runner = JobRunner()

    def boom(progress, cancel):
        raise ValueError("bad input")

    job = runner.submit(boom, name="boom")
    with qtbot.waitSignal(job.signals.failed, timeout=3000) as blocker:
        pass
    assert "ValueError: bad input" in blocker.args[0]
    assert isinstance(job.error, ValueError)


def test_gpu_jobs_run_one_at_a_time(qtbot):
    runner = JobRunner()
    active, peak = [0], [0]
    lock = threading.Lock()

    def gpu_job(progress, cancel):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        with lock:
            active[0] -= 1
        return True

    jobs = [runner.submit(gpu_job, name=f"gpu{i}", gpu=True) for i in range(3)]
    qtbot.waitUntil(lambda: all(j.state == "finished" for j in jobs), timeout=5000)
    assert peak[0] == 1
