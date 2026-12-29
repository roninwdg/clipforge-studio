/**
 * ClipForge Studio — Automated AI Video Clipping & YouTube Shorts Platform.
 * 
 * Philosophy:
 * - User controls all video & audio media sources.
 * - AI analyzes long-form VODs to find the most entertaining moments.
 * - AI handles editing, smart 9:16 vertical formatting, animated captions, and ducking.
 * - User reviews finished Shorts before publishing.
 * - Robust Google OAuth 2.0 PKCE YouTube publishing.
 */

document.addEventListener("DOMContentLoaded", () => {
  // State
  let currentMode = "parkour"; // "parkour" (Story Maker), "streamer" (AI Stream Clipper), "reddit"
  let currentDuration = 45;
  let currentCaptionStyle = "mrbeast";
  let activeJobId = null;
  let pollInterval = null;

  // Media state
  let uploadedVodFile = null;     // { filepath, filename, duration }
  let currentAnalysisId = null;
  let vodCandidates = [];

  // Robust response reader that prevents "Unexpected token 'I' / Internal Server Error" JSON parse errors
  async function safeFetchJson(res, defaultErrorMsg = "Request failed") {
    const text = await res.text();
    let json = null;
    try {
      json = JSON.parse(text);
    } catch (_) {
      // Non-JSON payload
    }
    if (!res.ok) {
      let errMsg = "";
      if (json) {
        if (typeof json.detail === "string") errMsg = json.detail;
        else if (Array.isArray(json.detail)) errMsg = json.detail.map(d => d.msg || JSON.stringify(d)).join(", ");
        else if (json.error) errMsg = json.error;
        else if (json.message) errMsg = json.message;
      }
      if (!errMsg) {
        errMsg = text.trim() || `${defaultErrorMsg} (HTTP ${res.status})`;
      }
      throw new Error(errMsg);
    }
    return json !== null ? json : {};
  }

  // DOM Elements
  const modeTabs = document.querySelectorAll("#generator-mode-tabs .mode-tab");
  const modeStreamerFields = document.getElementById("mode-streamer-fields");
  const modeParkourFields = document.getElementById("mode-parkour-fields");
  const modeRedditFields = document.getElementById("mode-reddit-fields");
  const toastContainer = document.getElementById("toast-container");
  const btnJumpHistory = document.getElementById("btn-jump-history");
  const historyFilterInput = document.getElementById("history-filter-input");
  const workspaceJobsCount = document.getElementById("workspace-jobs-count");
  const btnShortcutPinterest = document.getElementById("btn-shortcut-pinterest");
  const btnShortcutSfxLib = document.getElementById("btn-shortcut-sfx-lib");

  const generatorForm = document.getElementById("generator-form");
  const btnGenerate = document.getElementById("btn-generate");
  const btnQuickTest = document.getElementById("btn-quick-test");
  const btnOpenMultiDevice = document.getElementById("btn-open-multi-device");
  const modalMultiDevice = document.getElementById("modal-multi-device");
  const btnCloseMultiDevice = document.getElementById("btn-close-multi-device");
  const btnDoneMultiDevice = document.getElementById("btn-done-multi-device");
  const btnCopyDeviceUrl = document.getElementById("btn-copy-device-url");
  const copyDeviceUrlText = document.getElementById("copy-device-url-text");
  const multiDeviceUrl = document.getElementById("multi-device-url");

  // Security & Cloudflare Shield UI Elements
  const btnOpenSecurity = document.getElementById("btn-open-security");
  const modalSecurity = document.getElementById("modal-security");
  const btnCloseSecurity = document.getElementById("btn-close-security");
  const btnDoneSecurity = document.getElementById("btn-done-security");
  const cfShieldBadge = document.getElementById("cf-shield-badge");
  const cfTunnelUrlText = document.getElementById("cf-tunnel-url-text");
  const btnToggleTunnel = document.getElementById("btn-toggle-tunnel");
  const btnToggleTunnelText = document.getElementById("btn-toggle-tunnel-text");
  const btnCopyTunnelUrl = document.getElementById("btn-copy-tunnel-url");
  const btnCopyTunnelText = document.getElementById("btn-copy-tunnel-text");
  const passcodeStatusBadge = document.getElementById("passcode-status-badge");
  const inputSecurityPasscode = document.getElementById("input-security-passcode");
  const btnSavePasscode = document.getElementById("btn-save-passcode");
  const btnRemovePasscode = document.getElementById("btn-remove-passcode");
  const passcodeFeedback = document.getElementById("passcode-feedback");
  const modalPasscodeUnlock = document.getElementById("modal-passcode-unlock");
  const inputUnlockPasscode = document.getElementById("input-unlock-passcode");
  const btnSubmitUnlock = document.getElementById("btn-submit-unlock");
  const unlockFeedback = document.getElementById("unlock-feedback");

  let isTunnelRunning = false;
  let activeTunnelUrl = "";
  let isPasscodeConfigured = false;
  let isAuthenticated = true;
  const btnSampleNow = document.getElementById("btn-sample-now");
  const btnPasteUrl = document.getElementById("btn-paste-url");
  const btnInspectUrl = document.getElementById("btn-inspect-url");

  // VOD UI
  const toggleVodUpload = document.getElementById("toggle-vod-upload");
  const toggleVodUrl = document.getElementById("toggle-vod-url");
  const vodUploadSection = document.getElementById("vod-upload-section");
  const vodUrlSection = document.getElementById("vod-url-section");
  const vodFileInput = document.getElementById("vod-file-input");
  const vodDropzone = document.getElementById("vod-dropzone");
  const vodFileChip = document.getElementById("vod-file-chip");
  const vodFilenameLabel = document.getElementById("vod-filename-label");
  const vodMetaLabel = document.getElementById("vod-meta-label");
  const btnRemoveVodFile = document.getElementById("btn-remove-vod-file");
  const streamerUrlInput = document.getElementById("streamer-url");
  const urlInspectResult = document.getElementById("url-inspect-result");
  const inspectThumbImg = document.getElementById("inspect-thumb-img");
  const inspectTitleLabel = document.getElementById("inspect-title-label");
  const inspectChannelLabel = document.getElementById("inspect-channel-label");

  // VOD Analysis
  const btnAnalyzeVod = document.getElementById("btn-analyze-vod");
  const vodAnalysisCard = document.getElementById("vod-analysis-card");
  const vodAnalysisStage = document.getElementById("vod-analysis-stage");
  const vodAnalysisPct = document.getElementById("vod-analysis-pct");
  const vodAnalysisFill = document.getElementById("vod-analysis-fill");
  const vodCandidatesSection = document.getElementById("vod-candidates-section");
  const vodCandidatesCount = document.getElementById("vod-candidates-count");
  const vodCandidatesList = document.getElementById("vod-candidates-list");
  const btnSelectAllCands = document.getElementById("btn-select-all-cands");
  const btnDeselectAllCands = document.getElementById("btn-deselect-all-cands");
  const btnGenerateSelected = document.getElementById("btn-generate-selected");

  // Options & Dropdowns
  const durationPills = document.querySelectorAll("#duration-pills .pill-btn");
  const captionCards = document.querySelectorAll("#caption-presets .caption-card");
  const voiceSelect = document.getElementById("voice-select");
  const privacySelect = document.getElementById("privacy-select");
  const autoPublishToggle = document.getElementById("auto-publish-toggle");

  // Reddit & Parkour Media Selectors
  const redditBgSelect = document.getElementById("reddit-bg-select");
  const redditMusicSelect = document.getElementById("reddit-music-select");
  const btnUploadRedditBg = document.getElementById("btn-upload-reddit-bg");
  const redditBgFileInput = document.getElementById("reddit-bg-file-input");
  const btnUploadRedditMusic = document.getElementById("btn-upload-reddit-music");
  const redditMusicFileInput = document.getElementById("reddit-music-file-input");

  const parkourBgSelect = document.getElementById("parkour-bg-select");
  const parkourMusicSelect = document.getElementById("parkour-music-select");
  const btnUploadParkourBg = document.getElementById("btn-upload-parkour-bg");
  const parkourBgFileInput = document.getElementById("parkour-bg-file-input");
  const btnUploadParkourMusic = document.getElementById("btn-upload-parkour-music");
  const parkourMusicFileInput = document.getElementById("parkour-music-file-input");

  // Monitor & Preview
  const jobMonitorCard = document.getElementById("job-monitor-card");
  const jobStageLabel = document.getElementById("job-stage-label");
  const jobProgressFill = document.getElementById("job-progress-fill");
  const jobDetailMsg = document.getElementById("job-detail-msg");
  const jobPctLabel = document.getElementById("job-pct-label");
  const btnCancelJob = document.getElementById("btn-cancel-job");

  const playerVideo = document.getElementById("player-video");
  const videoSource = document.getElementById("video-source");
  const playerPlaceholder = document.getElementById("player-placeholder");

  // Metadata Card
  const metadataCard = document.getElementById("metadata-editor-card");
  const metaTitleInput = document.getElementById("meta-title");
  const metaDescInput = document.getElementById("meta-desc");
  const metaTagsInput = document.getElementById("meta-tags");
  const btnPublishNow = document.getElementById("btn-publish-now");
  const btnDownloadVideo = document.getElementById("btn-download-video");

  // History & Status
  const ytStatusPill = document.getElementById("yt-status-pill");
  const ytChannelName = document.getElementById("yt-channel-name");
  const historyTabs = document.querySelectorAll(".hist-tab");
  const tabJobsView = document.getElementById("tab-jobs-view");
  const tabUploadsView = document.getElementById("tab-uploads-view");
  const jobsTbody = document.getElementById("jobs-tbody");
  const uploadsTbody = document.getElementById("uploads-tbody");

  // Settings Modal
  const btnOpenSettings = document.getElementById("btn-open-settings");
  const btnCloseSettings = document.getElementById("btn-close-settings");
  const settingsModal = document.getElementById("settings-modal");
  const btnSaveSettings = document.getElementById("btn-save-settings");
  const btnConnectYt = document.getElementById("btn-connect-yt");
  const btnTestYt = document.getElementById("btn-test-yt");
  const settingYtStatus = document.getElementById("setting-yt-status");

  // Meme Stickers & Sound Effects Elements
  const memeStickerToggle = document.getElementById("meme-sticker-toggle");
  const memeControlsContainer = document.getElementById("meme-controls-container");
  const memeToggleLabel = document.getElementById("meme-toggle-label");
  const stickersGrid = document.getElementById("stickers-grid");
  const sfxSelect = document.getElementById("sfx-select");
  const btnUploadSticker = document.getElementById("btn-upload-sticker");
  const stickerFileInput = document.getElementById("sticker-file-input");
  const btnUploadSfx = document.getElementById("btn-upload-sfx");
  const sfxFileInput = document.getElementById("sfx-file-input");
  const btnPreviewSfx = document.getElementById("btn-preview-sfx");
  const stickerTimingSelect = document.getElementById("sticker-timing-select");
  const customTimingRow = document.getElementById("custom-timing-row");
  const stickerPositionSelect = document.getElementById("sticker-position-select");
  const stickerCustomStart = document.getElementById("sticker-custom-start");
  const stickerCustomDuration = document.getElementById("sticker-custom-duration");
  const stickerSizeSelect = document.getElementById("sticker-size-select");
  const sfxCategorySelect = document.getElementById("sfx-category-select");
  const stickerCycleToggle = document.getElementById("sticker-cycle-toggle");
  const sfxCycleToggle = document.getElementById("sfx-cycle-toggle");
  const musicVolumeSlider = document.getElementById("music-volume-slider");
  const musicVolumeLabel = document.getElementById("music-volume-label");

  // Opening Sticker Tab Elements
  const tabCfgSentenceStickers = document.getElementById("tab-cfg-sentence-stickers");
  const tabCfgOpeningSticker = document.getElementById("tab-cfg-opening-sticker");
  const panelCfgSentenceStickers = document.getElementById("panel-cfg-sentence-stickers");
  const panelCfgOpeningSticker = document.getElementById("panel-cfg-opening-sticker");
  const openingStickerToggle = document.getElementById("opening-sticker-toggle");
  const openingStickersGrid = document.getElementById("opening-stickers-grid");
  const btnUploadOpeningSticker = document.getElementById("btn-upload-opening-sticker");
  const openingStickerFileInput = document.getElementById("opening-sticker-file-input");
  const btnUploadOpeningOnetime = document.getElementById("btn-upload-opening-onetime");
  const openingOnetimeFileInput = document.getElementById("opening-onetime-file-input");
  const openingPreviewCard = document.getElementById("opening-sticker-preview-card");
  const openingPreviewImg = document.getElementById("opening-sticker-preview-img");
  const openingPreviewGifBadge = document.getElementById("opening-sticker-preview-gif-badge");
  const openingPreviewName = document.getElementById("opening-sticker-preview-name");
  const openingPreviewBadge = document.getElementById("opening-sticker-preview-badge");
  const openingPreviewSub = document.getElementById("opening-sticker-preview-sub");
  const btnClearOpeningPreview = document.getElementById("btn-clear-opening-preview");
  const openingStickerDurationSelect = document.getElementById("opening-sticker-duration-select");
  const openingStickerPositionSelect = document.getElementById("opening-sticker-position-select");

  // Meme & Media Library Modal Elements
  const modalMemeLibrary = document.getElementById("modal-meme-library");
  const btnOpenMemeLibrary = document.getElementById("btn-open-meme-library");
  const btnCloseMemeLibrary = document.getElementById("btn-close-meme-library");
  const btnCloseMemeLibraryBtn = document.getElementById("btn-close-meme-library-btn");
  const tabLibStickers = document.getElementById("tab-lib-stickers");
  const tabLibOpeningStickers = document.getElementById("tab-lib-opening-stickers");
  const tabLibSfx = document.getElementById("tab-lib-sfx");
  const tabLibVideos = document.getElementById("tab-lib-videos");
  const tabLibAudio = document.getElementById("tab-lib-audio");
  const libStickersView = document.getElementById("lib-stickers-view");
  const libOpeningStickersView = document.getElementById("lib-opening-stickers-view");
  const libSfxView = document.getElementById("lib-sfx-view");
  const libVideosView = document.getElementById("lib-videos-view");
  const libAudioView = document.getElementById("lib-audio-view");
  const modalStickersList = document.getElementById("modal-stickers-list");
  const modalOpeningStickersList = document.getElementById("modal-opening-stickers-list");
  const modalSfxList = document.getElementById("modal-sfx-list");
  const modalVideosList = document.getElementById("modal-videos-list");
  const modalAudioList = document.getElementById("modal-audio-list");
  const btnModalUploadSticker = document.getElementById("btn-modal-upload-sticker");
  const btnModalUploadOpeningSticker = document.getElementById("btn-modal-upload-opening-sticker");
  const btnModalUploadSfx = document.getElementById("btn-modal-upload-sfx");
  const btnModalUploadVideo = document.getElementById("btn-modal-upload-video");
  const btnModalUploadAudio = document.getElementById("btn-modal-upload-audio");
  const btnManageVideos = document.getElementById("btn-manage-videos");
  const btnManageAudio = document.getElementById("btn-manage-audio");

  // Pinterest & GIF Search Elements
  const pinterestMemeSearchInput = document.getElementById("pinterest-meme-search-input");
  const btnPinterestSearch = document.getElementById("btn-pinterest-search");
  const pinterestSuggestionPills = document.getElementById("pinterest-suggestion-pills");
  const pinterestUrlInput = document.getElementById("pinterest-url-input");
  const btnImportPinUrl = document.getElementById("btn-import-pin-url");
  const pinterestSearchResults = document.getElementById("pinterest-search-results");
  const pinImportStatus = document.getElementById("pin-import-status");
  const pinImportPreview = document.getElementById("pin-import-preview");
  const pinPreviewImg = document.getElementById("pin-preview-img");
  const pinPreviewName = document.getElementById("pin-preview-name");
  const pinPreviewBadge = document.getElementById("pin-preview-badge");
  const pinPreviewMeta = document.getElementById("pin-preview-meta");
  const btnUseImportedPin = document.getElementById("btn-use-imported-pin");

  // Voice Selection Details & Diff Elements
  const voiceDetailsCard = document.getElementById("voice-details-card");
  const vdName = document.getElementById("vd-name");
  const vdDesc = document.getElementById("vd-desc");
  const vdPills = document.getElementById("vd-pills");
  const voiceChangeBanner = document.getElementById("voice-change-banner");

  const publishScheduleToggle = document.getElementById("publish-schedule-toggle");
  const publishScheduleContainer = document.getElementById("publish-schedule-container");
  const publishScheduleDatetime = document.getElementById("publish-schedule-datetime");
  const autoPublishScheduleGroup = document.getElementById("auto-publish-schedule-group");
  const autoPublishDatetime = document.getElementById("auto-publish-datetime");
  const btnPublishLabel = document.getElementById("btn-publish-label");

  let selectedStickerId = "";
  let selectedOpeningStickerId = "";
  let openingStickerOneTime = false;
  let openingStickerOneTimeMeta = null;
  let lastImportedStickerId = "";
  let availableStickers = [];
  let availableOpeningStickers = [];
  let availableSfx = [];
  let sfxPreviewAudio = null;
  let storedMediaCatalog = null;
  let voicesCatalog = {};
  let currentActiveVoiceId = "";

  // -------------------------------------------------------------------------
  // Initialization
  // -------------------------------------------------------------------------

  init();

  async function init() {
    setupEventListeners();
    await Promise.all([
      checkSystemAndChannelStatus(),
      loadVoices(),
      loadAllMediaSources(),
      loadMemeAssets(),
      loadPinterestSuggestions(),
      loadRecentJobs(),
      loadUploadHistory(),
      loadSettings(),
    ]);
    checkOAuthCallbackUrl();
  }

  function setupEventListeners() {
    // Mode Switching
    modeTabs.forEach(tab => {
      tab.addEventListener("click", () => {
        modeTabs.forEach(t => t.classList.remove("active"));
        tab.classList.add("active");
        currentMode = tab.dataset.mode;
        updateModeFields();
      });
    });

    // VOD Source Toggle (Upload vs URL)
    if (toggleVodUpload && toggleVodUrl) {
      toggleVodUpload.addEventListener("click", () => {
        toggleVodUpload.classList.add("active");
        toggleVodUrl.classList.remove("active");
        vodUploadSection.classList.remove("hidden");
        vodUrlSection.classList.add("hidden");
      });
      toggleVodUrl.addEventListener("click", () => {
        toggleVodUrl.classList.add("active");
        toggleVodUpload.classList.remove("active");
        vodUploadSection.classList.add("hidden");
        vodUrlSection.classList.remove("hidden");
      });
    }

    // VOD File Upload Dropzone
    if (vodDropzone && vodFileInput) {
      vodDropzone.addEventListener("click", () => vodFileInput.click());
      vodDropzone.addEventListener("dragover", (e) => {
        e.preventDefault();
        vodDropzone.classList.add("dragover");
      });
      vodDropzone.addEventListener("dragleave", () => vodDropzone.classList.remove("dragover"));
      vodDropzone.addEventListener("drop", (e) => {
        e.preventDefault();
        vodDropzone.classList.remove("dragover");
        if (e.dataTransfer.files.length) {
          uploadVodFile(e.dataTransfer.files[0]);
        }
      });
      vodFileInput.addEventListener("change", (e) => {
        if (e.target.files.length) uploadVodFile(e.target.files[0]);
      });
    }

    if (btnRemoveVodFile) {
      btnRemoveVodFile.addEventListener("click", () => {
        uploadedVodFile = null;
        vodFileChip.classList.add("hidden");
        vodDropzone.classList.remove("hidden");
        vodFileInput.value = "";
      });
    }

    // Inspect URL
    if (btnInspectUrl) {
      btnInspectUrl.addEventListener("click", inspectYouTubeUrl);
    }
    if (btnPasteUrl) {
      btnPasteUrl.addEventListener("click", async () => {
        try {
          const text = await navigator.clipboard.readText();
          if (text) {
            streamerUrlInput.value = text.trim();
            inspectYouTubeUrl();
          }
        } catch {
          alert("Clipboard access not available. Please paste manually.");
        }
      });
    }

    // VOD Analysis Button
    if (btnAnalyzeVod) {
      btnAnalyzeVod.addEventListener("click", runVodAnalysis);
    }

    // Select/Deselect All Candidates
    if (btnSelectAllCands) {
      btnSelectAllCands.addEventListener("click", () => {
        document.querySelectorAll(".cand-checkbox").forEach(cb => cb.checked = true);
        document.querySelectorAll(".vod-candidate-card").forEach(c => c.classList.add("selected"));
      });
    }
    if (btnDeselectAllCands) {
      btnDeselectAllCands.addEventListener("click", () => {
        document.querySelectorAll(".cand-checkbox").forEach(cb => cb.checked = false);
        document.querySelectorAll(".vod-candidate-card").forEach(c => c.classList.remove("selected"));
      });
    }

    // Produce Selected Shorts
    if (btnGenerateSelected) {
      btnGenerateSelected.addEventListener("click", generateSelectedVodClips);
    }

    // Media Upload Handlers for Reddit Mode
    if (btnUploadRedditBg && redditBgFileInput) {
      btnUploadRedditBg.addEventListener("click", () => redditBgFileInput.click());
      redditBgFileInput.addEventListener("change", (e) => {
        if (e.target.files.length) uploadCustomMedia(e.target.files[0], "video", redditBgSelect);
      });
    }
    if (btnUploadRedditMusic && redditMusicFileInput) {
      btnUploadRedditMusic.addEventListener("click", () => redditMusicFileInput.click());
      redditMusicFileInput.addEventListener("change", (e) => {
        if (e.target.files.length) uploadCustomMedia(e.target.files[0], "audio", redditMusicSelect);
      });
    }

    // Media Upload Handlers for Parkour Mode
    if (btnUploadParkourBg && parkourBgFileInput) {
      btnUploadParkourBg.addEventListener("click", () => parkourBgFileInput.click());
      parkourBgFileInput.addEventListener("change", (e) => {
        if (e.target.files.length) uploadCustomMedia(e.target.files[0], "video", parkourBgSelect);
      });
    }
    if (btnUploadParkourMusic && parkourMusicFileInput) {
      btnUploadParkourMusic.addEventListener("click", () => parkourMusicFileInput.click());
      parkourMusicFileInput.addEventListener("change", (e) => {
        if (e.target.files.length) uploadCustomMedia(e.target.files[0], "audio", parkourMusicSelect);
      });
    }

    // Quick tag pills
    document.querySelectorAll(".tag-pill").forEach(pill => {
      pill.addEventListener("click", () => {
        const targetInput = document.getElementById("parkour-topic");
        if (targetInput) targetInput.value = pill.dataset.topic;
      });
    });

    // Duration pills
    durationPills.forEach(pill => {
      pill.addEventListener("click", () => {
        durationPills.forEach(p => p.classList.remove("active"));
        pill.classList.add("active");
        currentDuration = parseInt(pill.dataset.val, 10);
      });
    });

    // Caption Presets
    captionCards.forEach(card => {
      card.addEventListener("click", () => {
        captionCards.forEach(c => c.classList.remove("active"));
        card.classList.add("active");
        currentCaptionStyle = card.dataset.style;
      });
    });

    // Generator Form Submit
    generatorForm.addEventListener("submit", handleFormSubmit);
    btnGenerate.addEventListener("click", handleFormSubmit);

    // Quick Test Mode
    if (btnQuickTest) btnQuickTest.addEventListener("click", triggerTestMode);
    if (btnSampleNow) btnSampleNow.addEventListener("click", triggerTestMode);

    // Cancel Job
    btnCancelJob.addEventListener("click", cancelActiveJob);

    // Publish to YouTube
    btnPublishNow.addEventListener("click", handlePublishToYouTube);

    // History Tabs
    historyTabs.forEach(tab => {
      tab.addEventListener("click", () => {
        historyTabs.forEach(t => t.classList.remove("active"));
        tab.classList.add("active");
        if (tab.dataset.tab === "jobs") {
          tabJobsView.classList.remove("hidden");
          tabUploadsView.classList.add("hidden");
        } else {
          tabJobsView.classList.add("hidden");
          tabUploadsView.classList.remove("hidden");
        }
      });
    });

    // Settings Modal
    btnOpenSettings.addEventListener("click", () => settingsModal.classList.remove("hidden"));
    ytStatusPill.addEventListener("click", () => settingsModal.classList.remove("hidden"));
    btnCloseSettings.addEventListener("click", () => settingsModal.classList.add("hidden"));
    btnSaveSettings.addEventListener("click", saveSettings);
    btnConnectYt.addEventListener("click", startYouTubeOAuthFlow);
    if (btnTestYt) btnTestYt.addEventListener("click", testYouTubeConnection);

    // Meme Stickers & Sound Effects Listeners
    if (memeStickerToggle && memeControlsContainer) {
      memeStickerToggle.addEventListener("change", () => {
        memeControlsContainer.classList.toggle("hidden", !memeStickerToggle.checked);
      });
    }
    if (memeToggleLabel && memeStickerToggle) {
      memeToggleLabel.addEventListener("click", () => {
        memeStickerToggle.checked = !memeStickerToggle.checked;
        memeStickerToggle.dispatchEvent(new Event("change"));
      });
    }
    if (stickerTimingSelect && customTimingRow) {
      stickerTimingSelect.addEventListener("change", () => {
        customTimingRow.classList.toggle("hidden", stickerTimingSelect.value !== "custom");
      });
    }
    if (btnUploadSticker && stickerFileInput) {
      btnUploadSticker.addEventListener("click", () => stickerFileInput.click());
      stickerFileInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files[0]) uploadCustomSticker(e.target.files[0]);
      });
    }
    if (btnModalUploadSticker && stickerFileInput) {
      btnModalUploadSticker.addEventListener("click", () => stickerFileInput.click());
    }
    if (btnUploadSfx && sfxFileInput) {
      btnUploadSfx.addEventListener("click", () => sfxFileInput.click());
      sfxFileInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files[0]) uploadCustomSfx(e.target.files[0]);
      });
    }
    if (btnModalUploadSfx && sfxFileInput) {
      btnModalUploadSfx.addEventListener("click", () => sfxFileInput.click());
    }
    if (btnPreviewSfx && sfxSelect) {
      btnPreviewSfx.addEventListener("click", () => playSfxAudio(sfxSelect.value));
    }
    if (musicVolumeSlider && musicVolumeLabel) {
      musicVolumeSlider.addEventListener("input", () => {
        musicVolumeLabel.textContent = `${musicVolumeSlider.value}%`;
      });
    }
    if (tabCfgSentenceStickers && tabCfgOpeningSticker) {
      tabCfgSentenceStickers.addEventListener("click", () => {
        tabCfgSentenceStickers.classList.add("active");
        tabCfgOpeningSticker.classList.remove("active");
        if (panelCfgSentenceStickers) panelCfgSentenceStickers.classList.remove("hidden");
        if (panelCfgOpeningSticker) panelCfgOpeningSticker.classList.add("hidden");
      });
      tabCfgOpeningSticker.addEventListener("click", () => {
        tabCfgOpeningSticker.classList.add("active");
        tabCfgSentenceStickers.classList.remove("active");
        if (panelCfgOpeningSticker) panelCfgOpeningSticker.classList.remove("hidden");
        if (panelCfgSentenceStickers) panelCfgSentenceStickers.classList.add("hidden");
      });
    }
    if (btnUploadOpeningSticker && openingStickerFileInput) {
      btnUploadOpeningSticker.addEventListener("click", () => openingStickerFileInput.click());
      openingStickerFileInput.addEventListener("change", (e) => {
        if (e.target.files[0]) uploadOpeningSticker(e.target.files[0], false);
      });
    }
    if (btnUploadOpeningOnetime && openingOnetimeFileInput) {
      btnUploadOpeningOnetime.addEventListener("click", () => openingOnetimeFileInput.click());
      openingOnetimeFileInput.addEventListener("change", (e) => {
        if (e.target.files[0]) uploadOpeningSticker(e.target.files[0], true);
      });
    }
    if (btnClearOpeningPreview) {
      btnClearOpeningPreview.addEventListener("click", () => {
        if (openingStickerOneTime) {
          openingStickerOneTime = false;
          openingStickerOneTimeMeta = null;
          selectedOpeningStickerId = availableOpeningStickers.length ? availableOpeningStickers[0].id : "";
          if (!selectedOpeningStickerId && openingStickerToggle) openingStickerToggle.checked = false;
        } else {
          selectedOpeningStickerId = "";
          if (openingStickerToggle) openingStickerToggle.checked = false;
        }
        renderOpeningStickersGrid();
      });
    }
    if (openingStickerDurationSelect) {
      openingStickerDurationSelect.addEventListener("change", () => renderOpeningStickerPreview());
    }
    if (openingStickerPositionSelect) {
      openingStickerPositionSelect.addEventListener("change", () => renderOpeningStickerPreview());
    }
    if (btnModalUploadOpeningSticker && openingStickerFileInput) {
      btnModalUploadOpeningSticker.addEventListener("click", () => openingStickerFileInput.click());
    }
    function switchLibraryTab(targetTab) {
      const tabs = [
        { key: "stickers", btn: tabLibStickers, view: libStickersView },
        { key: "opening_stickers", btn: tabLibOpeningStickers, view: libOpeningStickersView },
        { key: "sfx", btn: tabLibSfx, view: libSfxView },
        { key: "videos", btn: tabLibVideos, view: libVideosView },
        { key: "audio", btn: tabLibAudio, view: libAudioView },
      ];
      tabs.forEach(t => {
        const active = t.key === targetTab;
        if (t.btn) t.btn.classList.toggle("active", active);
        if (t.view) t.view.classList.toggle("hidden", !active);
      });
      if (targetTab === "videos" || targetTab === "audio") {
        loadStoredMediaLibrary();
      }
    }

    if (btnOpenMemeLibrary && modalMemeLibrary) {
      btnOpenMemeLibrary.addEventListener("click", () => {
        modalMemeLibrary.classList.remove("hidden");
        renderModalMemeAssets();
        loadStoredMediaLibrary();
      });
    }
    if (btnShortcutPinterest && modalMemeLibrary) {
      btnShortcutPinterest.addEventListener("click", () => {
        modalMemeLibrary.classList.remove("hidden");
        switchLibraryTab("stickers");
        renderModalMemeAssets();
      });
    }
    if (btnShortcutSfxLib && modalMemeLibrary) {
      btnShortcutSfxLib.addEventListener("click", () => {
        modalMemeLibrary.classList.remove("hidden");
        switchLibraryTab("sfx");
        renderModalMemeAssets();
      });
    }
    if (btnJumpHistory) {
      btnJumpHistory.addEventListener("click", () => {
        const histEl = document.getElementById("history-section");
        if (histEl) histEl.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
    if (historyFilterInput) {
      historyFilterInput.value = "";
      historyFilterInput.addEventListener("input", (e) => {
        if (e && e.isTrusted === false) return;
        const q = historyFilterInput.value.trim().toLowerCase();
        [jobsTbody, uploadsTbody].forEach(tbody => {
          if (!tbody) return;
          Array.from(tbody.querySelectorAll("tr")).forEach(tr => {
            if (tr.querySelector("td[colspan]")) return;
            tr.style.display = !q || tr.textContent.toLowerCase().includes(q) ? "" : "none";
          });
        });
      });
    }
    [settingsModal, modalMemeLibrary, modalMultiDevice, modalSecurity].forEach(modalEl => {
      if (!modalEl) return;
      modalEl.addEventListener("click", (e) => {
        if (e.target === modalEl) modalEl.classList.add("hidden");
      });
    });
    const modalJobPreview = document.getElementById("modal-job-preview");
    const btnCloseJobPreview = document.getElementById("btn-close-job-preview");
    const btnDoneJobPreview = document.getElementById("btn-done-job-preview");
    const closeJobPreviewModal = () => {
      if (!modalJobPreview) return;
      const vid = document.getElementById("job-preview-modal-video");
      if (vid) {
        vid.pause();
        vid.removeAttribute("src");
        vid.load();
      }
      modalJobPreview.classList.add("hidden");
    };
    if (modalJobPreview) {
      modalJobPreview.addEventListener("click", (e) => {
        if (e.target === modalJobPreview) closeJobPreviewModal();
      });
    }
    if (btnCloseJobPreview) btnCloseJobPreview.addEventListener("click", closeJobPreviewModal);
    if (btnDoneJobPreview) btnDoneJobPreview.addEventListener("click", closeJobPreviewModal);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        [settingsModal, modalMemeLibrary, modalMultiDevice, modalSecurity].forEach(m => {
          if (m && !m.classList.contains("hidden")) m.classList.add("hidden");
        });
        closeJobPreviewModal();
      }
    });
    if (btnManageVideos && modalMemeLibrary) {
      btnManageVideos.addEventListener("click", () => {
        modalMemeLibrary.classList.remove("hidden");
        switchLibraryTab("videos");
      });
    }
    if (btnManageAudio && modalMemeLibrary) {
      btnManageAudio.addEventListener("click", () => {
        modalMemeLibrary.classList.remove("hidden");
        switchLibraryTab("audio");
      });
    }
    if (btnModalUploadVideo && parkourBgFileInput) {
      btnModalUploadVideo.addEventListener("click", () => parkourBgFileInput.click());
    }
    if (btnModalUploadAudio && parkourMusicFileInput) {
      btnModalUploadAudio.addEventListener("click", () => parkourMusicFileInput.click());
    }
    if (btnCloseMemeLibrary && modalMemeLibrary) {
      btnCloseMemeLibrary.addEventListener("click", () => modalMemeLibrary.classList.add("hidden"));
    }
    if (btnCloseMemeLibraryBtn && modalMemeLibrary) {
      btnCloseMemeLibraryBtn.addEventListener("click", () => modalMemeLibrary.classList.add("hidden"));
    }
    if (tabLibStickers) tabLibStickers.addEventListener("click", () => switchLibraryTab("stickers"));
    if (tabLibOpeningStickers) tabLibOpeningStickers.addEventListener("click", () => switchLibraryTab("opening_stickers"));
    if (tabLibSfx) tabLibSfx.addEventListener("click", () => switchLibraryTab("sfx"));
    if (tabLibVideos) tabLibVideos.addEventListener("click", () => switchLibraryTab("videos"));
    if (tabLibAudio) tabLibAudio.addEventListener("click", () => switchLibraryTab("audio"));

    if (voiceSelect) {
      voiceSelect.addEventListener("change", () => updateVoiceDetailsUI(true));
    }

    // Multi-Device Access Listeners
    if (btnOpenMultiDevice && modalMultiDevice) {
      btnOpenMultiDevice.addEventListener("click", () => modalMultiDevice.classList.remove("hidden"));
    }
    if (btnCloseMultiDevice && modalMultiDevice) {
      btnCloseMultiDevice.addEventListener("click", () => modalMultiDevice.classList.add("hidden"));
    }
    if (btnDoneMultiDevice && modalMultiDevice) {
      btnDoneMultiDevice.addEventListener("click", () => modalMultiDevice.classList.add("hidden"));
    }
    if (btnCopyDeviceUrl && multiDeviceUrl) {
      btnCopyDeviceUrl.addEventListener("click", async () => {
        const textToCopy = multiDeviceUrl.textContent.trim();
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(textToCopy);
          } else {
            const ta = document.createElement("textarea");
            ta.value = textToCopy;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
          }
          if (copyDeviceUrlText) copyDeviceUrlText.textContent = "Copied to Clipboard!";
          setTimeout(() => {
            if (copyDeviceUrlText) copyDeviceUrlText.textContent = "Copy URL";
          }, 2500);
        } catch (err) {
          prompt("Copy this URL to open on your phone:", textToCopy);
        }
      });
    }

    // Security & Cloudflare Modal Listeners
    if (btnOpenSecurity && modalSecurity) {
      btnOpenSecurity.addEventListener("click", () => {
        modalSecurity.classList.remove("hidden");
        fetchSecurityStatus();
      });
    }
    if (btnCloseSecurity && modalSecurity) {
      btnCloseSecurity.addEventListener("click", () => modalSecurity.classList.add("hidden"));
    }
    if (btnDoneSecurity && modalSecurity) {
      btnDoneSecurity.addEventListener("click", () => modalSecurity.classList.add("hidden"));
    }

    if (btnToggleTunnel) {
      btnToggleTunnel.addEventListener("click", async () => {
        try {
          btnToggleTunnel.disabled = true;
          if (isTunnelRunning) {
            btnToggleTunnelText.textContent = "Stopping...";
            await fetch("/api/security/tunnel/stop", { method: "POST" });
          } else {
            btnToggleTunnelText.textContent = "Connecting to Cloudflare...";
            await fetch("/api/security/tunnel/start", { method: "POST" });
          }
          await fetchSecurityStatus();
        } catch (err) {
          console.error("Tunnel toggle failed:", err);
          showToast(`Cloudflare tunnel error: ${err.message}`, "error");
        } finally {
          btnToggleTunnel.disabled = false;
        }
      });
    }

    if (btnCopyTunnelUrl && cfTunnelUrlText) {
      btnCopyTunnelUrl.addEventListener("click", async () => {
        const textToCopy = activeTunnelUrl || cfTunnelUrlText.textContent.trim();
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(textToCopy);
          } else {
            const ta = document.createElement("textarea");
            ta.value = textToCopy;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
          }
          if (btnCopyTunnelText) btnCopyTunnelText.textContent = "Copied!";
          setTimeout(() => {
            if (btnCopyTunnelText) btnCopyTunnelText.textContent = "Copy Public URL";
          }, 2500);
        } catch (e) {
          prompt("Copy your Cloudflare URL:", textToCopy);
        }
      });
    }

    if (btnSavePasscode && inputSecurityPasscode) {
      btnSavePasscode.addEventListener("click", async () => {
        const newCode = inputSecurityPasscode.value.trim();
        if (!newCode) {
          if (passcodeFeedback) {
            passcodeFeedback.textContent = "Please enter a passcode.";
            passcodeFeedback.style.color = "#ff4757";
          }
          return;
        }
        try {
          btnSavePasscode.disabled = true;
          const res = await fetch("/api/security/set-passcode", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ new_passcode: newCode }),
          });
          const data = await safeFetchJson(res, "Failed to update passcode");
          if (passcodeFeedback) {
            passcodeFeedback.textContent = data.message || "Passcode saved!";
            passcodeFeedback.style.color = "#2ed573";
          }
          inputSecurityPasscode.value = "";
          await fetchSecurityStatus();
        } catch (e) {
          if (passcodeFeedback) {
            passcodeFeedback.textContent = e.message || "Failed to set passcode.";
            passcodeFeedback.style.color = "#ff4757";
          }
        } finally {
          btnSavePasscode.disabled = false;
        }
      });
    }

    if (btnRemovePasscode) {
      btnRemovePasscode.addEventListener("click", async () => {
        if (!confirm("Are you sure you want to remove passcode protection? Anyone on your network or Cloudflare link will have full access.")) {
          return;
        }
        try {
          const res = await fetch("/api/security/set-passcode", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ new_passcode: "" }),
          });
          const data = await safeFetchJson(res, "Failed to remove passcode");
          if (passcodeFeedback) {
            passcodeFeedback.textContent = data.message || "Passcode removed.";
            passcodeFeedback.style.color = "#2ed573";
          }
          await fetchSecurityStatus();
        } catch (e) {
          if (passcodeFeedback) {
            passcodeFeedback.textContent = e.message;
            passcodeFeedback.style.color = "#ff4757";
          }
        }
      });
    }

    if (btnSubmitUnlock && inputUnlockPasscode) {
      btnSubmitUnlock.addEventListener("click", async () => {
        const code = inputUnlockPasscode.value.trim();
        if (!code) return;
        try {
          btnSubmitUnlock.disabled = true;
          if (unlockFeedback) unlockFeedback.textContent = "";
          const res = await fetch("/api/security/verify", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ passcode: code }),
          });
          const data = await res.json();
          if (!res.ok) {
            throw new Error(data.detail || "Incorrect passcode");
          }
          if (modalPasscodeUnlock) modalPasscodeUnlock.classList.add("hidden");
          isAuthenticated = true;
          inputUnlockPasscode.value = "";
          showToast("Studio unlocked successfully!", "success");
        } catch (e) {
          if (unlockFeedback) unlockFeedback.textContent = e.message;
        } finally {
          btnSubmitUnlock.disabled = false;
        }
      });

      inputUnlockPasscode.addEventListener("keydown", (e) => {
        if (e.key === "Enter") btnSubmitUnlock.click();
      });
    }

    // Schedule Upload Event Listeners
    if (autoPublishToggle && autoPublishScheduleGroup) {
      autoPublishToggle.addEventListener("change", () => {
        autoPublishScheduleGroup.classList.toggle("hidden", !autoPublishToggle.checked);
      });
    }

    if (publishScheduleToggle && publishScheduleContainer) {
      publishScheduleToggle.addEventListener("change", () => {
        const isScheduled = publishScheduleToggle.checked;
        publishScheduleContainer.classList.toggle("hidden", !isScheduled);
        if (btnPublishLabel) {
          btnPublishLabel.textContent = isScheduled ? "Schedule YouTube Upload" : "Publish to YouTube Channel";
        }
        if (isScheduled && publishScheduleDatetime && !publishScheduleDatetime.value) {
          // Default to tomorrow at 18:00
          const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000);
          tomorrow.setHours(18, 0, 0, 0);
          const tzOffset = tomorrow.getTimezoneOffset() * 60000;
          publishScheduleDatetime.value = new Date(tomorrow.getTime() - tzOffset).toISOString().slice(0, 16);
        }
      });
    }
  }

  function updateModeFields() {
    if (modeStreamerFields) modeStreamerFields.classList.toggle("hidden", currentMode !== "streamer");
    if (modeParkourFields) modeParkourFields.classList.toggle("hidden", currentMode !== "parkour" && currentMode !== "story");
    if (modeRedditFields) modeRedditFields.classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Media Upload & Source Management
  // -------------------------------------------------------------------------

  async function uploadVodFile(file) {
    if (!file) return;
    try {
      vodDropzone.innerHTML = `<span class="material-icons-round upload-icon">hourglass_top</span><span class="upload-text">Uploading & analyzing ${file.name}...</span>`;

      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch("/api/media/upload-video", {
        method: "POST",
        body: formData,
      });

      const data = await safeFetchJson(res, "Video upload failed");
      uploadedVodFile = data;

      vodDropzone.classList.add("hidden");
      vodFileChip.classList.remove("hidden");
      vodFilenameLabel.textContent = data.filename;
      vodMetaLabel.textContent = `(${Math.round(data.duration)}s • ${data.resolution})`;
      
      // Auto-preview in player
      if (data.preview_url) {
        playerPlaceholder.classList.add("hidden");
        videoSource.src = data.preview_url;
        playerVideo.load();
      }

      await Promise.all([loadAllMediaSources(), loadStoredMediaLibrary()]);
    } catch (e) {
      alert(`Upload error: ${e.message}`);
      vodDropzone.innerHTML = `<span class="material-icons-round upload-icon">cloud_upload</span><span class="upload-text">Click or drag & drop long VOD recording</span><span class="upload-sub">Supports MP4, MOV, WEBM</span>`;
    }
  }

  async function uploadCustomMedia(file, type, targetSelect) {
    if (!file) return;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const endpoint = type === "video" ? "/api/media/upload-video" : "/api/media/upload-audio";

      const res = await fetch(endpoint, {
        method: "POST",
        body: formData,
      });

      const data = await safeFetchJson(res, `${type} upload failed`);
      showToast(`Uploaded ${type}: ${data.filename}`, "success");
      await Promise.all([loadAllMediaSources(), loadStoredMediaLibrary()]);

      if (targetSelect) {
        targetSelect.value = data.filename;
      }
    } catch (e) {
      showToast(`Upload error: ${e.message}`, "error");
    }
  }

  async function inspectYouTubeUrl() {
    const url = streamerUrlInput.value.trim();
    if (!url) return;

    btnInspectUrl.disabled = true;
    btnInspectUrl.textContent = "Checking...";

    try {
      const res = await fetch("/api/media/inspect-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });

      const data = await res.json();
      if (data.valid) {
        urlInspectResult.classList.remove("hidden");
        if (data.thumbnail) inspectThumbImg.src = data.thumbnail;
        inspectTitleLabel.textContent = data.title;
        inspectChannelLabel.textContent = `${data.channel} • ${Math.round(data.duration)}s`;
      } else {
        urlInspectResult.classList.add("hidden");
        alert(`${data.error}\n\nTip: ${data.suggestion}`);
      }
    } catch (e) {
      alert(`URL inspection error: ${e.message}`);
    } finally {
      btnInspectUrl.disabled = false;
      btnInspectUrl.textContent = "Inspect";
    }
  }

  async function loadAllMediaSources() {
    try {
      const res = await fetch("/api/media/sources", { cache: "no-store" });
      const sources = await res.json();

      // Populate Reddit Background select
      if (redditBgSelect) {
        const curVal = redditBgSelect.value;
        redditBgSelect.innerHTML = "";

        // User uploaded videos
        if (sources.user_videos && sources.user_videos.length) {
          const optGroup = document.createElement("optgroup");
          optGroup.label = "My Uploaded Videos";
          sources.user_videos.forEach(v => {
            const opt = document.createElement("option");
            opt.value = v.filename;
            opt.textContent = `${v.filename} (${Math.round(v.duration)}s)`;
            optGroup.appendChild(opt);
          });
          redditBgSelect.appendChild(optGroup);
        }

        // Library backgrounds
        const libGroup = document.createElement("optgroup");
        libGroup.label = "Clean Ambient Backgrounds";
        sources.library_backgrounds.forEach(bg => {
          const opt = document.createElement("option");
          opt.value = bg.id;
          opt.textContent = `${bg.name} (Looping)`;
          libGroup.appendChild(opt);
        });
        redditBgSelect.appendChild(libGroup);
        if (curVal) redditBgSelect.value = curVal;
      }

      // Populate Reddit Music select
      if (redditMusicSelect) {
        populateAudioSelect(redditMusicSelect, sources);
      }

      // Populate Parkour selects
      if (parkourBgSelect) {
        const curVal = parkourBgSelect.value;
        parkourBgSelect.innerHTML = "";
        if (sources.user_videos && sources.user_videos.length) {
          const optGroup = document.createElement("optgroup");
          optGroup.label = "My Parkour / Gameplay Footage";
          sources.user_videos.forEach(v => {
            const opt = document.createElement("option");
            opt.value = v.filename;
            opt.textContent = `${v.filename} (${Math.round(v.duration)}s)`;
            optGroup.appendChild(opt);
          });
          parkourBgSelect.appendChild(optGroup);
        }
        const libGroup = document.createElement("optgroup");
        libGroup.label = "Stock Footage";
        sources.library_backgrounds.forEach(bg => {
          const opt = document.createElement("option");
          opt.value = bg.id;
          opt.textContent = `${bg.name} (1080x1920)`;
          libGroup.appendChild(opt);
        });
        parkourBgSelect.appendChild(libGroup);
        if (curVal) parkourBgSelect.value = curVal;
      }

      if (parkourMusicSelect) {
        populateAudioSelect(parkourMusicSelect, sources);
      }

    } catch (e) {
      console.warn("Could not load media sources:", e);
    }
  }

  function populateAudioSelect(selectEl, sources) {
    const curVal = selectEl.value;
    selectEl.innerHTML = "";

    const noneOpt = document.createElement("option");
    noneOpt.value = "none";
    noneOpt.textContent = "No Music (Speech Only)";
    selectEl.appendChild(noneOpt);

    if (sources.user_audio && sources.user_audio.length) {
      const optGroup = document.createElement("optgroup");
      optGroup.label = "My Uploaded Audio";
      sources.user_audio.forEach(a => {
        const opt = document.createElement("option");
        opt.value = a.filename;
        opt.textContent = `${a.filename} (${Math.round(a.duration)}s)`;
        optGroup.appendChild(opt);
      });
      selectEl.appendChild(optGroup);
    }

    const libGroup = document.createElement("optgroup");
    libGroup.label = "Royalty-Free Music Library";
    sources.library_music.forEach(m => {
      if (m.id !== "none") {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = `${m.name} (Ducked -18dB)`;
        libGroup.appendChild(opt);
      }
    });
    selectEl.appendChild(libGroup);

    if (curVal) selectEl.value = curVal;
  }

  // -------------------------------------------------------------------------
  // Meme Stickers & Sound Effects Asset Management
  // -------------------------------------------------------------------------

  async function loadMemeAssets(scope = "all") {
    try {
      if (scope === "stickers") {
        const stkRes = await fetch("/api/stickers", { cache: "no-store" });
        availableStickers = await stkRes.json();
        renderStickersGrid();
        return;
      }
      if (scope === "sfx") {
        const sfxRes = await fetch("/api/sfx", { cache: "no-store" });
        availableSfx = await sfxRes.json();
        populateSfxSelect();
        return;
      }

      if (scope === "opening_stickers") {
        const opRes = await fetch("/api/opening-stickers", { cache: "no-store" });
        availableOpeningStickers = await opRes.json();
        renderOpeningStickersGrid();
        return;
      }

      const [stkRes, opRes, sfxRes] = await Promise.all([
        fetch("/api/stickers", { cache: "no-store" }),
        fetch("/api/opening-stickers", { cache: "no-store" }),
        fetch("/api/sfx", { cache: "no-store" }),
      ]);
      availableStickers = await stkRes.json();
      availableOpeningStickers = await opRes.json();
      availableSfx = await sfxRes.json();

      renderStickersGrid();
      renderOpeningStickersGrid();
      populateSfxSelect();
    } catch (e) {
      console.warn("Could not load meme assets:", e);
    }
  }

  function renderStickersGrid() {
    if (!stickersGrid) return;
    stickersGrid.innerHTML = "";

    if (!availableStickers || availableStickers.length === 0) {
      const emptyBox = document.createElement("div");
      emptyBox.className = "empty-stickers-box";
      emptyBox.style.cssText = "grid-column: 1 / -1; padding: 1.25rem; text-align: center; border: 1px dashed var(--border); border-radius: 8px; background: rgba(255,255,255,0.02);";
      emptyBox.innerHTML = `
        <span class="material-icons-round" style="font-size: 26px; color: var(--accent); display: block; margin: 0 auto 0.35rem;">add_photo_alternate</span>
        <div style="font-size: 0.85rem; font-weight: 600; margin-bottom: 0.2rem;">No Custom Stickers Added Yet</div>
        <div style="font-size: 0.75rem; color: var(--text-dim); margin-bottom: 0.65rem;">Upload your own meme pictures (PNG, JPG, GIF, WEBP) to overlay them on your Shorts.</div>
        <button type="button" class="btn btn-secondary btn-sm" id="btn-empty-upload-sticker">
          <span class="material-icons-round" style="font-size: 14px;">upload</span> Upload Custom Picture
        </button>
      `;
      const upBtn = emptyBox.querySelector("#btn-empty-upload-sticker");
      if (upBtn && stickerFileInput) {
        upBtn.addEventListener("click", () => stickerFileInput.click());
      }
      stickersGrid.appendChild(emptyBox);
      selectedStickerId = "";
      return;
    }

    if (!selectedStickerId || !availableStickers.some(s => s.id === selectedStickerId)) {
      selectedStickerId = availableStickers[0].id;
    }

    availableStickers.forEach(stk => {
      const tile = document.createElement("div");
      tile.className = "sticker-tile" + (stk.id === selectedStickerId ? " active" : "");
      tile.dataset.stickerId = stk.id;
      tile.title = stk.name;

      tile.innerHTML = `
        <div style="position: relative; width: 100%; display: flex; justify-content: center;">
          <img class="sticker-thumb" src="${stk.url}" alt="${escapeHtml(stk.name)}" loading="lazy">
          ${stk.is_gif ? '<span style="position: absolute; top: -2px; right: 2px; background: #ff4757; color: #fff; font-size: 8px; font-weight: 800; padding: 1px 4px; border-radius: 3px; letter-spacing: 0.5px; box-shadow: 0 2px 4px rgba(0,0,0,0.4);">GIF</span>' : ''}
        </div>
        <span class="sticker-label">${escapeHtml(stk.name)}</span>
      `;

      tile.addEventListener("click", () => {
        document.querySelectorAll(".sticker-tile").forEach(t => t.classList.remove("active"));
        tile.classList.add("active");
        selectedStickerId = stk.id;
      });

      stickersGrid.appendChild(tile);
    });
  }

  function renderOpeningStickersGrid() {
    if (!openingStickersGrid) return;
    openingStickersGrid.innerHTML = "";
    if (!availableOpeningStickers || availableOpeningStickers.length === 0) {
      openingStickersGrid.innerHTML = `
        <div class="empty-stickers-box" style="grid-column: 1 / -1; text-align: center; padding: 1.1rem; border: 1px dashed rgba(255,255,255,0.14); border-radius: 10px;">
          <p class="form-hint" style="margin: 0;">No saved opening stickers yet. Use <strong>Save to Opening Folder</strong> or <strong>One-Time Upload</strong> above.</p>
        </div>
      `;
      if (!openingStickerOneTime) selectedOpeningStickerId = "";
      renderOpeningStickerPreview();
      return;
    }

    if (!openingStickerOneTime && (!selectedOpeningStickerId || !availableOpeningStickers.some(s => s.id === selectedOpeningStickerId))) {
      selectedOpeningStickerId = availableOpeningStickers[0].id;
    }

    availableOpeningStickers.forEach(stk => {
      const tile = document.createElement("div");
      const isSelected = !openingStickerOneTime && stk.id === selectedOpeningStickerId;
      tile.className = "sticker-tile" + (isSelected ? " active" : "");
      tile.dataset.openingStickerId = stk.id;
      tile.title = stk.name;
      tile.innerHTML = `
        <div style="position: relative; width: 100%; display: flex; justify-content: center;">
          <img class="sticker-thumb" src="${stk.url}" alt="${escapeHtml(stk.name)}" loading="lazy">
          ${stk.is_gif ? '<span style="position: absolute; top: -2px; right: 2px; background: #ff4757; color: #fff; font-size: 8px; font-weight: 800; padding: 1px 4px; border-radius: 3px;">GIF</span>' : ''}
        </div>
        <span class="sticker-label">${escapeHtml(stk.name)}</span>
      `;
      tile.addEventListener("click", () => {
        openingStickerOneTime = false;
        openingStickerOneTimeMeta = null;
        selectedOpeningStickerId = stk.id;
        if (openingStickerToggle) openingStickerToggle.checked = true;
        renderOpeningStickersGrid();
      });
      openingStickersGrid.appendChild(tile);
    });
    renderOpeningStickerPreview();
  }

  function renderOpeningStickerPreview() {
    if (!openingPreviewCard) return;

    let active = null;
    if (openingStickerOneTime && openingStickerOneTimeMeta && selectedOpeningStickerId) {
      active = {
        url: openingStickerOneTimeMeta.url,
        name: openingStickerOneTimeMeta.name || selectedOpeningStickerId,
        is_gif: Boolean(openingStickerOneTimeMeta.is_gif),
        badge: "One-Time (Won't Be Saved)",
      };
    } else if (selectedOpeningStickerId) {
      const found = availableOpeningStickers.find(s => s.id === selectedOpeningStickerId);
      if (found) {
        active = {
          url: found.url,
          name: found.name || found.filename || found.id,
          is_gif: Boolean(found.is_gif),
          badge: "Opening Folder",
        };
      }
    }

    if (!active || !active.url) {
      openingPreviewCard.classList.add("hidden");
      if (openingPreviewImg) openingPreviewImg.src = "";
      return;
    }

    if (openingPreviewImg) {
      openingPreviewImg.src = active.url;
      openingPreviewImg.alt = active.name;
    }
    if (openingPreviewGifBadge) {
      openingPreviewGifBadge.classList.toggle("hidden", !active.is_gif);
    }
    if (openingPreviewName) {
      openingPreviewName.textContent = active.name;
      openingPreviewName.title = active.name;
    }
    if (openingPreviewBadge) {
      openingPreviewBadge.textContent = active.badge;
    }
    if (openingPreviewSub) {
      const durVal = openingStickerDurationSelect ? openingStickerDurationSelect.value : "1.0";
      const posLabel = openingStickerPositionSelect && openingStickerPositionSelect.selectedOptions[0]
        ? openingStickerPositionSelect.selectedOptions[0].textContent
        : "Top Center";
      openingPreviewSub.textContent = `0.0s hook • ${durVal}s • ${posLabel}`;
    }
    openingPreviewCard.classList.remove("hidden");
  }

  async function uploadOpeningSticker(file, oneTime = false) {
    if (!file) return;
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("one_time", oneTime ? "true" : "false");

      const res = await fetch("/api/opening-stickers/upload", {
        method: "POST",
        body: formData,
      });
      const data = await safeFetchJson(res, "Failed to upload opening sticker");
      selectedOpeningStickerId = data.filename;
      openingStickerOneTime = Boolean(data.one_time);
      if (openingStickerToggle) openingStickerToggle.checked = true;

      if (openingStickerOneTime) {
        openingStickerOneTimeMeta = {
          url: `${data.url}?t=${Date.now()}`,
          name: data.name || data.filename,
          is_gif: Boolean(data.is_gif),
        };
        renderOpeningStickersGrid();
        showToast(`One-time opening sticker ready: ${data.name}`, "success");
      } else {
        openingStickerOneTimeMeta = null;
        await loadMemeAssets("opening_stickers");
        renderModalMemeAssets();
        showToast(`Saved to opening stickers folder: ${data.name}`, "success");
      }
    } catch (e) {
      showToast(`Upload error: ${e.message}`, "error");
    } finally {
      if (openingStickerFileInput) openingStickerFileInput.value = "";
      if (openingOnetimeFileInput) openingOnetimeFileInput.value = "";
    }
  }

  async function deleteOpeningSticker(filename, cardEl = null) {
    if (cardEl && cardEl.parentNode) cardEl.remove();
    availableOpeningStickers = availableOpeningStickers.filter(s => s.id !== filename && s.filename !== filename);
    if (!openingStickerOneTime && selectedOpeningStickerId === filename) {
      selectedOpeningStickerId = availableOpeningStickers.length ? availableOpeningStickers[0].id : "";
    }
    renderOpeningStickersGrid();
    try {
      await fetch(`/api/opening-stickers/${encodeURIComponent(filename)}`, { method: "DELETE" });
      await loadMemeAssets("opening_stickers");
      renderModalMemeAssets();
    } catch (e) {
      showToast(`Delete error: ${e.message}`, "error");
    }
  }

  function populateSfxSelect() {
    if (!sfxSelect) return;
    const prevVal = sfxSelect.value;
    sfxSelect.innerHTML = "";

    availableSfx.forEach(sfx => {
      const opt = document.createElement("option");
      opt.value = sfx.id;
      opt.textContent = sfx.name;
      sfxSelect.appendChild(opt);
    });

    const hasPrev = prevVal && availableSfx.some(s => s.id === prevVal);
    if (hasPrev) {
      sfxSelect.value = prevVal;
    } else if (availableSfx.some(s => s.id === "vine_boom.mp3")) {
      sfxSelect.value = "vine_boom.mp3";
    } else if (availableSfx.length > 0) {
      sfxSelect.value = availableSfx[0].id;
    }
  }

  function playSfxAudio(sfxId) {
    if (!sfxId || sfxId === "none") return;
    if (sfxPreviewAudio) {
      sfxPreviewAudio.pause();
      sfxPreviewAudio.currentTime = 0;
    }
    sfxPreviewAudio = new Audio(`/api/sfx/file/${encodeURIComponent(sfxId)}?t=${Date.now()}`);
    sfxPreviewAudio.volume = 0.70;
    sfxPreviewAudio.play().catch(e => console.warn("Failed playing SFX preview:", e));
  }

  async function uploadCustomSticker(file) {
    if (!file) return;
    try {
      if (btnUploadSticker) btnUploadSticker.disabled = true;
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch("/api/stickers/upload", {
        method: "POST",
        body: formData,
      });
      const data = await safeFetchJson(res, "Failed to upload sticker");
      selectedStickerId = data.filename;
      lastImportedStickerId = data.filename;
      await loadMemeAssets("stickers");
      renderModalMemeAssets();
      showToast(`Sticker uploaded: ${data.name}`, "success");
    } catch (e) {
      showToast(`Upload error: ${e.message}`, "error");
    } finally {
      if (btnUploadSticker) btnUploadSticker.disabled = false;
      if (stickerFileInput) stickerFileInput.value = "";
    }
  }

  async function uploadCustomSfx(file) {
    if (!file) return;
    try {
      if (btnUploadSfx) btnUploadSfx.disabled = true;
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch("/api/sfx/upload", {
        method: "POST",
        body: formData,
      });
      const data = await safeFetchJson(res, "Failed to upload SFX");
      await loadMemeAssets("sfx");
      if (sfxSelect) sfxSelect.value = data.filename;
      renderModalMemeAssets();
      showToast(`Sound effect uploaded: ${data.name}`, "success");
    } catch (e) {
      showToast(`Upload error: ${e.message}`, "error");
    } finally {
      if (btnUploadSfx) btnUploadSfx.disabled = false;
      if (sfxFileInput) sfxFileInput.value = "";
    }
  }

  function renderModalMemeAssets() {
    if (modalStickersList) {
      modalStickersList.innerHTML = "";
      if (!availableStickers || availableStickers.length === 0) {
        modalStickersList.innerHTML = `
          <div style="grid-column: 1 / -1; padding: 1.5rem; text-align: center; color: var(--text-dim); font-size: 0.85rem;">
            No meme stickers in library yet. Upload a picture/GIF or import a Pinterest meme above.
          </div>
        `;
      } else {
        availableStickers.forEach(stk => {
          const isNew = lastImportedStickerId && stk.id === lastImportedStickerId;
          const card = document.createElement("div");
          card.className = "modal-asset-card" + (isNew ? " highlight-imported" : "");
          card.dataset.stickerId = stk.id;
          card.innerHTML = `
            <div style="position: relative; width: 100%; display: flex; justify-content: center;">
              <img class="sticker-thumb" src="${stk.url}" alt="${escapeHtml(stk.name)}">
              ${stk.is_gif ? '<span style="position: absolute; top: -2px; right: 2px; background: #ff4757; color: #fff; font-size: 8px; font-weight: 800; padding: 1px 4px; border-radius: 3px; letter-spacing: 0.5px; box-shadow: 0 2px 4px rgba(0,0,0,0.4);">GIF</span>' : ''}
            </div>
            <div class="modal-asset-name">${escapeHtml(stk.name)}</div>
            <span class="modal-asset-badge">${isNew ? "Just Imported ✓" : (stk.is_custom ? "Custom / Imported" : "Preset")}</span>
            <button type="button" class="modal-asset-del" title="Remove sticker immediately">&times;</button>
          `;
          card.addEventListener("click", () => {
            selectedStickerId = stk.id;
            renderStickersGrid();
          });
          const delBtn = card.querySelector(".modal-asset-del");
          if (delBtn) {
            delBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              deleteCustomSticker(stk.filename || stk.id, card);
            });
          }
          modalStickersList.appendChild(card);
        });
      }
    }

    if (modalOpeningStickersList) {
      modalOpeningStickersList.innerHTML = "";
      if (!availableOpeningStickers || availableOpeningStickers.length === 0) {
        modalOpeningStickersList.innerHTML = `
          <div style="grid-column: 1 / -1; padding: 1.5rem; text-align: center; color: var(--text-dim); font-size: 0.85rem;">
            No saved opening stickers yet. Upload one to store it in <code>data/uploads/opening_stickers</code>.
          </div>
        `;
      } else {
        availableOpeningStickers.forEach(stk => {
          const card = document.createElement("div");
          card.className = "modal-asset-card";
          card.innerHTML = `
            <div style="position: relative; width: 100%; display: flex; justify-content: center;">
              <img class="sticker-thumb" src="${stk.url}" alt="${escapeHtml(stk.name)}">
              ${stk.is_gif ? '<span style="position: absolute; top: -2px; right: 2px; background: #ff4757; color: #fff; font-size: 8px; font-weight: 800; padding: 1px 4px; border-radius: 3px;">GIF</span>' : ''}
            </div>
            <div class="modal-asset-name">${escapeHtml(stk.name)}</div>
            <span class="modal-asset-badge">Opening Folder</span>
            <button type="button" class="modal-asset-del" title="Remove opening sticker">&times;</button>
          `;
          card.addEventListener("click", () => {
            openingStickerOneTime = false;
            openingStickerOneTimeMeta = null;
            selectedOpeningStickerId = stk.id;
            if (openingStickerToggle) openingStickerToggle.checked = true;
            renderOpeningStickersGrid();
          });
          const delBtn = card.querySelector(".modal-asset-del");
          if (delBtn) {
            delBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              deleteOpeningSticker(stk.filename || stk.id, card);
            });
          }
          modalOpeningStickersList.appendChild(card);
        });
      }
    }

    if (modalSfxList) {
      modalSfxList.innerHTML = "";
      const sfxItems = availableSfx.filter(s => s.id !== "none");
      if (!sfxItems.length) {
        modalSfxList.innerHTML = `
          <div style="padding: 1.2rem; text-align: center; color: var(--text-dim); font-size: 0.85rem;">
            No sound effects in library. Search Myinstants above or upload your own MP3/WAV audio.
          </div>
        `;
      } else {
        sfxItems.forEach(sfx => {
          const row = document.createElement("div");
          row.className = "sfx-item-row";
          row.dataset.sfxId = sfx.id;
          row.innerHTML = `
            <div class="sfx-info">
              <button type="button" class="btn btn-secondary btn-xs btn-sfx-play" title="Play Sound">
                <span class="material-icons-round" style="font-size: 14px;">play_arrow</span>
              </button>
              <div>
                <div class="sfx-title">${escapeHtml(sfx.name)}</div>
                <span class="modal-asset-badge">${sfx.is_custom ? "Custom / Imported" : "Preset"}</span>
              </div>
            </div>
            <button type="button" class="btn btn-danger btn-xs btn-sfx-del" title="Permanently delete sound effect">
              <span class="material-icons-round" style="font-size: 13px;">delete</span> Delete
            </button>
          `;
          const playBtn = row.querySelector(".btn-sfx-play");
          if (playBtn) {
            playBtn.addEventListener("click", () => playSfxAudio(sfx.id));
          }
          const delBtn = row.querySelector(".btn-sfx-del");
          if (delBtn) {
            delBtn.addEventListener("click", () => {
              if (confirm(`Permanently delete sound effect "${sfx.name}" from your library?`)) {
                deleteCustomSfx(sfx.filename || sfx.id, row);
              }
            });
          }
          modalSfxList.appendChild(row);
        });
      }
    }
  }

  async function deleteCustomSticker(filename, cardEl = null) {
    // Instant optimistic UI removal so deletion feels instantaneous across modal & timeline/grid
    const prevStickers = [...availableStickers];
    const prevSelected = selectedStickerId;

    if (cardEl && cardEl.parentNode) {
      cardEl.remove();
    }
    availableStickers = availableStickers.filter(s => s.filename !== filename && s.id !== filename);
    if (selectedStickerId === filename) {
      selectedStickerId = availableStickers.length > 0 ? availableStickers[0].id : "";
    }
    if (lastImportedStickerId === filename) {
      lastImportedStickerId = "";
      if (pinImportPreview) pinImportPreview.classList.add("hidden");
    }
    renderStickersGrid();
    if (!cardEl) {
      renderModalMemeAssets();
    }

    try {
      const res = await fetch(`/api/stickers/${encodeURIComponent(filename)}`, { method: "DELETE" });
      if (!res.ok && res.status !== 404) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || "Failed to delete sticker");
      }
      // Re-sync silently without blocking SFX
      await loadMemeAssets("stickers");
      renderModalMemeAssets();
    } catch (e) {
      // Roll back cleanly if deletion failed (e.g. active render lock)
      availableStickers = prevStickers;
      selectedStickerId = prevSelected;
      renderStickersGrid();
      renderModalMemeAssets();
      alert(`Delete error: ${e.message}`);
    }
  }

  async function deleteCustomSfx(filename, rowEl = null) {
    // Stop audio preview immediately if active
    if (sfxPreviewAudio) {
      sfxPreviewAudio.pause();
      sfxPreviewAudio.currentTime = 0;
    }

    const prevSfx = [...availableSfx];
    if (rowEl && rowEl.parentNode) {
      rowEl.remove();
    }
    availableSfx = availableSfx.filter(s => s.filename !== filename && s.id !== filename);
    populateSfxSelect();

    try {
      const res = await fetch(`/api/sfx/${encodeURIComponent(filename)}`, { method: "DELETE" });
      await safeFetchJson(res, "Failed to delete sound effect");
      await loadMemeAssets("sfx");
      renderModalMemeAssets();
    } catch (e) {
      // Roll back if error (such as 409 active job conflict)
      availableSfx = prevSfx;
      populateSfxSelect();
      renderModalMemeAssets();
      alert(`Could not delete sound effect: ${e.message}`);
    }
  }

  // -------------------------------------------------------------------------
  // Stored Media Library Manager (Videos, Music, Audio, Safe Reference Check)
  // -------------------------------------------------------------------------

  function formatFileSize(bytes) {
    if (!bytes || bytes <= 0) return "0 KB";
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  async function loadStoredMediaLibrary() {
    try {
      const res = await fetch("/api/media/library", { cache: "no-store" });
      storedMediaCatalog = await res.json();
      renderStoredMediaLibrary();
    } catch (e) {
      console.warn("Could not load stored media library:", e);
    }
  }

  function renderStoredMediaLibrary() {
    if (!storedMediaCatalog) return;

    if (modalVideosList) {
      modalVideosList.innerHTML = "";
      const videos = storedMediaCatalog.videos || [];
      if (!videos.length) {
        modalVideosList.innerHTML = `<div style="padding: 1.2rem; text-align: center; color: var(--text-dim); font-size: 0.85rem;">No stored videos found.</div>`;
      } else {
        videos.forEach(item => {
          const row = document.createElement("div");
          row.className = "sfx-item-row";
          const usedCount = (item.used_by || []).length;
          const usedNames = (item.used_by || []).slice(0, 3).map(u => u.title).join(", ");
          const usageBadge = item.active_in_use
            ? `<span class="badge badge-warning" style="font-size: 0.65rem;" title="${escapeHtml(usedNames)}">In Active Job</span>`
            : (usedCount > 0
              ? `<span class="badge badge-accent" style="font-size: 0.65rem;" title="Referenced by: ${escapeHtml(usedNames)}">Used in ${usedCount} project(s)</span>`
              : `<span class="modal-asset-badge">Unused</span>`);

          row.innerHTML = `
            <div class="sfx-info" style="min-width: 0; flex: 1;">
              <button type="button" class="btn btn-secondary btn-xs btn-vid-preview" title="Preview in player">
                <span class="material-icons-round" style="font-size: 14px;">play_arrow</span>
              </button>
              <div style="min-width: 0;">
                <div class="sfx-title" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(item.name)}</div>
                <div style="display: flex; align-items: center; gap: 0.35rem; flex-wrap: wrap; margin-top: 2px;">
                  <span class="modal-asset-badge">${escapeHtml(item.category_label)}</span>
                  <span class="modal-asset-badge">${formatFileSize(item.size_bytes)}</span>
                  ${item.duration ? `<span class="modal-asset-badge">${Math.round(item.duration)}s</span>` : ""}
                  ${usageBadge}
                </div>
              </div>
            </div>
            <button type="button" class="btn btn-danger btn-xs btn-media-del" style="margin-left: 0.5rem;">
              <span class="material-icons-round" style="font-size: 13px;">delete</span> Delete
            </button>
          `;

          const playBtn = row.querySelector(".btn-vid-preview");
          if (playBtn && playerVideo && videoSource) {
            playBtn.addEventListener("click", () => {
              if (playerPlaceholder) playerPlaceholder.classList.add("hidden");
              videoSource.src = item.preview_url;
              playerVideo.load();
              playerVideo.play().catch(() => {});
            });
          }

          const delBtn = row.querySelector(".btn-media-del");
          if (delBtn) {
            delBtn.addEventListener("click", () => deleteStoredMediaItem(item.category, item.id, item.name, row));
          }
          modalVideosList.appendChild(row);
        });
      }
    }

    if (modalAudioList) {
      modalAudioList.innerHTML = "";
      const audioItems = storedMediaCatalog.audio || [];
      if (!audioItems.length) {
        modalAudioList.innerHTML = `<div style="padding: 1.2rem; text-align: center; color: var(--text-dim); font-size: 0.85rem;">No stored music or audio tracks found.</div>`;
      } else {
        audioItems.forEach(item => {
          const row = document.createElement("div");
          row.className = "sfx-item-row";
          const usedCount = (item.used_by || []).length;
          const usedNames = (item.used_by || []).slice(0, 3).map(u => u.title).join(", ");
          const usageBadge = item.active_in_use
            ? `<span class="badge badge-warning" style="font-size: 0.65rem;" title="${escapeHtml(usedNames)}">In Active Job</span>`
            : (usedCount > 0
              ? `<span class="badge badge-accent" style="font-size: 0.65rem;" title="Referenced by: ${escapeHtml(usedNames)}">Used in ${usedCount} project(s)</span>`
              : `<span class="modal-asset-badge">Unused</span>`);

          row.innerHTML = `
            <div class="sfx-info" style="min-width: 0; flex: 1;">
              <button type="button" class="btn btn-secondary btn-xs btn-aud-play" title="Play audio track">
                <span class="material-icons-round" style="font-size: 14px;">play_arrow</span>
              </button>
              <div style="min-width: 0;">
                <div class="sfx-title" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(item.name)}</div>
                <div style="display: flex; align-items: center; gap: 0.35rem; flex-wrap: wrap; margin-top: 2px;">
                  <span class="modal-asset-badge">${escapeHtml(item.category_label)}</span>
                  <span class="modal-asset-badge">${formatFileSize(item.size_bytes)}</span>
                  ${item.duration ? `<span class="modal-asset-badge">${Math.round(item.duration)}s</span>` : ""}
                  ${usageBadge}
                </div>
              </div>
            </div>
            <button type="button" class="btn btn-danger btn-xs btn-media-del" style="margin-left: 0.5rem;">
              <span class="material-icons-round" style="font-size: 13px;">delete</span> Delete
            </button>
          `;

          const playBtn = row.querySelector(".btn-aud-play");
          if (playBtn) {
            playBtn.addEventListener("click", () => {
              if (sfxPreviewAudio) {
                sfxPreviewAudio.pause();
                sfxPreviewAudio.currentTime = 0;
              }
              sfxPreviewAudio = new Audio(`${item.preview_url}?t=${Date.now()}`);
              sfxPreviewAudio.play().catch(e => console.warn("Audio preview failed:", e));
            });
          }

          const delBtn = row.querySelector(".btn-media-del");
          if (delBtn) {
            delBtn.addEventListener("click", () => deleteStoredMediaItem(item.category, item.id, item.name, row));
          }
          modalAudioList.appendChild(row);
        });
      }
    }
  }

  async function deleteStoredMediaItem(category, id, displayName, rowEl = null) {
    if (!confirm(`Are you sure you want to permanently delete "${displayName}"?`)) {
      return;
    }

    if (sfxPreviewAudio && (category === "uploaded_audio" || category === "library_music")) {
      sfxPreviewAudio.pause();
      sfxPreviewAudio.currentTime = 0;
    }

    try {
      let res = await fetch(`/api/media/item/${encodeURIComponent(category)}/${encodeURIComponent(id)}?force=false`, {
        method: "DELETE",
      });
      let data = await res.json().catch(() => ({}));

      if (!res.ok) {
        throw new Error(data.detail || "Failed to delete media file");
      }

      if (data.requires_confirmation) {
        const proceed = confirm(data.message || `"${displayName}" is referenced by existing projects. Permanently delete anyway?`);
        if (!proceed) return;

        res = await fetch(`/api/media/item/${encodeURIComponent(category)}/${encodeURIComponent(id)}?force=true`, {
          method: "DELETE",
        });
        data = await safeFetchJson(res, "Failed to delete media file");
      }

      if (rowEl && rowEl.parentNode) {
        rowEl.remove();
      }
      if (uploadedVodFile && uploadedVodFile.filename === id) {
        uploadedVodFile = null;
        if (vodFileChip) vodFileChip.classList.add("hidden");
        if (vodDropzone) vodDropzone.classList.remove("hidden");
      }

      await Promise.all([loadAllMediaSources(), loadStoredMediaLibrary()]);
    } catch (e) {
      alert(`Cannot delete "${displayName}": ${e.message}`);
    }
  }

  // -------------------------------------------------------------------------
  // Pinterest & Animated GIF Meme Search & 1-Click Import
  // -------------------------------------------------------------------------

  function showPinImportFeedback(isError, message, importedData = null) {
    if (pinImportStatus) {
      pinImportStatus.classList.remove("hidden");
      pinImportStatus.style.background = isError ? "rgba(239, 68, 68, 0.14)" : "rgba(16, 185, 129, 0.14)";
      pinImportStatus.style.color = isError ? "#fca5a5" : "#6ee7b7";
      pinImportStatus.style.border = isError ? "1px solid rgba(239, 68, 68, 0.35)" : "1px solid rgba(16, 185, 129, 0.35)";
      pinImportStatus.textContent = message;
    }

    if (pinImportPreview) {
      if (isError || !importedData || !importedData.url) {
        pinImportPreview.classList.add("hidden");
      } else {
        if (pinPreviewImg) {
          pinPreviewImg.onerror = () => {
            showPinImportFeedback(true, "Image file was saved, but preview could not be rendered cleanly.");
          };
          pinPreviewImg.src = `${importedData.url}?t=${Date.now()}`;
        }
        if (pinPreviewName) pinPreviewName.textContent = importedData.name || importedData.filename;
        if (pinPreviewBadge) {
          pinPreviewBadge.textContent = importedData.is_gif ? "Animated GIF ✓" : "Imported ✓";
        }
        if (pinPreviewMeta) {
          const kb = importedData.size_bytes ? ` • ${formatFileSize(importedData.size_bytes)}` : "";
          pinPreviewMeta.textContent = `Saved in: ${importedData.category || "Meme Stickers"}${kb} • Selected for editing`;
        }
        pinImportPreview.classList.remove("hidden");
      }
    }
  }

  if (btnUseImportedPin) {
    btnUseImportedPin.addEventListener("click", () => {
      if (lastImportedStickerId) {
        selectedStickerId = lastImportedStickerId;
        renderStickersGrid();
        if (modalMemeLibrary) modalMemeLibrary.classList.add("hidden");
        if (memeStickerToggle && !memeStickerToggle.checked) {
          memeStickerToggle.checked = true;
          memeStickerToggle.dispatchEvent(new Event("change"));
        }
      }
    });
  }

  if (btnPinterestSearch && pinterestMemeSearchInput) {
    btnPinterestSearch.addEventListener("click", () => searchPinterestMemes(pinterestMemeSearchInput.value.trim()));
    pinterestMemeSearchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchPinterestMemes(pinterestMemeSearchInput.value.trim());
    });
  }

  if (btnImportPinUrl && pinterestUrlInput) {
    btnImportPinUrl.addEventListener("click", async () => {
      const url = pinterestUrlInput.value.trim();
      if (!url) {
        showPinImportFeedback(true, "Please paste a Pinterest Pin link (e.g. pinterest.com/pin/... or pin.it/...).");
        return;
      }
      btnImportPinUrl.disabled = true;
      btnImportPinUrl.textContent = "Importing...";
      if (pinImportPreview) pinImportPreview.classList.add("hidden");
      if (pinImportStatus) {
        pinImportStatus.classList.remove("hidden");
        pinImportStatus.style.background = "rgba(99, 102, 241, 0.14)";
        pinImportStatus.style.color = "#c7d2fe";
        pinImportStatus.style.border = "1px solid rgba(99, 102, 241, 0.35)";
        pinImportStatus.textContent = "Resolving Pinterest Pin & downloading image...";
      }

      try {
        const res = await fetch("/api/memes/import-pinterest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url }),
        });
        const data = await safeFetchJson(res, "Failed to import Pinterest meme");
        if (!data.success || !data.filename || !data.url) {
          throw new Error(data.detail || "Imported file missing or invalid.");
        }

        selectedStickerId = data.filename;
        lastImportedStickerId = data.filename;
        await loadMemeAssets("stickers");
        renderModalMemeAssets();
        pinterestUrlInput.value = "";
        showPinImportFeedback(false, `Imported "${data.name}" into Meme Stickers!`, data);

        // Ensure card scrolls into view inside library
        const importedCard = modalStickersList?.querySelector(`[data-sticker-id="${CSS.escape(data.filename)}"]`);
        if (importedCard) importedCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } catch (err) {
        showPinImportFeedback(true, `Import failed: ${err.message}`);
      } finally {
        btnImportPinUrl.disabled = false;
        btnImportPinUrl.innerHTML = `<span class="material-icons-round" style="font-size: 14px;">download</span> Import Pin`;
      }
    });
  }

  async function updatePinterestAuthUI(connected) {
    const badge = document.getElementById("pinterest-auth-badge");
    const btnToggle = document.getElementById("btn-toggle-pinterest-connect");
    const btnDisc = document.getElementById("btn-disconnect-pinterest");
    if (badge) {
      badge.textContent = connected ? "Pinterest Connected ✓" : "Not Connected";
      badge.className = "badge " + (connected ? "badge-success" : "badge-warning");
    }
    if (btnToggle) {
      btnToggle.innerHTML = connected
        ? `<span class="material-icons-round">manage_accounts</span> Account`
        : `<span class="material-icons-round">login</span> Connect Pinterest`;
    }
    if (btnDisc) btnDisc.classList.toggle("hidden", !connected);
  }

  (function setupPinterestConnectUI() {
    const btnToggle = document.getElementById("btn-toggle-pinterest-connect");
    const panel = document.getElementById("pinterest-connect-panel");
    const cookieInput = document.getElementById("pinterest-cookie-input");
    const btnSave = document.getElementById("btn-save-pinterest-cookie");
    const btnDisc = document.getElementById("btn-disconnect-pinterest");
    const feedback = document.getElementById("pinterest-connect-feedback");

    if (btnToggle && panel) {
      btnToggle.addEventListener("click", () => panel.classList.toggle("hidden"));
    }
    if (btnSave && cookieInput) {
      btnSave.addEventListener("click", async () => {
        const val = cookieInput.value.trim();
        if (!val) return;
        btnSave.disabled = true;
        if (feedback) { feedback.textContent = "Verifying Pinterest session..."; feedback.style.color = "var(--text-muted)"; }
        try {
          const res = await fetch("/api/pinterest/connect", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ cookie: val }),
          });
          const data = await safeFetchJson(res, "Pinterest login failed");
          cookieInput.value = "";
          if (feedback) { feedback.textContent = data.message || "Connected!"; feedback.style.color = "#2ed573"; }
          updatePinterestAuthUI(true);
          if (panel) setTimeout(() => panel.classList.add("hidden"), 900);
          searchPinterestMemes((pinterestMemeSearchInput && pinterestMemeSearchInput.value.trim()) || "For You");
        } catch (e) {
          if (feedback) { feedback.textContent = e.message; feedback.style.color = "#ff4757"; }
        } finally {
          btnSave.disabled = false;
        }
      });
    }
    if (btnDisc) {
      btnDisc.addEventListener("click", async () => {
        try {
          await fetch("/api/pinterest/disconnect", { method: "POST" });
          updatePinterestAuthUI(false);
          if (feedback) { feedback.textContent = "Disconnected Pinterest account."; feedback.style.color = "var(--text-muted)"; }
        } catch (e) {
          console.warn("Pinterest disconnect failed:", e);
        }
      });
    }
  })();

  async function loadPinterestSuggestions() {
    if (!pinterestSuggestionPills) return;
    try {
      const res = await fetch("/api/memes/search?query=Memes&limit=1");
      const data = await res.json();
      updatePinterestAuthUI(Boolean(data.pinterest_connected));
      if (data.suggestions && data.suggestions.length > 0) {
        pinterestSuggestionPills.innerHTML = "";
        data.suggestions.forEach(pillText => {
          const pill = document.createElement("button");
          pill.type = "button";
          pill.className = "btn btn-secondary btn-xs";
          pill.style.borderRadius = "12px";
          pill.style.fontSize = "0.72rem";
          pill.style.padding = "2px 8px";
          pill.textContent = pillText;
          pill.addEventListener("click", () => {
            if (pinterestMemeSearchInput) pinterestMemeSearchInput.value = pillText;
            searchPinterestMemes(pillText);
          });
          pinterestSuggestionPills.appendChild(pill);
        });
      }
    } catch (e) {
      console.warn("Failed to load meme suggestions:", e);
    }
  }

  async function searchPinterestMemes(query) {
    if (!query) query = "Memes";
    if (btnPinterestSearch) {
      btnPinterestSearch.disabled = true;
      btnPinterestSearch.textContent = "Searching...";
    }

    try {
      const res = await fetch(`/api/memes/search?query=${encodeURIComponent(query)}`);
      const data = await res.json();
      if (!pinterestSearchResults) return;
      pinterestSearchResults.innerHTML = "";

      if (!data.results || data.results.length === 0) {
        pinterestSearchResults.classList.remove("hidden");
        pinterestSearchResults.innerHTML = `<div style="grid-column: 1 / -1; padding: 0.75rem; color: var(--text-dim); font-size: 0.8rem; text-align: center;">No memes found for "${escapeHtml(query)}". Try another search or paste a Pin URL below.</div>`;
        return;
      }

      pinterestSearchResults.classList.remove("hidden");
      data.results.forEach(item => {
        const card = document.createElement("div");
        card.className = "modal-asset-card";
        card.style.position = "relative";
        card.style.display = "flex";
        card.style.flexDirection = "column";
        card.style.justifyContent = "space-between";
        const previewSrc = item.thumbnail_url || item.image_url;
        const fallbackSrc = item.fallback_thumbnail_url || item.thumbnail_url || "";
        card.innerHTML = `
          <div style="position: relative; width: 100%; height: 90px; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,0.35); border-radius: 4px; overflow: hidden;">
            <img class="sticker-thumb" src="${escapeHtml(previewSrc)}" referrerpolicy="no-referrer" data-fallback="${escapeHtml(fallbackSrc)}" onerror="if(this.dataset.fallback && this.src !== this.dataset.fallback){this.src = this.dataset.fallback;}" alt="${escapeHtml(item.title)}" style="max-height: 90px; max-width: 100%; object-fit: contain; display: block;">
            ${item.is_gif ? '<span style="position: absolute; top: 4px; right: 4px; background: #ff4757; color: #fff; font-size: 8px; font-weight: 800; padding: 1px 4px; border-radius: 3px;">GIF</span>' : ''}
          </div>
          <div class="modal-asset-name" style="font-size: 0.72rem; margin-top: 4px; line-height: 1.2;">${escapeHtml(item.title)}</div>
          <button type="button" class="btn btn-primary btn-xs btn-import-card" style="margin-top: 6px; width: 100%; font-size: 0.70rem; padding: 3px 6px;">
            <span class="material-icons-round" style="font-size: 12px;">add</span> ${item.already_in_library ? "Select" : "Import"}
          </button>
        `;

        const importBtn = card.querySelector(".btn-import-card");
        if (importBtn) {
          importBtn.addEventListener("click", async () => {
            if (item.already_in_library) {
              selectedStickerId = item.title;
              renderStickersGrid();
              importBtn.textContent = "Selected!";
              return;
            }
            importBtn.disabled = true;
            importBtn.textContent = "Importing...";
            try {
              const impRes = await fetch("/api/memes/import-pinterest", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  url: item.image_url,
                  fallback_url: fallbackSrc,
                  name: item.title,
                }),
              });
              const impData = await safeFetchJson(impRes, "Failed to import meme");
              selectedStickerId = impData.filename;
              lastImportedStickerId = impData.filename;
              await loadMemeAssets("stickers");
              renderModalMemeAssets();
              showPinImportFeedback(false, `Imported "${impData.name}" into Meme Stickers!`, impData);
              importBtn.textContent = "Imported!";
              importBtn.classList.remove("btn-primary");
              importBtn.classList.add("btn-secondary");
            } catch (err) {
              showPinImportFeedback(true, `Import failed: ${err.message}`);
              importBtn.disabled = false;
              importBtn.textContent = "Import";
            }
          });
        }

        pinterestSearchResults.appendChild(card);
      });
    } catch (e) {
      showPinImportFeedback(true, `Search error: ${e.message}`);
    } finally {
      if (btnPinterestSearch) {
        btnPinterestSearch.disabled = false;
        btnPinterestSearch.textContent = "Search";
      }
    }
  }

  // -------------------------------------------------------------------------
  // Myinstants.com Real-Time Search & 1-Click Import
  // -------------------------------------------------------------------------

  const myinstantsSearchInput = document.getElementById("myinstants-search-input");
  const btnMyinstantsSearch = document.getElementById("btn-myinstants-search");
  const myinstantsSearchResults = document.getElementById("myinstants-search-results");

  if (btnMyinstantsSearch && myinstantsSearchInput) {
    btnMyinstantsSearch.addEventListener("click", searchMyinstants);
    myinstantsSearchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchMyinstants();
    });
  }

  async function searchMyinstants() {
    if (!myinstantsSearchInput) return;
    const query = myinstantsSearchInput.value.trim();
    if (!query) return;

    if (btnMyinstantsSearch) {
      btnMyinstantsSearch.disabled = true;
      btnMyinstantsSearch.textContent = "Searching...";
    }

    try {
      const res = await fetch(`/api/sfx/myinstants-search?query=${encodeURIComponent(query)}`);
      const data = await res.json();
      if (!myinstantsSearchResults) return;
      myinstantsSearchResults.innerHTML = "";

      if (!data.results || data.results.length === 0) {
        myinstantsSearchResults.classList.remove("hidden");
        myinstantsSearchResults.innerHTML = `<div style="padding: 0.5rem; color: var(--text-dim); font-size: 0.8rem;">No sounds found for "${escapeHtml(query)}". Try another search like "vine", "fart", "wow", or "bruh".</div>`;
        return;
      }

      myinstantsSearchResults.classList.remove("hidden");
      data.results.forEach(item => {
        const row = document.createElement("div");
        row.className = "sfx-item-row";
        row.innerHTML = `
          <div class="sfx-info" style="gap: 0.5rem;">
            <button type="button" class="btn btn-secondary btn-xs btn-myinstants-listen" title="Play sound preview">
              <span class="material-icons-round" style="font-size: 13px;">play_arrow</span>
            </button>
            <div class="sfx-title" style="font-size: 0.82rem;">${escapeHtml(item.name)}</div>
          </div>
          <button type="button" class="btn btn-primary btn-xs btn-myinstants-add">
            <span class="material-icons-round" style="font-size: 13px;">add</span> Add to Library
          </button>
        `;

        const playBtn = row.querySelector(".btn-myinstants-listen");
        if (playBtn) {
          playBtn.addEventListener("click", () => {
            if (sfxPreviewAudio) {
              sfxPreviewAudio.pause();
              sfxPreviewAudio.currentTime = 0;
            }
            sfxPreviewAudio = new Audio(item.url);
            sfxPreviewAudio.volume = 0.70;
            sfxPreviewAudio.play().catch(e => console.warn("Audio preview error:", e));
          });
        }

        const addBtn = row.querySelector(".btn-myinstants-add");
        if (addBtn) {
          addBtn.addEventListener("click", async () => {
            addBtn.disabled = true;
            addBtn.textContent = "Adding...";
            try {
              const impRes = await fetch("/api/sfx/myinstants-import", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url: item.url, name: item.name }),
              });
              const impData = await safeFetchJson(impRes, "Failed to import sound from Myinstants");
              await loadMemeAssets();
              if (sfxSelect) sfxSelect.value = impData.filename;
              renderModalMemeAssets();
              addBtn.textContent = "Added!";
              addBtn.classList.remove("btn-primary");
              addBtn.classList.add("btn-secondary");
              showToast(`Imported SFX: ${impData.name || item.name}`, "success");
            } catch (err) {
              showToast(`Import error: ${err.message}`, "error");
              addBtn.disabled = false;
              addBtn.textContent = "Add to Library";
            }
          });
        }

        myinstantsSearchResults.appendChild(row);
      });
    } catch (e) {
      showToast(`Search error: ${e.message}`, "error");
    } finally {
      if (btnMyinstantsSearch) {
        btnMyinstantsSearch.disabled = false;
        btnMyinstantsSearch.textContent = "Search";
      }
    }
  }



  // -------------------------------------------------------------------------
  // AI Stream Clipper & VOD Analysis
  // -------------------------------------------------------------------------

  async function runVodAnalysis() {
    let source = "";
    let sourceType = "upload";

    if (toggleVodUpload.classList.contains("active")) {
      if (!uploadedVodFile) {
        alert("Please upload an MP4 VOD recording first, or switch to YouTube VOD URL.");
        return;
      }
      source = uploadedVodFile.filepath || uploadedVodFile.filename;
      sourceType = "upload";
    } else {
      source = streamerUrlInput.value.trim();
      sourceType = "url";
      if (!source) {
        alert("Please paste a valid YouTube VOD URL.");
        return;
      }
    }

    try {
      btnAnalyzeVod.disabled = true;
      btnAnalyzeVod.innerHTML = `<span class="material-icons-round">hourglass_top</span> Analyzing VOD recording...`;
      vodAnalysisCard.classList.remove("hidden");
      vodAnalysisFill.style.width = "20%";
      vodAnalysisPct.textContent = "20%";
      vodAnalysisStage.textContent = "Detecting audio energy & speech peaks...";

      const res = await fetch("/api/vod/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_type: sourceType,
          source: source,
          target_clip_duration: currentDuration,
          num_clips: 6,
        }),
      });

      vodAnalysisFill.style.width = "75%";
      vodAnalysisPct.textContent = "75%";
      vodAnalysisStage.textContent = "Scoring moments for entertainment & payoffs...";

      const data = await safeFetchJson(res, "VOD Analysis failed");
      currentAnalysisId = data.analysis_id;
      vodCandidates = data.candidates || [];

      vodAnalysisFill.style.width = "100%";
      vodAnalysisPct.textContent = "100%";
      vodAnalysisStage.textContent = "Analysis complete!";
      setTimeout(() => vodAnalysisCard.classList.add("hidden"), 1200);

      renderVodCandidates(vodCandidates);
    } catch (e) {
      alert(`VOD analysis error: ${e.message}`);
      vodAnalysisCard.classList.add("hidden");
    } finally {
      btnAnalyzeVod.disabled = false;
      btnAnalyzeVod.innerHTML = `<span class="material-icons-round">auto_awesome</span> Analyze Full VOD for Entertaining Moments`;
    }
  }

  function renderVodCandidates(candidates) {
    vodCandidatesSection.classList.remove("hidden");
    vodCandidatesCount.textContent = `${candidates.length} moment(s)`;
    vodCandidatesList.innerHTML = "";

    if (!candidates.length) {
      vodCandidatesList.innerHTML = `<p class="text-muted text-center" style="padding: 1rem;">No candidate moments detected. Try adjusting video source.</p>`;
      return;
    }

    candidates.forEach((cand, idx) => {
      const card = document.createElement("div");
      card.className = "vod-candidate-card selected";
      card.dataset.id = cand.id;

      const scoreClass = cand.score >= 90 ? "score-viral" : (cand.score >= 75 ? "score-high" : "score-good");

      card.innerHTML = `
        <div class="cand-top-row">
          <div style="display: flex; align-items: center; gap: 0.5rem;">
            <input type="checkbox" class="cand-checkbox" data-id="${cand.id}" checked>
            <span class="cand-category-tag">${cand.category}</span>
          </div>
          <span class="cand-score-badge ${scoreClass}">🔥 ${cand.score}/100</span>
        </div>
        <div class="cand-title">${escapeHtml(cand.title)}</div>
        <div class="cand-explanation">${escapeHtml(cand.explanation)}</div>
        <div class="cand-transcript">"${escapeHtml(cand.transcript_excerpt)}"</div>
        <div class="cand-controls-row">
          <div class="cand-time-inputs">
            <span>Range:</span>
            <input type="number" class="cand-start" value="${cand.start_time}" step="0.5" min="0">
            <span>to</span>
            <input type="number" class="cand-end" value="${cand.end_time}" step="0.5" min="1">
            <span>(${cand.duration}s)</span>
          </div>
          <div class="cand-actions">
            <button type="button" class="btn btn-secondary btn-xs btn-preview-snippet" data-start="${cand.start_time}" data-end="${cand.end_time}">
              <span class="material-icons-round" style="font-size: 14px;">play_arrow</span> Preview
            </button>
          </div>
        </div>
      `;

      // Checkbox listener
      const cb = card.querySelector(".cand-checkbox");
      cb.addEventListener("change", () => {
        card.classList.toggle("selected", cb.checked);
      });

      // Preview snippet listener
      const btnPrev = card.querySelector(".btn-preview-snippet");
      btnPrev.addEventListener("click", () => {
        const sTime = parseFloat(card.querySelector(".cand-start").value);
        const eTime = parseFloat(card.querySelector(".cand-end").value);
        playVideoSnippet(sTime, eTime);
      });

      vodCandidatesList.appendChild(card);
    });
  }

  function playVideoSnippet(startTime, endTime) {
    if (!playerVideo) return;
    playerPlaceholder.classList.add("hidden");
    
    // If uploaded VOD file, play it
    if (uploadedVodFile && uploadedVodFile.preview_url) {
      if (!videoSource.src.includes(uploadedVodFile.filename)) {
        videoSource.src = uploadedVodFile.preview_url;
        playerVideo.load();
      }
    }

    playerVideo.currentTime = startTime;
    playerVideo.play().catch(() => {});

    // Stop at endTime
    const checkTime = () => {
      if (playerVideo.currentTime >= endTime) {
        playerVideo.pause();
        playerVideo.removeEventListener("timeupdate", checkTime);
      }
    };
    playerVideo.addEventListener("timeupdate", checkTime);
  }

  async function generateSelectedVodClips() {
    if (!currentAnalysisId) return;

    const selectedSpecs = [];
    document.querySelectorAll(".vod-candidate-card").forEach(card => {
      const cb = card.querySelector(".cand-checkbox");
      if (cb && cb.checked) {
        const cid = card.dataset.id;
        const cand = vodCandidates.find(c => c.id === cid);
        const sTime = parseFloat(card.querySelector(".cand-start").value);
        const eTime = parseFloat(card.querySelector(".cand-end").value);
        selectedSpecs.push({
          candidate_id: cid,
          start_time: sTime,
          end_time: eTime,
          title: cand ? cand.title : "VOD Highlight #Shorts",
          caption_style: currentCaptionStyle,
          privacy_status: privacySelect.value,
          auto_publish: autoPublishToggle.checked,
          enable_sticker: memeStickerToggle ? memeStickerToggle.checked : false,
          sticker_id: selectedStickerId || "",
          sticker_timing: stickerTimingSelect ? stickerTimingSelect.value : "hook_and_sentence_ending",
          sticker_position: stickerPositionSelect ? stickerPositionSelect.value : "top_center",
          sticker_size: stickerSizeSelect ? parseInt(stickerSizeSelect.value) || 480 : 480,
          sticker_cycle: stickerCycleToggle ? stickerCycleToggle.checked : true,
          enable_sfx: sfxSelect ? sfxSelect.value !== "none" : true,
          sfx_id: sfxSelect ? sfxSelect.value : "vine_boom.mp3",
          sfx_category: sfxCategorySelect ? sfxCategorySelect.value : "viral",
          sfx_cycle: sfxCycleToggle ? sfxCycleToggle.checked : true,
        });
      }
    });

    if (!selectedSpecs.length) {
      alert("Please select at least one candidate clip to generate.");
      return;
    }

    try {
      btnGenerateSelected.disabled = true;
      btnGenerateSelected.innerHTML = `<span class="material-icons-round">hourglass_top</span> Queuing ${selectedSpecs.length} Short(s)...`;

      const res = await fetch("/api/vod/generate-clips", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          analysis_id: currentAnalysisId,
          selected_clips: selectedSpecs,
        }),
      });

      const data = await safeFetchJson(res, "Failed to generate clips");
      const firstJob = data.created_jobs[0];
      if (firstJob) {
        activeJobId = firstJob.job_id;
        showJobMonitor(activeJobId, `Queued ${data.created_jobs.length} VOD clip(s)...`);
      }
    } catch (e) {
      alert(`Generation error: ${e.message}`);
    } finally {
      btnGenerateSelected.disabled = false;
      btnGenerateSelected.innerHTML = `<span class="material-icons-round">movie_creation</span> Produce Selected Shorts (1080x1920)`;
    }
  }

  // -------------------------------------------------------------------------
  // Form Submission (Modes A, B, C)
  // -------------------------------------------------------------------------

  async function handleFormSubmit(e) {
    if (e && e.preventDefault) e.preventDefault();

    const payload = {
      mode: currentMode,
      target_duration: currentDuration,
      voice_id: voiceSelect.value,
      caption_style: currentCaptionStyle,
      privacy_status: privacySelect.value,
      auto_publish: autoPublishToggle.checked,
      publish_at: (autoPublishToggle.checked && autoPublishDatetime && autoPublishDatetime.value) ? new Date(autoPublishDatetime.value).toISOString() : null,
      license_confirmed: true,
    };

    if (currentMode === "streamer") {
      if (uploadedVodFile) {
        payload.source_file = uploadedVodFile.filepath || uploadedVodFile.filename;
      } else {
        const url = streamerUrlInput.value.trim();
        if (!url) {
          alert("Please upload an MP4 VOD or enter a YouTube VOD URL.");
          return;
        }
        payload.source_url = url;
      }
      const s = document.getElementById("streamer-start").value;
      const end = document.getElementById("streamer-end").value;
      if (s) payload.manual_start = parseFloat(s);
      if (end) payload.manual_end = parseFloat(end);
    } else {
      // Story Maker (Parkour / Gameplay footage + Subreddit / Topic)
      const subEl = document.getElementById("reddit-subreddit");
      const subVal = subEl ? subEl.value.trim() : "";
      const topicInput = document.getElementById("parkour-topic");
      const topicVal = topicInput ? topicInput.value.trim() : "";

      if (subVal) {
        payload.mode = "reddit";
        payload.subreddit = subVal;
        payload.topic = topicVal || subVal;
      } else {
        payload.mode = "parkour";
        payload.topic = topicVal || "Amazing Mind-Blowing Facts";
      }
      payload.background_id = parkourBgSelect ? parkourBgSelect.value : "satisfying_neon_flow.mp4";
      payload.music_track = parkourMusicSelect ? parkourMusicSelect.value : "upbeat_pulse.aac";
      payload.music_volume = musicVolumeSlider ? (parseInt(musicVolumeSlider.value, 10) / 100) : 0.6;
    }

    // Meme Stickers & Sound Effects Hook
    if (memeStickerToggle && memeStickerToggle.checked) {
      payload.enable_sticker = true;
      payload.sticker_id = selectedStickerId || "";
      const timingSel = document.getElementById("sticker-timing-select");
      payload.sticker_timing = timingSel ? timingSel.value : "hook_and_sentence_ending";
      if (payload.sticker_timing === "custom") {
        const cStart = document.getElementById("sticker-custom-start");
        const cDur = document.getElementById("sticker-custom-duration");
        payload.sticker_start = cStart ? parseFloat(cStart.value) || 0.0 : 0.0;
        payload.sticker_duration = cDur ? parseFloat(cDur.value) || 1.4 : 1.4;
      }
      const posSel = document.getElementById("sticker-position-select");
      payload.sticker_position = posSel ? posSel.value : "top_center";
      const sizeSel = document.getElementById("sticker-size-select");
      payload.sticker_size = sizeSel ? parseInt(sizeSel.value) || 480 : 480;
      const cycleStk = document.getElementById("sticker-cycle-toggle");
      payload.sticker_cycle = cycleStk ? cycleStk.checked : true;

      if (openingStickerToggle && openingStickerToggle.checked && selectedOpeningStickerId) {
        payload.enable_opening_sticker = true;
        payload.opening_sticker_id = selectedOpeningStickerId;
        payload.opening_sticker_one_time = openingStickerOneTime;
        payload.opening_sticker_duration = openingStickerDurationSelect ? (parseFloat(openingStickerDurationSelect.value) || 1.0) : 1.0;
        payload.opening_sticker_position = openingStickerPositionSelect ? openingStickerPositionSelect.value : "top_center";
      }

      const sfxSel = document.getElementById("sfx-select");
      payload.sfx_id = sfxSel ? sfxSel.value : "vine_boom.mp3";
      payload.enable_sfx = payload.sfx_id !== "none";
      const catSel = document.getElementById("sfx-category-select");
      payload.sfx_category = catSel ? catSel.value : "viral";
      const cycleSfx = document.getElementById("sfx-cycle-toggle");
      payload.sfx_cycle = cycleSfx ? cycleSfx.checked : true;
    }

    await startJob(payload);
  }

  async function triggerTestMode() {
    await startJob({
      mode: "test",
      target_duration: 8,
      voice_id: "en-US-ChristopherNeural",
      caption_style: "mrbeast",
      music_track: "upbeat_pulse.aac",
      privacy_status: "private",
      auto_publish: false,
    });
  }

  async function startJob(payload) {
    try {
      btnGenerate.disabled = true;
      btnGenerate.innerHTML = `<span class="material-icons-round">hourglass_top</span> Queuing...`;

      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await safeFetchJson(res, "Failed to create job");
      activeJobId = data.job_id;
      showJobMonitor(activeJobId, "Job queued in processing engine...");
    } catch (e) {
      alert(`Error starting job: ${e.message}`);
    } finally {
      btnGenerate.disabled = false;
      btnGenerate.innerHTML = `<span class="material-icons-round">bolt</span> Generate YouTube Short`;
    }
  }

  function showJobMonitor(jobId, initialMsg) {
    jobMonitorCard.classList.remove("hidden");
    metadataCard.classList.add("hidden");
    jobProgressFill.style.width = "5%";
    jobPctLabel.textContent = "5%";
    jobStageLabel.textContent = "Starting Pipeline...";
    jobDetailMsg.textContent = initialMsg;
    startPolling(jobId);
  }

  function startPolling(jobId) {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(async () => {
      try {
        const res = await fetch(`/api/jobs/${jobId}`);
        if (!res.ok) return;
        const job = await res.json();

        const pct = Math.min(100, Math.max(5, Math.round(job.progress * 100)));
        jobProgressFill.style.width = `${pct}%`;
        jobPctLabel.textContent = `${pct}%`;
        jobStageLabel.textContent = formatStatus(job.status);
        jobDetailMsg.textContent = job.message || "Working on Short...";

        if (job.status === "ready_for_review" || job.status === "published") {
          clearInterval(pollInterval);
          onJobComplete(job);
        } else if (job.status === "failed") {
          clearInterval(pollInterval);
          alert(`Job failed: ${job.error_message || job.message}`);
          jobStageLabel.textContent = "Failed";
          jobProgressFill.style.background = "var(--accent-red)";
        }
      } catch (err) {
        console.warn("Polling error:", err);
      }
    }, 1200);
  }

  async function cancelActiveJob() {
    if (!activeJobId) return;
    try {
      await fetch(`/api/jobs/${activeJobId}/cancel`, { method: "POST" });
      clearInterval(pollInterval);
      jobStageLabel.textContent = "Cancelled";
      jobDetailMsg.textContent = "Job cancelled by user.";
    } catch (e) {
      console.warn("Cancel failed:", e);
    }
  }

  function onJobComplete(job, opts = {}) {
    activeJobId = job.id;
    jobProgressFill.style.width = "100%";
    jobPctLabel.textContent = "100%";

    if (job.preview_url) {
      playerPlaceholder.classList.add("hidden");
      videoSource.src = job.preview_url;
      playerVideo.load();
      if (!opts.skipAutoPlay) {
        playerVideo.play().catch(() => {});
      }
    }

    metadataCard.classList.remove("hidden");
    metaTitleInput.value = job.title || "";
    metaDescInput.value = job.description || "";
    metaTagsInput.value = job.tags || "";

    if (job.download_url) {
      btnDownloadVideo.href = job.download_url;
    }

    if (job.status === "published") {
      btnPublishNow.innerHTML = `<span class="material-icons-round">check_circle</span> Published to YouTube!`;
      btnPublishNow.classList.remove("btn-success");
      btnPublishNow.classList.add("btn-secondary");
      btnPublishNow.disabled = true;
    } else {
      btnPublishNow.innerHTML = `<span class="material-icons-round">cloud_upload</span> Publish to YouTube Channel`;
      btnPublishNow.classList.add("btn-success");
      btnPublishNow.classList.remove("btn-secondary");
      btnPublishNow.disabled = false;
    }

    if (!opts.skipReload) {
      loadRecentJobs();
      loadUploadHistory();
    }
  }

  window.previewJobVideo = async function(jobId) {
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
      if (!res.ok) return;
      const job = await res.json();
      if (!job.preview_url && job.video_path) {
        const fname = String(job.video_path).split(/[\\/]/).pop();
        if (fname) {
          job.preview_url = `/api/clips/${encodeURIComponent(fname)}/preview`;
          job.download_url = job.download_url || `/api/clips/${encodeURIComponent(fname)}/download`;
        }
      }
      onJobComplete(job, { skipReload: true, skipAutoPlay: true });

      const modal = document.getElementById("modal-job-preview");
      const modalVideo = document.getElementById("job-preview-modal-video");
      const modalTitle = document.getElementById("job-preview-modal-title");
      const modalMeta = document.getElementById("job-preview-modal-meta");
      const modalDl = document.getElementById("job-preview-modal-download");

      if (modal && modalVideo && job.preview_url) {
        if (modalTitle) modalTitle.textContent = job.title || `Job ${job.id}`;
        if (modalMeta) modalMeta.textContent = `${(job.mode || "").toUpperCase()} • ${job.duration ? job.duration + "s" : ""} • ${job.status || ""}`;
        if (modalDl && job.download_url) modalDl.href = job.download_url;
        modalVideo.src = job.preview_url;
        modal.classList.remove("hidden");
        modalVideo.load();
        modalVideo.play().catch(() => {});
      }
    } catch (e) {
      console.warn("Failed to preview job:", e);
    }
  };

  // -------------------------------------------------------------------------
  // YouTube Publishing & Connection
  // -------------------------------------------------------------------------

  async function handlePublishToYouTube() {
    if (!activeJobId) return;
    try {
      const isScheduled = publishScheduleToggle && publishScheduleToggle.checked;
      let publishAtIso = null;

      if (isScheduled) {
        if (!publishScheduleDatetime || !publishScheduleDatetime.value) {
          alert("Please select a scheduled release date and time.");
          return;
        }
        const schedDate = new Date(publishScheduleDatetime.value);
        if (isNaN(schedDate.getTime())) {
          alert("Invalid date and time selected.");
          return;
        }
        if (schedDate.getTime() <= Date.now() + 60000) {
          alert("Scheduled release time must be in the future (at least 2 minutes from now).");
          return;
        }
        publishAtIso = schedDate.toISOString();
      }

      btnPublishNow.disabled = true;
      btnPublishNow.innerHTML = isScheduled
        ? `<span class="material-icons-round">schedule</span> Scheduling on YouTube...`
        : `<span class="material-icons-round">hourglass_top</span> Uploading to YouTube...`;

      const payload = {
        title: metaTitleInput.value.trim(),
        description: metaDescInput.value.trim(),
        tags: metaTagsInput.value.trim(),
        privacy_status: privacySelect.value,
        publish_at: publishAtIso,
      };

      const res = await fetch(`/api/jobs/${activeJobId}/publish`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await safeFetchJson(res, "Failed to publish video");
      if (isScheduled) {
        btnPublishNow.innerHTML = `<span class="material-icons-round">check_circle</span> Scheduled for Release!`;
        showToast(`Scheduled on YouTube for ${new Date(publishScheduleDatetime.value).toLocaleString()}`, "success", 5500);
      } else {
        btnPublishNow.innerHTML = `<span class="material-icons-round">check_circle</span> Published Successfully!`;
        showToast(`Published to YouTube: ${data.video_url}`, "success", 5500);
      }

      checkSystemAndChannelStatus();
      loadUploadHistory();
      loadRecentJobs();
    } catch (e) {
      showToast(`Upload error: ${e.message}`, "error");
      btnPublishNow.disabled = false;
      const isSched = publishScheduleToggle && publishScheduleToggle.checked;
      btnPublishNow.innerHTML = `<span class="material-icons-round">cloud_upload</span> <span>${isSched ? "Schedule YouTube Upload" : "Publish to YouTube Channel"}</span>`;
    }
  }

  async function testYouTubeConnection() {
    if (btnTestYt) {
      btnTestYt.disabled = true;
      btnTestYt.textContent = "Testing...";
    }
    try {
      const res = await fetch("/api/youtube/test-connection", { method: "POST" });
      const data = await res.json();
      if (data.success) {
        settingYtStatus.innerHTML = `<span class="badge badge-success">Connected: ${data.channel_name}</span>`;
        showToast(`Connection verified! Channel: ${data.channel_name}`, "success");
        checkSystemAndChannelStatus();
      } else {
        settingYtStatus.innerHTML = `<span class="badge badge-warning">${data.error}</span>`;
        showToast(`YouTube Connection Test: ${data.error}`, "error");
      }
    } catch (e) {
      showToast(`Connection test failed: ${e.message}`, "error");
    } finally {
      if (btnTestYt) {
        btnTestYt.disabled = false;
        btnTestYt.textContent = "Test Connection";
      }
    }
  }

  // -------------------------------------------------------------------------
  // Settings & OAuth
  // -------------------------------------------------------------------------

  async function checkSystemAndChannelStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();
      const yt = data.youtube;
      if (yt && yt.connected) {
        ytStatusPill.classList.remove("disconnected");
        ytStatusPill.classList.add("connected");
        ytChannelName.textContent = `YouTube: ${yt.channel_name} (${yt.today_uploads}/${yt.daily_limit})`;
      } else {
        ytStatusPill.classList.add("disconnected");
        ytStatusPill.classList.remove("connected");
        ytChannelName.textContent = "YouTube: Not Connected";
      }

      // Update Multi-Device network URL
      if (data.network_url && multiDeviceUrl) {
        multiDeviceUrl.textContent = data.network_url;
      }

      // Update Security & Cloudflare Shield Status
      if (data.tunnel) {
        updateTunnelUI(data.tunnel);
      }
      if (data.security) {
        updateSecurityUI(data.security);
      }
    } catch (e) {
      console.warn("Could not fetch status:", e);
    }
  }

  async function fetchSecurityStatus() {
    try {
      const res = await fetch("/api/security/status");
      if (!res.ok) return;
      const data = await res.json();
      updateTunnelUI(data.tunnel);
      updateSecurityUI(data);
    } catch (e) {
      console.warn("Could not fetch security status:", e);
    }
  }

  function updateTunnelUI(tunnel) {
    if (!tunnel) return;
    isTunnelRunning = Boolean(tunnel.running);
    activeTunnelUrl = tunnel.url || "";

    if (cfShieldBadge) {
      if (isTunnelRunning) {
        cfShieldBadge.textContent = "Protected by Cloudflare";
        cfShieldBadge.style.background = "rgba(46, 213, 115, 0.2)";
        cfShieldBadge.style.color = "#2ed573";
      } else {
        cfShieldBadge.textContent = "Inactive";
        cfShieldBadge.style.background = "#333";
        cfShieldBadge.style.color = "#aaa";
      }
    }

    if (cfTunnelUrlText) {
      if (isTunnelRunning && activeTunnelUrl) {
        cfTunnelUrlText.textContent = activeTunnelUrl;
        cfTunnelUrlText.style.color = "#00f0ff";
      } else if (isTunnelRunning) {
        cfTunnelUrlText.textContent = "Starting Cloudflare edge tunnel...";
        cfTunnelUrlText.style.color = "#ff9f43";
      } else {
        cfTunnelUrlText.textContent = "Tunnel inactive — click 'Start Cloudflare Shield' below";
        cfTunnelUrlText.style.color = "#888";
      }
    }

    if (btnToggleTunnelText) {
      btnToggleTunnelText.textContent = isTunnelRunning ? "Stop Cloudflare Shield" : "Start Cloudflare Shield";
    }

    if (btnCopyTunnelUrl) {
      btnCopyTunnelUrl.classList.toggle("hidden", !isTunnelRunning || !activeTunnelUrl);
    }
  }

  function updateSecurityUI(sec) {
    if (!sec) return;
    isPasscodeConfigured = Boolean(sec.passcode_configured);
    isAuthenticated = Boolean(sec.is_authenticated);

    if (passcodeStatusBadge) {
      if (isPasscodeConfigured) {
        passcodeStatusBadge.textContent = "Protected with Passcode";
        passcodeStatusBadge.style.background = "rgba(46, 213, 115, 0.2)";
        passcodeStatusBadge.style.color = "#2ed573";
      } else {
        passcodeStatusBadge.textContent = "Open (No Passcode)";
        passcodeStatusBadge.style.background = "rgba(255, 159, 67, 0.15)";
        passcodeStatusBadge.style.color = "#ff9f43";
      }
    }

    if (btnRemovePasscode) {
      btnRemovePasscode.classList.toggle("hidden", !isPasscodeConfigured);
    }

    // If passcode is configured and user is unauthenticated, show gate
    if (isPasscodeConfigured && !isAuthenticated && modalPasscodeUnlock) {
      modalPasscodeUnlock.classList.remove("hidden");
    }
  }

  function updateVoiceDetailsUI(isUserSwitch = false) {
    if (!voiceSelect || !voiceDetailsCard) return;
    const newId = voiceSelect.value || "";
    const nextVoice = voicesCatalog[newId];

    // Update active marker in dropdown options while preserving base labels
    Array.from(voiceSelect.options).forEach(opt => {
      if (!opt.dataset.baseLabel) {
        opt.dataset.baseLabel = opt.textContent;
      }
      opt.textContent = opt.value === newId ? `★ ${opt.dataset.baseLabel} (Active)` : opt.dataset.baseLabel;
    });

    if (!nextVoice) {
      voiceDetailsCard.style.display = "none";
      if (voiceChangeBanner) voiceChangeBanner.style.display = "none";
      currentActiveVoiceId = newId;
      return;
    }

    voiceDetailsCard.classList.remove("hidden");
    voiceDetailsCard.style.display = "block";

    const nextName = nextVoice.short_name || nextVoice.name || newId;
    if (vdName) {
      vdName.textContent = nextName;
    }
    if (vdDesc) {
      vdDesc.textContent = nextVoice.description || "";
    }

    if (vdPills) {
      vdPills.innerHTML = "";
      const specs = [
        { label: `Speed: ${nextVoice.speed || "1.0x"}`, cls: "voice-pill voice-pill-speed" },
        { label: `Pitch: ${nextVoice.pitch || "Natural"}`, cls: "voice-pill voice-pill-pitch" },
        { label: `Gender: ${nextVoice.gender || "Neutral"}`, cls: "voice-pill" },
        { label: `Tone: ${nextVoice.tone || "Balanced"}`, cls: "voice-pill" },
        { label: `Engine: ${nextVoice.provider_label || "AI Voice"}`, cls: "voice-pill" },
      ];
      specs.forEach(s => {
        const pill = document.createElement("span");
        pill.className = s.cls;
        pill.textContent = s.label;
        vdPills.appendChild(pill);
      });
    }

    const prevVoice = currentActiveVoiceId ? voicesCatalog[currentActiveVoiceId] : null;
    if (voiceChangeBanner) {
      if (isUserSwitch && prevVoice && prevVoice.id !== nextVoice.id) {
        const prevName = prevVoice.short_name || prevVoice.name || prevVoice.id;
        voiceChangeBanner.innerHTML = "";

        const header = document.createElement("div");
        header.style.fontWeight = "600";
        header.style.marginBottom = "4px";
        header.textContent = `Switched from ${prevName} → ${nextName}`;
        voiceChangeBanner.appendChild(header);

        const diffFields = [
          { key: "Speed", oldVal: prevVoice.speed || "1.0x", newVal: nextVoice.speed || "1.0x" },
          { key: "Pitch", oldVal: prevVoice.pitch || "Natural", newVal: nextVoice.pitch || "Natural" },
          { key: "Gender", oldVal: prevVoice.gender || "Neutral", newVal: nextVoice.gender || "Neutral" },
          { key: "Tone", oldVal: prevVoice.tone || "Balanced", newVal: nextVoice.tone || "Balanced" },
          { key: "Engine", oldVal: prevVoice.provider_label || "AI Voice", newVal: nextVoice.provider_label || "AI Voice" },
        ];

        const diffsWrap = document.createElement("div");
        const changed = diffFields.filter(d => d.oldVal !== d.newVal);
        if (changed.length > 0) {
          changed.forEach(d => {
            const chip = document.createElement("span");
            chip.className = "voice-diff-chip";
            chip.textContent = `${d.key}: ${d.oldVal} → ${d.newVal}`;
            diffsWrap.appendChild(chip);
          });
        } else {
          const chip = document.createElement("span");
          chip.className = "voice-diff-chip";
          chip.textContent = "Speaker profile changed (Speed & Pitch unchanged)";
          diffsWrap.appendChild(chip);
        }
        voiceChangeBanner.appendChild(diffsWrap);
        voiceChangeBanner.classList.remove("hidden");
        voiceChangeBanner.style.display = "block";
      } else if (!isUserSwitch) {
        voiceChangeBanner.style.display = "none";
      }
    }

    currentActiveVoiceId = newId;
  }

  async function loadVoices() {
    try {
      const previousSelectedId = voiceSelect ? voiceSelect.value : "";
      const res = await fetch("/api/voices", { cache: "no-store" });
      const voices = await res.json();
      Object.keys(voicesCatalog).forEach(k => delete voicesCatalog[k]);
      voiceSelect.innerHTML = "";
      voices.forEach(v => {
        voicesCatalog[v.id] = v;
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = v.name;
        opt.dataset.baseLabel = v.name;
        voiceSelect.appendChild(opt);
      });
      const noVoiceMeta = {
        id: "none",
        name: "No Narration (Original Audio Only)",
        short_name: "No Narration",
        gender: "N/A",
        tone: "Original Audio",
        description: "Original video audio only (no AI voiceover).",
        speed: "1.0x",
        speed_numeric: 1.0,
        pitch: "Original",
        pitch_percent: "0%",
        provider_label: "None",
      };
      voicesCatalog["none"] = noVoiceMeta;
      const noVoiceOpt = document.createElement("option");
      noVoiceOpt.value = "none";
      noVoiceOpt.textContent = noVoiceMeta.name;
      noVoiceOpt.dataset.baseLabel = noVoiceMeta.name;
      voiceSelect.appendChild(noVoiceOpt);

      if (previousSelectedId && previousSelectedId !== "en-US-ChristopherNeural" && voicesCatalog[previousSelectedId]) {
        voiceSelect.value = previousSelectedId;
      } else if (voicesCatalog["adam_high_pitch"]) {
        voiceSelect.value = "adam_high_pitch";
      } else if (previousSelectedId && voicesCatalog[previousSelectedId]) {
        voiceSelect.value = previousSelectedId;
      }
      currentActiveVoiceId = "";
      updateVoiceDetailsUI(false);
    } catch (e) {
      console.warn("Could not load voices:", e);
    }
  }

  async function loadRecentJobs() {
    try {
      const res = await fetch("/api/jobs?limit=100", { cache: "no-store" });
      const jobs = await res.json();
      if (workspaceJobsCount) {
        workspaceJobsCount.textContent = `${jobs.length} Recent Job${jobs.length === 1 ? "" : "s"}`;
      }
      if (!jobs.length) return;

      jobsTbody.innerHTML = "";
      jobs.forEach(j => {
        const tr = document.createElement("tr");
        const statusClass = j.status === "published" ? "badge-success" : (j.status === "failed" ? "badge-danger" : "badge-accent");
        
        const canPreview = Boolean(j.video_path || j.preview_url);
        let actionBtn = "";
        if (canPreview) {
          actionBtn = `<button type="button" class="btn btn-secondary btn-xs" onclick="event.stopPropagation(); window.previewJobVideo('${j.id}')">View</button>`;
          tr.style.cursor = "pointer";
          tr.title = "Click to preview this Short";
          tr.addEventListener("click", () => window.previewJobVideo(j.id));
        }

        tr.innerHTML = `
          <td><code>${j.id}</code></td>
          <td><span class="badge badge-accent">${j.mode.toUpperCase()}</span></td>
          <td><strong>${escapeHtml(j.title || j.source_title || j.script?.slice(0, 40) || 'Short')}</strong></td>
          <td>${j.duration ? j.duration + 's' : j.target_duration + 's'}</td>
          <td><span class="badge ${statusClass}">${j.status}</span></td>
          <td class="text-muted">${formatDate(j.created_at)}</td>
          <td>${actionBtn}</td>
        `;
        jobsTbody.appendChild(tr);
      });
    } catch (e) {
      console.warn("Could not load jobs:", e);
    }
  }

  async function loadUploadHistory() {
    try {
      const res = await fetch("/api/uploads?limit=30");
      const uploads = await res.json();
      if (!uploads.length) return;

      uploadsTbody.innerHTML = "";
      uploads.forEach(u => {
        const tr = document.createElement("tr");
        const statusBadge = u.status === "success" ? "badge-success" : "badge-warning";
        const ytLink = u.youtube_video_url ? `<a href="${u.youtube_video_url}" target="_blank" style="color: #6366f1; text-decoration: underline;">Watch Short ↗</a>` : "-";
        const privacyDisplay = u.scheduled_at
          ? `<span class="badge" style="background: rgba(0, 210, 255, 0.15); color: #00d2ff;"><span class="material-icons-round" style="font-size: 11px; vertical-align: middle;">schedule</span> Scheduled</span><div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">${formatDate(u.scheduled_at)}</div>`
          : u.privacy_status;

        tr.innerHTML = `
          <td>#${u.id}</td>
          <td><code>${u.job_id}</code></td>
          <td><strong>${escapeHtml(u.title || "YouTube Short")}</strong></td>
          <td>${privacyDisplay}</td>
          <td><span class="badge ${statusBadge}">${u.status}</span></td>
          <td class="text-muted">${formatDate(u.uploaded_at)}</td>
          <td>${ytLink}</td>
        `;
        uploadsTbody.appendChild(tr);
      });
    } catch (e) {
      console.warn("Could not load upload history:", e);
    }
  }

  async function loadSettings() {
    try {
      const res = await fetch("/api/settings");
      const s = await res.json();
      if (s.elevenlabs_configured) {
        document.getElementById("setting-elevenlabs-key").placeholder = s.elevenlabs_api_key_masked;
      }
      if (s.llm_configured) {
        document.getElementById("setting-llm-key").placeholder = s.llm_api_key_masked;
      }
      document.getElementById("setting-llm-provider").value = s.llm_provider || "gemini";
      if (s.youtube_configured) {
        settingYtStatus.innerHTML = `<span class="badge badge-success">Connected: ${s.youtube_channel_name}</span>`;
      }
      if (s.youtube_client_id) {
        document.getElementById("setting-yt-client-id").value = s.youtube_client_id;
      }
      document.getElementById("setting-daily-limit").value = s.daily_upload_limit || 5;
      document.getElementById("setting-default-privacy").value = s.default_privacy || "private";
    } catch (e) {
      console.warn("Could not load settings:", e);
    }
  }

  async function saveSettings() {
    const payload = {
      llm_provider: document.getElementById("setting-llm-provider").value,
      daily_upload_limit: document.getElementById("setting-daily-limit").value,
      default_privacy: document.getElementById("setting-default-privacy").value,
    };

    const elKey = document.getElementById("setting-elevenlabs-key").value.trim();
    if (elKey) payload.elevenlabs_api_key = elKey;

    const llmKey = document.getElementById("setting-llm-key").value.trim();
    if (llmKey) payload.llm_api_key = llmKey;

    const ytClientId = document.getElementById("setting-yt-client-id").value.trim();
    if (ytClientId) payload.youtube_client_id = ytClientId;

    const ytClientSecret = document.getElementById("setting-yt-client-secret").value.trim();
    if (ytClientSecret) payload.youtube_client_secret = ytClientSecret;

    try {
      btnSaveSettings.disabled = true;
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        showToast("Settings saved successfully!", "success");
        settingsModal.classList.add("hidden");
        loadVoices();
        checkSystemAndChannelStatus();
      } else {
        showToast("Failed to save settings.", "error");
      }
    } catch (e) {
      showToast(`Error saving settings: ${e.message}`, "error");
    } finally {
      btnSaveSettings.disabled = false;
    }
  }

  function isPrivateLanHost(hostname) {
    if (!hostname) return false;
    if (/^192\.168\./.test(hostname) || /^10\./.test(hostname) || /^169\.254\./.test(hostname)) {
      return true;
    }
    const m172 = hostname.match(/^172\.(\d+)\./);
    if (m172) {
      const oct = parseInt(m172[1], 10);
      if (oct >= 16 && oct <= 31) return true;
    }
    return false;
  }

  async function startYouTubeOAuthFlow() {
    const clientId = document.getElementById("setting-yt-client-id").value.trim();
    const clientSecret = document.getElementById("setting-yt-client-secret").value.trim();
    let redirectUri = `${window.location.origin}/`;

    if (!clientId) {
      showToast("Please enter your Google OAuth Client ID first.", "error");
      return;
    }

    if (isPrivateLanHost(window.location.hostname)) {
      const portPart = window.location.port ? `:${window.location.port}` : "";
      const localhostRedirect = `http://localhost${portPart}/`;
      const ok = confirm(
        `Google OAuth blocks private Wi-Fi IP addresses (${window.location.hostname}).\n\n` +
        `Click OK to authorize using ${localhostRedirect} instead (works on the host PC — make sure ${localhostRedirect} is added to your Google Cloud Authorized Redirect URIs).\n\n` +
        `If you are on a phone/tablet, click Cancel and authorize once from ${localhostRedirect} on your PC.`
      );
      if (!ok) return;
      redirectUri = localhostRedirect;
    }

    try {
      const res = await fetch("/api/youtube/auth-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_id: clientId, client_secret: clientSecret, redirect_uri: redirectUri }),
      });

      const data = await safeFetchJson(res, "Failed to get auth URL");
      sessionStorage.setItem("yt_client_id", clientId);
      if (clientSecret) sessionStorage.setItem("yt_client_secret", clientSecret);
      if (data.state) sessionStorage.setItem("yt_oauth_state", data.state);
      if (data.code_verifier) sessionStorage.setItem("yt_code_verifier", data.code_verifier);
      window.location.href = data.auth_url;
    } catch (e) {
      showToast(`OAuth initialization error: ${e.message}`, "error");
    }
  }

  async function checkOAuthCallbackUrl() {
    const urlParams = new URLSearchParams(window.location.search);
    const code = urlParams.get("code");
    const state = urlParams.get("state") || sessionStorage.getItem("yt_oauth_state") || "";
    if (!code) return;

    const clientId = sessionStorage.getItem("yt_client_id") || "";
    const clientSecret = sessionStorage.getItem("yt_client_secret") || "";
    const codeVerifier = sessionStorage.getItem("yt_code_verifier") || "";
    const redirectUri = `${window.location.origin}/`;

    try {
      window.history.replaceState({}, document.title, window.location.pathname);

      const res = await fetch("/api/youtube/callback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client_id: clientId,
          client_secret: clientSecret,
          redirect_uri: redirectUri,
          code: code,
          state: state,
          code_verifier: codeVerifier,
        }),
      });

      const data = await safeFetchJson(res, "OAuth exchange failed");
      showToast(`YouTube Channel connected: ${data.details.channel_title}!`, "success");
      sessionStorage.removeItem("yt_client_id");
      sessionStorage.removeItem("yt_client_secret");
      sessionStorage.removeItem("yt_oauth_state");
      sessionStorage.removeItem("yt_code_verifier");
      checkSystemAndChannelStatus();
    } catch (e) {
      showToast(`OAuth error: ${e.message}`, "error");
      console.warn("Callback handling error:", e);
    }
  }

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

  function showToast(message, type = "info", durationMs = 4200) {
    if (!toastContainer) {
      console.log(`[${type}] ${message}`);
      return;
    }
    const toast = document.createElement("div");
    toast.className = `toast-item toast-${type}`;
    const iconName = type === "success" ? "check_circle" : (type === "error" ? "error" : "info");
    toast.innerHTML = `
      <span class="material-icons-round toast-icon">${iconName}</span>
      <span class="toast-msg">${escapeHtml(String(message || ""))}</span>
    `;
    toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(8px)";
      toast.style.transition = "all 0.2s ease";
      setTimeout(() => toast.remove(), 220);
    }, durationMs);
  }

  function formatStatus(status) {
    if (!status) return "Processing";
    return status.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
  }

  function formatDate(isoStr) {
    if (!isoStr) return "-";
    try {
      const d = new Date(isoStr);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' ' + d.toLocaleDateString();
    } catch {
      return isoStr;
    }
  }

  function escapeHtml(str) {
    if (!str) return "";
    return str.replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m]);
  }
});
