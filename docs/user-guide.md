# Use HaizFlow

[Home](../README.md) · [Installation](install.md) · [Tiếng Việt](user-guide.vi.md)

## Your first video

1. Choose **New project → Manual**, name it and import a local video.
2. Open **Recognition & translation**, choose recognition and translation models and a target language, then run.
3. Review the captions, wording and names before generating voice.
4. If needed, use the picture tool to detect and cover original captions and the voice tool to generate speech.
5. Preview the result, check timing and levels, then choose **Export** and a destination.

You do not need to run every tool. Caption-only or audio-only edits can also be exported.

## Source file formats

- **Video:** MP4, MOV, MKV, WebM, M4V, AVI, MPEG/MPG, TS/MTS/M2TS, and WMV.
- **Audio:** M4A, MP3, WAV, FLAC, AAC, OGG, Opus, and WMA.

Select, drop, or replace a source with any of these files. For audio-only input, HaizFlow creates a working copy with a black background and leaves the original file unchanged. In **Manual**, you can recognize and translate speech and export SRT without exporting a video.

## Choose a project type

- **Manual:** work on each tool independently and review detailed edits.
- **Automatic:** choose language, models, voice, picture and audio settings before processing a video.
- **Batch:** queue multiple videos with common settings and track each result separately.
- **Downloads:** import videos, channels or audio from supported public links.
- **Social publishing:** prepare posts and publish through your Zernio account.

Back/Forward navigate pages. Undo/Redo in the editor apply to supported edits, not page history.

## Download from Douyin

Install **Douyin browser (Chromium)** in **Settings → Resource Packs**, then choose **Create Douyin session** on the Downloads page. Complete any verification yourself in the window that opens. The browser closes when the session is ready; Video, Channel and Audio share that session.

No login or personal browser profile is required. If the pack is missing, HaizFlow shows a notification and does not download it automatically. Use **Refresh session** when a new session is needed.

## Recognition and translation

Choose recognition and translation models and the target language in the recognition tool.

Whisper recognizes speech. Translate locally with HY-MT2 or choose Gemini, OpenAI, DeepSeek, OpenRouter or a compatible custom API. Select the key to use in **Settings → API Key**; choose the provider and model inside each project. See [API setup](translation-api.md).

The app's target languages include Vietnamese, English, Chinese, Japanese, Korean and Spanish. Choose a voice model that supports the target language too.

Use **Style & guidance** for tone, context and names/address conventions. Supported **Level/Reasoning** options are separate: changing style does not raise reasoning. Free-model labels do not guarantee available quota or server capacity.

After vocal separation, check the recognition-source label to see whether it uses the separated voice track or source audio. Review noisy recordings, loud background music and overlapping speech carefully.

## Edit captions

Select a caption on the timeline to adjust text, timing and style. The text-editing dialog lets you navigate between segments. **Save** is enabled only after a change; **Discard changes** restores the saved text.

Adjust size, color, outline, shadow and caption area. Drag the caption area in the preview to change its layout. Karaoke highlighting follows each word's timing.

Open the font picker to preview the bundled fonts. Bangers remains the Latin default; Chinese, Japanese and Korean use suitable regional fonts or fallbacks when needed. No additional font installation is required.

Import or export source/translated SRT from the editor. Review text and timing after importing, especially when mixing languages. Importing an SRT does not translate its contents automatically.

Review translations and names. If you change wording after generating voice, regenerate the affected segments so speech and captions agree.

## Picture and original captions

In the picture tool, choose whether to preserve the original video or cover its captions. For coverage, choose blur or background patching, review the detected area and apply it.

OCR detects text regions for original-caption coverage. Preview several points and adjust the coverage area to suit the video. The preview updates after processing for review before export.

Click the original-caption region in the preview to reveal its editing box. Drag the box to move it or drag an edge/corner to resize it, then choose **Apply**. Dragging alone does not change the saved result. **Restore detected region** restores and immediately applies the original OCR result.

Watermarks may be text, images or video. **Move** is enabled by default; turn it off for a fixed position. Drag and preview placement, size and opacity before export. Dragging caption placement manually turns off automatic alignment to the cover box so the app does not snap it back. Only use assets you have permission to use.

## Voice

Select a voice before choosing **Generate voice**. Listen to samples before processing the whole video.

In Manual, choose **All**, **This sentence** or selected sentences on the timeline. **This sentence** follows the current timeline selection/playhead; check the highlighted sentence before running. Only the chosen sentences are regenerated; other valid voice clips are kept.

