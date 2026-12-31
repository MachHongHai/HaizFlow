pragma Singleton
import QtQuick
import "."

QtObject {
    function label(state) {
        switch (state) {
        case "pending": return qsTr("Chưa chạy");
        case "queued": return qsTr("Đang chờ lượt");
        case "preparing": return qsTr("Đang chuẩn bị");
        case "processing": case "active": return qsTr("Đang xử lý");
        case "rendering": return qsTr("Đang dựng video");
        case "exporting": return qsTr("Đang xuất");
        case "awaiting_review": return qsTr("Cần duyệt phụ đề");
        case "paused": return qsTr("Đã tạm dừng");
        case "paused_waiting": return qsTr("Chưa bắt đầu · đã tạm dừng");
        case "batch_update": return qsTr("Cần cập nhật kết quả");
        case "done": case "success": return qsTr("Hoàn tất");
        case "failed": case "error": return qsTr("Có lỗi");
        case "cancelled": return qsTr("Đã hủy");
        default: return qsTr("Sẵn sàng");
        }
    }

    function tone(state) {
        if (["done", "success"].includes(state)) return "success";
        if (["failed", "error"].includes(state)) return "danger";
        if (["queued", "preparing", "processing", "active", "rendering", "exporting", "paused",
                "paused_waiting", "batch_update", "awaiting_review"].includes(state))
            return "warning";
        return "neutral";
    }

    function foreground(state) {
        const value = tone(state);
        return value === "success" ? Theme.success : value === "danger" ? Theme.danger
            : value === "warning" ? Theme.warning : Theme.textMuted;
    }

    function background(state) {
        const value = tone(state);
        return value === "success" ? Theme.successMuted : value === "danger" ? Theme.dangerMuted
            : value === "warning" ? Theme.warningMuted : Theme.surfaceMuted;
    }

    function exportState(status, queued) {
        return status === "pending" || (status === "rendering" && queued) ? "queued" : status;
    }

    function batchState(status, step, runKind, pausePoint) {
        if (runKind === "resume" && (status === "paused" || status === "failed"))
            return pausePoint === "waiting" ? "paused_waiting" : "paused";
        if (runKind === "update" && status === "pending")
            return "batch_update";
        return status === "pending" && step === "queued" ? "queued" : status;
    }

    function batchLabel(state, pausePoint) {
        if (state !== "paused")
            return label(state);
        switch (pausePoint) {
        case "gemini_unavailable": return qsTr("Đã tạm dừng · lỗi dịch vụ Gemini");
        case "translating": return qsTr("Tạm dừng ở bước dịch");
        case "transcribing": return qsTr("Tạm dừng ở bước nhận dạng");
        case "extracting_audio": case "separating_audio": return qsTr("Tạm dừng ở bước tách âm");
        case "detecting_original_subtitles": case "creating_subtitle": return qsTr("Tạm dừng ở bước phụ đề");
        case "creating_voice": return qsTr("Tạm dừng ở bước tạo giọng");
        case "building_audio_timeline": return qsTr("Tạm dừng ở bước phối âm");
        case "rendering": return qsTr("Tạm dừng ở bước dựng video");
        default: return label(state);
        }
    }
}
