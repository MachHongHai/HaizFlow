# Install HaizFlow

[Home](../README.md) · [User guide](user-guide.md) · [Tiếng Việt](install.vi.md)

## 1. Before you install

Use Windows 10 version 1809 or later, or Windows 11 x64, with at least 16 GB system RAM. An NVIDIA GPU is optional. GPU mode supports compatible 4 GB-class NVIDIA cards when CUDA reports at least 3.5 GiB dedicated VRAM. Shared graphics memory does not count toward this requirement. Internet access is needed to download the app and selected resource packs.

The 16 GB minimum means installed RAM (16 GiB DIMM capacity). Windows may reserve some RAM for hardware. HaizFlow measures installed and OS-usable RAM separately: a 16 GB installation is not rejected merely because Windows exposes about 13–14 GiB. If less than 8 GiB is OS-usable, check the hardware reservation before processing.

For a 16 GB CPU system, choose Whisper Small CPU, HY-MT2 CPU Q4 and OmniVoice CPU. Heavy models run sequentially to reduce memory use; voice generation retains the original model quality and may be slow. Close unnecessary apps, allow Windows to manage the page file and leave enough free disk space on its drive. HaizFlow checks available RAM and Windows commit headroom before each heavy stage. Installed capacity alone does not guarantee that every stage can run under current memory pressure. Saved results remain available when additional memory is needed.

Allow space for the app, packs, source videos and exports. Setup shows the requirement for its application build. Packs have separate requirements and may need temporary space for downloads, extraction or repair.

## 2. Install the app

Open the **[latest release](https://github.com/MachHongHai/HaizFlow/releases/latest)**, then download `HaizFlow-<version>-Setup.exe` under **Assets**. This is the only file needed for a fresh installation. Leave the Core files to the in-app updater.

1. Run the installer you downloaded, select the language and read the terms.
2. Choose an installation folder on a drive with enough free space.
3. Finish setup and open **HaizFlow** using its shortcut or **HaizFlow.exe**.

Python is not required. Do not open resource-pack executables directly or rearrange the application folders.

The current build is unsigned. Windows may show an unknown publisher or block execution. Verify the download source and author-provided SHA-256; do not disable antivirus or dismiss warnings for an unverified file. If your computer policy blocks unsigned applications, contact its administrator.

## 3. Choose CPU or GPU

Open **Settings → General**:

- **CPU:** for computers without a compatible NVIDIA GPU, or when using CPU models.
- **NVIDIA GPU:** for compatible hardware; GPU features also need their matching engine and model packs.

Choose **Apply** and review the project's models before processing. CPU users do not need a CUDA pack. Installing CUDA Toolkit manually is not necessary for the app's packaged engines.

On a 4 GB GPU, start with Whisper Small GPU and HY-MT2 CPU Q4 or a translation API. Whisper Turbo is also available on supported hardware in a lower-memory mode; full HY-MT2 GPU still requires at least 5 GiB VRAM. Choose VieNeu for Vietnamese or a compatible multilingual voice model for other languages. Close unnecessary heavy apps: free RAM/VRAM at the time of processing still matters.

## 4. Install the tools you need

Open **Settings → Resource packs** and choose **Install**:

For Douyin downloads, also install **Douyin browser (Chromium)** in the **Downloads** group. HaizFlow downloads it from the official Chromium source when you choose to install it; video, channel and audio use the same pack.

| Task | Resource |
| --- | --- |
| Speech recognition | Whisper Small or Whisper Turbo, in a supported processing mode |
| Local translation | HY-MT2 CPU or HY-MT2 GPU |
| Vocal separation | Demucs CPU or Demucs GPU, matching the app's mode |
| Original-caption detection | OCR |
| Local voice generation | VieNeu for Vietnamese, or OmniVoice for supported languages, with the matching processing environment |

The app lists the resources needed for each tool. Some resources are shared between packs; **Installed** means that resource is available and ready to use.

Wait for download, verification and installation to finish. **Pause** preserves downloaded data; **Continue** resumes it. The **…** menu provides **Check and repair** and **Remove pack** for resource management. Use these actions rather than manually deleting files inside a pack.

The project has one vocal-separation option, but Demucs has separate CPU/GPU packs. It follows the app's applied mode. Installing its GPU pack does not replace its CPU pack.

## 5. Add API keys only if needed

Local Whisper, HY-MT2, Demucs and OCR do not require translation-service or Zernio keys.

- **Gemini, OpenAI, DeepSeek, OpenRouter or a custom API:** for translation through that service.
- **Zernio:** for social publishing.

Open **Settings → API Key**, select a provider, add and check a key, then choose **Use**. All providers select their active key here. Translation models are selected separately inside each project. See the [API guide](translation-api.md), including compatible local Ollama servers.

Keys are stored in Windows Credential Manager. Never include them in screenshots, public logs or issues. You manage external service accounts and any associated charges.

## 6. Data and updates

Keep independent copies of important source and exported videos. Working data lives in the installation's runtime folder. Use **Move location** in Resource packs to move resource storage; let the operation finish and do not move folders during processing.

If you have HaizFlow **1.0.2 or later**, select **New version** in the app to update without reinstalling. Finish or pause active work, then confirm the download and restart.

Since 1.0.6, when an update includes a new launcher, it is installed after the first normal exit from the updated app. Keep using the usual HaizFlow shortcut rather than opening a versioned Core file directly.

For [1.0.7](https://github.com/MachHongHai/HaizFlow/releases/tag/v1.0.7), the processing packs are **CPU 20** and **NVIDIA CUDA 22**; OCR stays at version **10**. Install pack updates when offered in **Settings → Resource packs**. If a Whisper Small or Whisper Turbo installation previously failed, select **Retry** there after updating HaizFlow. Existing projects and valid model downloads are kept.

## 7. Connect an AI agent (optional)

Open **Settings → MCP** and follow the guide for your agent. Review the enabled permissions and keep HaizFlow open while using it. See the [MCP guide](mcp.md).

## Start using HaizFlow

Follow the [User guide](user-guide.md) to create your first project, edit captions, dub and publish videos. [Help](support.md) covers resource management and contacting support.

**Voice licensing:** the current OmniVoice checkpoint is noncommercial. Read the [license and commercial-use notice](../README.md#license-and-commercial-use) before using it for monetized videos or client work.