VieNeu is for Vietnamese. If the text still contains unsupported characters, such as Chinese characters left in an imported SRT, correct those captions or choose another compatible voice model. Changing the language label alone does not change the text.

- **Built-in voice:** use one voice for the selected speech.
- **Multiple speakers:** group speakers from the source recording and assign consistent voices. This does not automatically clone their original voices.
- **Reference/voice cloning:** use a selected sample you have permission to use. Clear speech from one person with little background music is generally easier to process.

Speaker identification is bundled with the app and runs on CPU. Listen through the dialogue and adjust each group's voice to suit the character. For reference samples, choose clear speech from one person.

The current OmniVoice checkpoint is **noncommercial**. Do not assume it can be used for ads, monetized videos or client work. You also need appropriate permission for any reference voice.

## Batch processing

1. Create a **Batch** project and add your videos.
2. Open **Batch settings**, set translation, voice, captions and watermark, then apply.
3. Check the **Individual settings** badges. Review those videos before replacing their choices with common settings.
4. Choose **Process/Rerun** and select all videos or just the ones you need. To keep successful results, select only unfinished or failed videos.
5. Follow each card and the compact bottom row. Use **Details** for export results; remove unwanted videos with their card's delete button when idle.

![Batch queue with per-video results and individual settings](images/screenshots/batch-processing-1.0.6.png)

You can queue another supported project while one is processing. Queued does not mean all heavy tasks run at once.

## Audio and background music

### Shared library

Open **Library** from the sidebar and choose **Add files** to save local images, videos or audio. Search by name or filter by media type. Select an image to preview it, or press play to watch a video or listen to audio.

Select **Library** when choosing a project source, image/video watermark, or background music. The picker only shows compatible files. Projects keep their own copies, so removing an item from the library does not remove the original or affect projects that already imported it.

Vocal separation uses Demucs according to the app's CPU/GPU mode. Install its matching pack before running it.

Check the source, voice and music tracks on the timeline. Adjust levels and mute tracks as needed to avoid hearing both original and replacement speech.

Import music from a file or supported link. Enable music looping to cover the video, and automatic ducking to lower music under speech. These options are also available in Automatic settings.

## Pause, continue and rerun

**Pause** stops at a point where completed work can be saved. Valid completed results are retained so **Continue** does not need to start everything over.

**Continue** uses the paused run's settings. Choose **Rerun** when you want to process with new settings. Review the confirmation before replacing a tool's current result.

Video-processing status appears in the app status strip. Resource download/install progress stays on the Resource packs page rather than sharing the video strip.

## Preview and export

### Assemble multiple clips on Main video

In a **Manual** project with a source, choose **+ → Append to Main video** or **Insert into Main video**, then select a file or Library item. The insertion line shows where a dragged clip will land; release to reorder or press **Esc** to cancel. Drag an edge to trim, or right-click to split, duplicate, or delete. Use **Up/Down** to jump between cuts and **Alt + Left/Right** to move the selected clip. Main clips stay contiguous; overlays, music and handwritten captions keep their timeline positions.

The assembly uses the first source's aspect ratio at 30 FPS and supplies silence for clips without audio. The previous version stays available while the new source is being prepared, and you can cancel preparation. Splitting without changing the content keeps the current source and caches.

Appending at the end preserves compatible caption masking, subtitles, and voice on the unchanged opening section. The new section is unprocessed. When inserting, reordering, or trimming changes timing, earlier results are not applied to the wrong clips. Choose **… → Open previous captions** to compare the earlier text. Run **Recognize & translate** and then **Generate voice** to process the full assembly. Editing does not call models automatically, and single-source projects keep their existing workflow.

### Titles and video layouts

In **Manual**, use **+ → Add subtitle** on the editor toolbar to insert dialogue in a gap at the playhead. Drag the clip edges to change its duration. Use the subtitle editor's **…** menu to split or merge cues, or choose **This line** when generating voice for a single cue.

Use **+ → Add image**, then choose **From file** or **From Library**, to add an independent image layer without replacing the watermark. Drag the image in the preview to move it. Drag the clip or its edges on the timeline to change its timing. Select the clip to adjust scale, transparency or stacking order.

Use the same **+** menu to insert a picture-in-picture video or an audio clip from a file or the library. Inserted video starts muted; enable its audio in the right panel if needed. Drag the clip edges to trim. For music and sound effects, set each clip's level, fade-in and fade-out independently. Timeline audio is included in both video and WAV exports.

