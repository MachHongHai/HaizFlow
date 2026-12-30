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

On **Home**, use **Select** to mark several projects, or **Select all** to mark all items in the current view. Choose **Done** to leave selection mode.

In **Automatic**, import a video and open the settings you need: **Translation & voice**, **Subtitles & picture**, or **Audio**. Enable **Review subtitles before dubbing** under **Translation & voice** to check the translation before voice generation. Choose **Process** to select a destination. Once complete, choose **View result** or switch between **Source** and **Result** in the preview. To rerun a completed video, use **… → Process again**.

**Export SRT** saves the original subtitles, the translation, or both. The result SRT follows the exported video's speed when a matching result is available; otherwise the translation uses source timestamps.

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

Open **Output frame** to compare **Original ratio**, **9:16 Blur background**, and **9:16 Fill frame** using the same landscape example. Find it under **Subtitles & picture** in **Automatic** or in the top toolbar in **Manual**. The menu images are examples, not frames from your current project.

Under **Automatic → Subtitles & picture**, compare **Keep**, **Blur**, and **Patch** on the same sample scene. The sample is not a preview of your current video. Choose **Edit cover area** to inspect the actual source; if necessary, turn off **Detect automatically**, draw the area, and choose **Save**. Changing these settings does not start processing.

You can change the font, bold and italic styling, colors, and outline while automatic positioning is on. Drag the subtitle itself to switch to manual positioning.

OCR detects text regions for original-caption coverage. Seek to a few different points to check the area. In Automatic, check the processed cover in the **Result** preview.

In **Manual**, the subtitle coverage tool shows the same examples for the selected area. Choose a treatment, then check it on the actual video in the preview. Drag the box to move it or drag an edge or corner to resize it.

Watermarks may be text, images or video. **Move** is enabled by default; turn it off for a fixed position. Drag and preview placement, size and opacity before export. Dragging caption placement manually turns off automatic alignment to the cover box so the app does not snap it back. Only use assets you have permission to use.

## Voice

Select a voice before choosing **Generate voice**. Listen to samples before processing the whole video.

In Manual, choose **All**, **This sentence** or selected sentences on the timeline. **This sentence** follows the current timeline selection/playhead; check the highlighted sentence before running. Only the chosen sentences are regenerated; other valid voice clips are kept.

After changing the wording of sentences with existing voice, use **Select edited sentences** in the voice dialog. Deselect any you want to skip, then confirm with **Generate voice**. Timing-only edits are not included.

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

Enable **Review subtitles before dubbing** in **Batch settings** or for an individual video. Other videos continue while a video awaits review. Open its card and choose **Review subtitles** to resume dubbing. Changing shared settings or rerunning the batch leaves pending reviews intact. In each video, switch between **Source** and **Result**, or use **Export SRT** for the original subtitles, the translation, or both.

![Batch queue with per-video results and individual settings](images/screenshots/batch-processing.png)

You can queue another supported project while one is processing. Queued does not mean all heavy tasks run at once.

In Auto and Batch, choose **Process only changes** when you want to reuse earlier results that still match the source and settings. For example, after editing a watermark, the app can reuse the translation and voice. Choose **Start over** to redo every step.

## Audio and background music

### Shared library

Open **Library** from the sidebar and choose **Add files** to save local images, videos or audio. Search by name or filter by media type. Select an image to preview it, or press play to watch a video or listen to audio.

For images and videos, use the zoom buttons or scroll over the preview. Drag to pan when zoomed in and click the percentage to fit the media again. Full screen keeps the video's playback position; press **Esc** to exit.

Select **Library** when choosing a project source, image/video watermark, or background music. The picker only shows compatible files. Projects keep their own copies, so removing an item from the library does not remove the original or affect projects that already imported it.

In **Automatic** and **Batch settings**, use **Audio → Add music → Library** to choose an audio file or a video. HaizFlow extracts only the video's audio track. Canceling or selecting a silent video leaves the current music in place. Batch changes take effect only after you choose **Apply**.

Vocal separation uses Demucs according to the app's CPU/GPU mode. Install its matching pack before running it.

Check the source, voice and music tracks on the timeline. Adjust levels and mute tracks as needed to avoid hearing both original and replacement speech.

Import music from a file or supported link. Enable music looping to cover the video, and automatic ducking to lower music under speech. These options are also available in Automatic settings.

## Pause, continue and rerun

**Pause** stops at a point where completed work can be saved. Valid completed results are retained so **Continue** does not need to start everything over.

**Continue** uses the paused run's settings. Choose **Rerun** when you want to process with new settings. Review the confirmation before replacing a tool's current result.

Video-processing status appears in the app status strip. Resource download/install progress stays on the Resource packs page rather than sharing the video strip.

## Preview and export

Video previews in Manual, Automatic, Batch, the Library and subtitle review share the same playback controls: skip by 15 or 30 seconds, adjust playback speed, zoom and enter full screen. In a narrow preview, open **…** for extra controls. Preview speed and zoom do not change the exported video.

### One video source per project

In **Manual**, import or replace the video under **Source**. Projects saved with an older multi-clip timeline open the already assembled video as one source. Their original media and project data are not deleted.

Use **… → Preview quality…** for lighter playback. Recognition and export still use the full-quality source.

### Titles

In **Manual**, use **+ → Add subtitle** on the editor toolbar to insert dialogue in a gap at the playhead. Drag the clip edges to change its duration. Use the subtitle editor's **…** menu to split or merge cues, or choose **This line** when generating voice for a single cue.

Use **+ → Add image**, then choose **From file** or **From Library**, to add an independent image layer without replacing the watermark. Drag the image in the preview to move it. Drag the clip or its edges on the timeline to change its timing. Select the clip to adjust scale, transparency or stacking order.

