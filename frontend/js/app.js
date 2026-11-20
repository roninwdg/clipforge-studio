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
  let currentMode = "streamer"; // "streamer" (AI Stream Clipper), "reddit", "parkour"
  let currentDuration = 30;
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
  const modeTabs = document.querySelectorAll(".mode-tab");
  const modeStreamerFields = document.getElementById("mode-streamer-fields");
  const modeParkourFields = document.getElementById("mode-parkour-fields");
  const modeRedditFields = document.getElementById("mode-reddit-fields");

  const generatorForm = document.getElementById("generator-form");
  const btnGenerate = document.getElementById("btn-generate");
  const btnQuickTest = document.getElementById("btn-quick-test");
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
  }

  function updateModeFields() {
    modeStreamerFields.classList.toggle("hidden", currentMode !== "streamer");
    modeRedditFields.classList.toggle("hidden", currentMode !== "reddit");
    modeParkourFields.classList.toggle("hidden", currentMode !== "parkour");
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

      await loadAllMediaSources();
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
      alert(`Success! Uploaded ${type}: ${data.filename}`);
      await loadAllMediaSources();

      if (targetSelect) {
        targetSelect.value = data.filename;
      }
    } catch (e) {
      alert(`Upload error: ${e.message}`);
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
      const res = await fetch("/api/media/sources");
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
    } else if (currentMode === "reddit") {
      payload.topic = document.getElementById("reddit-custom-prompt").value.trim();
      payload.subreddit = document.getElementById("reddit-subreddit").value;
      payload.background_id = redditBgSelect.value;
      payload.music_track = redditMusicSelect.value;
    } else if (currentMode === "parkour") {
      payload.topic = document.getElementById("parkour-topic").value.trim() || "Amazing Mind-Blowing Facts";
      payload.background_id = parkourBgSelect.value;
      payload.music_track = parkourMusicSelect.value;
    }

    await startJob(payload);
  }

  async function triggerTestMode() {
    await startJob({
      mode: "test",
      target_duration: 8,
      voice_id: "en-US-ChristopherNeural",
      caption_style: "mrbeast",
      music_track: "chill_ambient.aac",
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

  function onJobComplete(job) {
    activeJobId = job.id;
    jobProgressFill.style.width = "100%";
    jobPctLabel.textContent = "100%";

    if (job.preview_url) {
      playerPlaceholder.classList.add("hidden");
      videoSource.src = job.preview_url;
      playerVideo.load();
      playerVideo.play().catch(() => {});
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

    loadRecentJobs();
    loadUploadHistory();
  }

  window.previewJobVideo = async function(jobId) {
    try {
      const res = await fetch(`/api/jobs/${jobId}`);
      if (res.ok) {
        const job = await res.json();
        onJobComplete(job);
        window.scrollTo({ top: 300, behavior: "smooth" });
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
      btnPublishNow.disabled = true;
      btnPublishNow.innerHTML = `<span class="material-icons-round">hourglass_top</span> Uploading to YouTube...`;

      const payload = {
        title: metaTitleInput.value.trim(),
        description: metaDescInput.value.trim(),
        tags: metaTagsInput.value.trim(),
        privacy_status: privacySelect.value,
      };

      const res = await fetch(`/api/jobs/${activeJobId}/publish`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await safeFetchJson(res, "Failed to publish video");
      btnPublishNow.innerHTML = `<span class="material-icons-round">check_circle</span> Published Successfully!`;
      alert(`Success! Video published to YouTube: ${data.video_url}`);

      checkSystemAndChannelStatus();
      loadUploadHistory();
      loadRecentJobs();
    } catch (e) {
      alert(`Upload error: ${e.message}`);
      btnPublishNow.disabled = false;
      btnPublishNow.innerHTML = `<span class="material-icons-round">cloud_upload</span> Publish to YouTube Channel`;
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
        settingYtStatus.innerHTML = `<span class="badge badge-success">✅ Connected: ${data.channel_name}</span>`;
        alert(`Connection verified! Active channel: ${data.channel_name}`);
        checkSystemAndChannelStatus();
      } else {
        settingYtStatus.innerHTML = `<span class="badge badge-warning">❌ ${data.error}</span>`;
        alert(`YouTube Connection Test:\n${data.error}`);
      }
    } catch (e) {
      alert(`Connection test failed: ${e.message}`);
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
    } catch (e) {
      console.warn("Could not fetch status:", e);
    }
  }

  async function loadVoices() {
    try {
      const res = await fetch("/api/voices");
      const voices = await res.json();
      voiceSelect.innerHTML = "";
      voices.forEach(v => {
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = v.name;
        voiceSelect.appendChild(opt);
      });
      const noVoiceOpt = document.createElement("option");
      noVoiceOpt.value = "none";
      noVoiceOpt.textContent = "No Narration (Original Audio Only)";
      voiceSelect.appendChild(noVoiceOpt);
    } catch (e) {
      console.warn("Could not load voices:", e);
    }
  }

  async function loadRecentJobs() {
    try {
      const res = await fetch("/api/jobs?limit=25");
      const jobs = await res.json();
      if (!jobs.length) return;

      jobsTbody.innerHTML = "";
      jobs.forEach(j => {
        const tr = document.createElement("tr");
        const statusClass = j.status === "published" ? "badge-success" : (j.status === "failed" ? "badge-warning" : "badge-accent");
        
        let actionBtn = "";
        if (j.video_path) {
          actionBtn = `<button class="btn btn-secondary btn-xs" onclick="window.previewJobVideo('${j.id}')">View</button>`;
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

        tr.innerHTML = `
          <td>#${u.id}</td>
          <td><code>${u.job_id}</code></td>
          <td><strong>${escapeHtml(u.title || "YouTube Short")}</strong></td>
          <td>${u.privacy_status}</td>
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
        alert("Settings saved successfully!");
        settingsModal.classList.add("hidden");
        loadVoices();
        checkSystemAndChannelStatus();
      } else {
        alert("Failed to save settings.");
      }
    } catch (e) {
      alert(`Error saving settings: ${e.message}`);
    } finally {
      btnSaveSettings.disabled = false;
    }
  }

  async function startYouTubeOAuthFlow() {
    const clientId = document.getElementById("setting-yt-client-id").value.trim();
    const clientSecret = document.getElementById("setting-yt-client-secret").value.trim();
    const redirectUri = `${window.location.origin}/`;

    if (!clientId || !clientSecret) {
      alert("Please enter both Google OAuth Client ID and Client Secret first.");
      return;
    }

    try {
      const res = await fetch("/api/youtube/auth-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_id: clientId, client_secret: clientSecret, redirect_uri: redirectUri }),
      });

      const data = await safeFetchJson(res, "Failed to get auth URL");
      sessionStorage.setItem("yt_client_id", clientId);
      sessionStorage.setItem("yt_client_secret", clientSecret);
      if (data.state) sessionStorage.setItem("yt_oauth_state", data.state);
      if (data.code_verifier) sessionStorage.setItem("yt_code_verifier", data.code_verifier);
      window.location.href = data.auth_url;
    } catch (e) {
      alert(`OAuth initialization error: ${e.message}`);
    }
  }

  async function checkOAuthCallbackUrl() {
    const urlParams = new URLSearchParams(window.location.search);
    const code = urlParams.get("code");
    const state = urlParams.get("state") || sessionStorage.getItem("yt_oauth_state") || "";
    if (!code) return;

    const clientId = sessionStorage.getItem("yt_client_id");
    const clientSecret = sessionStorage.getItem("yt_client_secret");
    const codeVerifier = sessionStorage.getItem("yt_code_verifier") || "";
    const redirectUri = `${window.location.origin}/`;

    if (!clientId || !clientSecret) return;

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
      alert(`YouTube Channel connected: ${data.details.channel_title}!`);
      sessionStorage.removeItem("yt_client_id");
      sessionStorage.removeItem("yt_client_secret");
      sessionStorage.removeItem("yt_oauth_state");
      sessionStorage.removeItem("yt_code_verifier");
      checkSystemAndChannelStatus();
    } catch (e) {
      alert(`OAuth error: ${e.message}`);
      console.warn("Callback handling error:", e);
    }
  }

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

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