Drag the dotted handle at the left of an image or video layer to reorder it. Higher visual rows appear in front in the preview and export. Reordering doesn't move or trim clips.

Click an image or overlay video in the preview to show its transform frame. Drag the layer to move it, a corner to resize it while keeping the opposite corner fixed, or the round handle above it to rotate. Hold **Alt** when starting a corner drag to resize around the center. The **Transform** panel is available for exact values and transparency.

To animate the layer, seek to the starting time and click the diamond **Add motion keyframe**. Change a value at a different time to add another keyframe; the editor animates between them. Click a diamond on the clip to jump to it, drag left or right, or right-click to enter the exact time. Press **Esc** to cancel a drag. Delete a point with **Delete** while it has focus, from its right-click menu, or with the toolbar diamond when it shows a minus. **Undo** restores a moved or deleted point.

Open **Media** to find the project's inserted clips or add files from **Library**. Select a clip whose file is missing and choose **Locate file…** to link it again. Collapse either side panel when you need more preview space.

- Press **M** to add a named note marker to the ruler. Click it to seek or right-click to edit or delete it. Notes are not keyframes and do not appear in exports.
- Use **Ctrl+click** to select multiple inserted clips, **Ctrl+C / Ctrl+V** to copy and paste, **Ctrl+D** to duplicate, or **S** to split at the playhead. Drag a clip to a compatible row with room. Pasting onto occupied space creates a new row instead of overwriting. **Delete and close gap** only shifts clips on the chosen secondary row.
- Select an audio clip to drag its fade handles. Under **Subtitles → Content**, select **Only cues to review** to filter the list without affecting the timeline or export.

Choose **+ → Add title** for a title rather than dialogue. Enter your text and choose a style in the right panel, then click **Add to timeline**. A range marked with **I** and **O** sets when the title is visible; otherwise it starts at the playhead and lasts up to three seconds. Select a clip on the **Titles** track to edit it.

Open **… → Video layout…** to save the frame format, project subtitle style and titles. Apply the layout in another project without changing its caption text, voice or watermark. It replaces only titles from a previously applied layout and clips or skips titles that fall beyond the new video's end. You can undo the application.

Use **Result**, **Source** and **Compare** above the preview to switch views. **Preview speed**, below it, doesn't change the output speed on the project toolbar. Use **Subtitle files** in the left panel to import, export or remove SRT subtitles.

The timeline groups the main video, visuals and titles, dialogue, and audio. Click a group heading to collapse it without hiding any content in the video. The subtitle masking group opens when you use the masking tool. Use **In / Out** or **I / O** to mark a range. Loop it from the toolbar, or use the **…** menu beside it to clear, export or exclude it. Click the time display on the right to jump to a specific time, or click the zoom percentage to fit the timeline.

Use **Exclude range from export** to cut a section from the **Result** track. The next export joins the kept sections in order. The source file, subtitles and voice stay unchanged on the editing timeline. You can still choose the full video in the export dialog.

To save only the finished audio, choose **Audio mix · WAV** in the Manual export dialog. It follows the selected export range and uses your current audio and speed settings without rendering video.

Review the first caption, speaker changes, music sections and the end of the video. Check fonts, caption placement, watermark and audio levels.

Choose **Export**, quality and destination. Existing files require overwrite confirmation. Save exports outside HaizFlow's managed project folders to keep an independent copy. Export does not automatically run additional AI tools you did not select.

## Social publishing

Add and check Zernio keys in **Settings → API Key**, then choose **Use** for the key you want. A successful check is not a guarantee that a later upload will satisfy platform limits.

Create a publishing project, choose the account and post content, add local videos or renders from projects, and verify the destination before confirming. Use **Open post** after successful publication to check it.

Platforms and Zernio have their own limits, charges and rules. Ensure you have content rights before publishing.

## Connect an AI agent

Use **Settings → MCP** to connect a compatible agent and keep HaizFlow open. Review permissions before asking it to process, delete or publish. See the [illustrated MCP guide](mcp.md).

## Errors and technical logs

Error notifications show a short explanation. **Details** opens the technical log; **Confirm** or the close button dismisses the notification. Project menus also provide technical logs. Do not share keys, cookies or private media when reporting an issue.

## Related guides

See [Installation](install.md) for resources, API keys, storage and updates. [Help](support.md) covers resource management and contacting support. Keep API keys and private data out of support requests.