Use the same **+** menu to insert a picture-in-picture video or an audio clip from a file or the library. Inserted video starts muted; enable its audio in the right panel if needed. Drag the clip edges to trim. For music and sound effects, set each clip's level, fade-in and fade-out independently. Timeline audio is included in both video and WAV exports.

Drag a track by its name or dotted handle and drop anywhere on the destination row in the same group. The insertion line shows where the layer will land; press **Esc** to cancel. Higher visual and mask tracks appear in front. Reordering leaves clip timing and the audio mix unchanged and does not move locked tracks.

Click an image or overlay video in the preview to show its transform frame. Drag the layer to move it, a corner to resize it while keeping the opposite corner fixed, or the round handle above it to rotate. Hold **Alt** when starting a corner drag to resize around the center. The **Transform** panel is available for exact values and transparency.

To animate an image, overlay video or title, seek to the starting time and click the diamond **Add motion keyframe**. Move, resize or rotate it at a different time to add another keyframe; the editor animates between them. Click a diamond on the clip to jump to it, drag left or right, or right-click to enter the exact time. Press **Esc** to cancel a drag. Delete a point with **Delete** while it has focus, from its right-click menu, or with the toolbar diamond when it shows a minus. **Undo** restores a moved or deleted point.

To reconnect a missing overlay or audio file, right-click its clip on the timeline and choose **Locate file…**.

- Press **M** to add a named note marker to the ruler. Click it to seek or right-click to edit or delete it. Notes are not keyframes and do not appear in exports.
- In a single-source project, right-click the source video and choose **Detach audio** to create an independent clip from the current source audio. The original picture no longer plays its embedded sound; recognition, subtitles and dubbing are unchanged. Source audio must be unlocked, without fades, and cover the selected clip.
- In **Manual → Audio**, use **+** to add a file, Library item or link at the playhead. You can select a video from disk or the Library to insert just its audio. Hover over a track speaker for its volume slider when available, or click it to mute the track. To change just one clip, right-click it. The timeline toolbar speaker only mutes preview.
- **Hide source subtitles** lists the automatically detected region and any regions you add. Select **Keep original** on the automatic region to leave the source unchanged. To add a region, choose **+ → Add subtitle region → Blur** or **Patch**. Drag its edges on the timeline to set when it applies. For **Blur**, adjust **Blur strength**; 100% is the original strength. The slider saves on release and takes you to the effect in **Result**. Live blur updates as you drag; effects that need a new preview render update after release. For **Patch**, position the frame and click **Apply**.
- To vary an added audio clip's volume, select it and click the toolbar diamond. Pause at another time within the clip and adjust its volume in **Audio** or the clip's volume popover. After placing the first point on an added mask, seek to another time and move or resize the frame. Blur commits on release; for a background patch, click **Apply** to commit the point. **Compare before / after** opens Source and Result at the same time. Drag a diamond to retime it or right-click to remove it.

Choose **+ → Add title** for a title rather than dialogue. In **Opening titles**, choose a chapter card, cinematic title, movie ticket or another style. Edit the text (for example, **Part 2**) and check the preview, then click **Add to timeline**. **Basic titles** still has simple labels and lower thirds. A range marked with **I** and **O** sets when the title is visible; otherwise it starts at the playhead and lasts up to three seconds. Select a clip on **Titles** to edit it.

Use **Result**, **Source** and **Compare** above the preview to switch views. **Preview speed**, below it, doesn't change the output speed on the project toolbar. Use **Subtitle files** in the left panel to import, export or remove SRT subtitles.

The timeline shows the source video, subtitles and voice, and any additional layers. Open the masking tool to find its row. Use **In / Out** or **I / O** to mark a range. Loop it from the toolbar, or use the **…** menu beside it to clear, export or exclude it. Click the time display on the right to jump to a specific time, or click the zoom percentage to fit the timeline.

Use **Exclude range from export** to cut a section from the **Result** track. The next export joins the kept sections in order. The source file, subtitles and voice stay unchanged on the editing timeline. You can still choose the full video in the export dialog.

To save only the finished audio, choose **Audio mix · WAV** in the Manual export dialog. It follows the selected export range and uses your current audio and speed settings without rendering video.

Review the first caption, speaker changes, music sections and the end of the video. Check fonts, caption placement, watermark and audio levels.

Choose **Export**, quality and destination. Existing files require overwrite confirmation. Save exports outside HaizFlow's managed project folders to keep an independent copy. Export does not automatically run additional AI tools you did not select.

## Social publishing

Add and check Zernio keys in **Settings → API Key**, then choose **Use** for the key you want. A successful check is not a guarantee that a later upload will satisfy platform limits.

Create a publishing project, choose the account and post content, then add local videos or use **Add videos → From projects** to select exported videos or an entire Batch project. In the queue, use **Select** to mark the posts you want to publish, then choose the selected-posts action. Check the destination and items in the confirmation dialog before publishing. Use **Open post** after successful publication to check it.

Platforms and Zernio have their own limits, charges and rules. Ensure you have content rights before publishing.

## Connect an AI agent

Use **Settings → MCP** to connect a compatible agent and keep HaizFlow open. Review permissions before asking it to process, delete or publish. See the [illustrated MCP guide](mcp.md).

## Errors and technical logs

Error notifications show a short explanation. **Details** opens the technical log; **Confirm** or the close button dismisses the notification. Project menus also provide technical logs. Do not share keys, cookies or private media when reporting an issue.

## Related guides

See [Installation](install.md) for resources, API keys, storage and updates. [Help](support.md) covers resource management and contacting support. Keep API keys and private data out of support requests.
