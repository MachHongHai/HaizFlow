"""Cheap, read-only batch summaries; never invalidate pipeline artifacts."""

from haizflow.services.processing_resume import legacy_batch_gemini_failure


BATCH_UPDATE_STEP = "batch_update_required"
BATCH_WAITING_PAUSE = "Paused while waiting in the processing queue"


def batch_run_kind(video):
    if video is None:
        return ""
    if video.status == "paused" or legacy_batch_gemini_failure(video):
        return "resume"
    if video.status == "pending":
        step = str(getattr(video, "step", "") or "")
        if (step == BATCH_UPDATE_STEP
                or (step == "ready" and getattr(video, "resume_step", ""))):
            return "update"
        if step != "queued":
            return "new"
    if video.status == "failed":
        return "retry"
    return ""


def batch_pause_point(video):
    if batch_run_kind(video) != "resume":
        return ""
    if legacy_batch_gemini_failure(video) or getattr(video, "step_detail", "") == "Gemini service unavailable":
        return "gemini_unavailable"
    if (getattr(video, "step_detail", "") == BATCH_WAITING_PAUSE
            and not getattr(video, "resume_step", "")):
        return "waiting"
    return str(getattr(video, "resume_step", "") or "")


def results(videos, jobs=(), active_ids=()):
    exports = {job["videoId"]: job for job in jobs}
    active = set(active_ids)
    actions = {kind: [] for kind in ("resume", "new", "update", "retry")}
    rows = []
    awaiting_review = 0
    active_count = 0
    for video in videos:
        if video is None:
            continue
        job = exports.get(video.video_id)
        kind = batch_run_kind(video)
        current_job = job and not (kind == "update" and job["status"] in {"done", "failed", "cancelled"})
        status = job["status"] if current_job else "paused" if kind == "resume" else video.status
        busy = video.video_id in active or status in {"preparing", "processing", "rendering", "exporting"}
        active_count += busy
        if kind and not busy:
            actions[kind].append(video.video_id)
        awaiting_review += video.status == "awaiting_review"
        error = str((job.get("error") if current_job else video.error) or "")
        rows.append({"videoId": video.video_id, "fileName": video.original_filename,
                     "status": status, "error": error, "step": str(video.step or ""),
                     "videoStatus": video.status, "runKind": kind, "pausePoint": batch_pause_point(video)})
    return {"rows": rows, "total": len(rows),
            "actions": actions, "activeCount": active_count,
            "succeeded": sum(row["status"] == "done" for row in rows),
            "failed": sum(row["status"] == "failed" for row in rows),
            "cancelled": sum(row["status"] == "cancelled" for row in rows),
            "awaitingReview": awaiting_review,
            "waiting": sum(row["status"] not in {"done", "failed", "cancelled"} for row in rows)}


def completion_notice(summary, language="vi"):
    """Keep notifications compact; the UI retains every per-video error."""
    if language == "vi":
        title = "Đã hoàn tất hàng loạt"
        message = (f"{summary['succeeded']} thành công · {summary['failed']} lỗi"
                   f" · {summary['cancelled']} đã hủy. Xem Chi tiết trong dự án.")
    else:
        title = "Batch finished"
        message = (f"{summary['succeeded']} succeeded · {summary['failed']} failed"
                   f" · {summary['cancelled']} cancelled. See Details in the project.")
    return title, message, "warning" if summary["failed"] else "info"
