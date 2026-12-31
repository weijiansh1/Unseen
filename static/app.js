/* CutForge Studio v2.0 — Multi-Track NLE with Proxy, V2 PiP, Color, Transitions, Keyframes, Ripple & AI */

const state = {
  media: new Map(),
  clips: [],
  selectedIds: new Set(),
  playhead: 0,
  playing: false,
  pxPerSec: 65,
  snap: true,
  ripple: true,
  filter: "all",
  activeFolder: "__ALL__",
  collapsedFolders: new Set(),
  bpm: null,
  beats: [],
  aspect: "16:9",
  chatHistory: [],
  trackState: {
    T1: { muted: false, locked: false },
    V2: { muted: false, locked: false },
    V1: { muted: false, locked: false },
    A1: { muted: false, locked: false },
    A2: { muted: false, locked: false },
  },
  gpuEncoder: null,
  liveRev: 0,
  isDragging: false,
  rightTab: "inspector",
  undoStack: [],
  redoStack: [],
};

const videoCache = new Map();
const imageCache = new Map();
const audioCache = new Map();

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const canvas = $("#previewCanvas");
const ctx = canvas.getContext("2d");

let rafId = null;
let lastFrameTs = 0;

function uid() { return Math.random().toString(36).slice(2, 10); }
function round3(n) { return Math.round(n * 1000) / 1000; }

function fmtTime(sec) {
  sec = Math.max(0, sec || 0);
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const cs = Math.floor((sec - Math.floor(sec)) * 100);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(cs).padStart(2, "0")}`;
}

function showToast(msg, ms = 2800) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), ms);
}

function getTimelineDuration() {
  if (!state.clips.length) return 0;
  return Math.max(...state.clips.map((c) => c.start + c.duration));
}

function primarySelected() {
  for (const id of state.selectedIds) {
    const c = state.clips.find((x) => x.id === id);
    if (c) return c;
  }
  return null;
}

function pushUndo() {
  state.undoStack.push(JSON.stringify(state.clips));
  if (state.undoStack.length > 40) state.undoStack.shift();
  state.redoStack = [];
}

function undo() {
  if (!state.undoStack.length) return showToast("没有可撤销的操作");
  state.redoStack.push(JSON.stringify(state.clips));
  state.clips = JSON.parse(state.undoStack.pop());
  state.selectedIds.clear();
  renderAll();
  showToast("已撤销");
}

function redo() {
  if (!state.redoStack.length) return showToast("没有可重做的操作");
  state.undoStack.push(JSON.stringify(state.clips));
  state.clips = JSON.parse(state.redoStack.pop());
  state.selectedIds.clear();
  renderAll();
  showToast("已重做");
}

// ---------- Capabilities & Media Pool ----------
async function loadCapabilities() {
  try {
    const res = await fetch("/api/capabilities");
    const cap = await res.json();
    state.gpuEncoder = cap.gpuEncoder;
    $("#gpuBadge").textContent = cap.gpuLabel;
    $("#expGpuLabel").textContent = cap.gpuLabel;
    $("#expUseGpu").checked = !!cap.gpuEncoder;
    $("#expUseGpu").disabled = !cap.gpuEncoder;
  } catch {}
}

async function loadMediaList() {
  const res = await fetch("/api/media");
  const data = await res.json();
  state.media.clear();
  for (const item of data.items || []) state.media.set(item.id, item);
  renderMediaPool();
}

function getItemFolder(m) {
  if (m.folder) return m.folder;
  if (m.path) {
    const parts = m.path.replace(/\\/g, "/").split("/");
    return parts.length >= 2 ? parts[parts.length - 2] : "根目录";
  }
  return "根目录";
}

function renderFolderTree() {
  const list = $("#folderTreeList");
  if (!list) return;

  // Build hierarchical multi-level tree: node = { name, key, count, children: Map }
  const root = { name: "全部目录", key: "__ALL__", count: 0, children: new Map() };
  for (const m of state.media.values()) {
    if (state.filter !== "all" && m.kind !== state.filter) continue;
    root.count++;
    const f = getItemFolder(m);
    const parts = f.split("/").filter(Boolean);
    let node = root;
    let acc = "";
    for (const part of parts) {
      acc = acc ? `${acc}/${part}` : part;
      if (!node.children.has(part)) {
        node.children.set(part, { name: part, key: acc, count: 0, children: new Map() });
      }
      node = node.children.get(part);
      node.count++;
    }
  }

  list.innerHTML = "";
  const renderNode = (node, depth) => {
    const hasKids = node.children.size > 0;
    const isCollapsed = state.collapsedFolders.has(node.key);
    const row = document.createElement("div");
    row.className = "tree-row" + (state.activeFolder === node.key ? " active" : "");
    row.style.paddingLeft = (4 + depth * 14) + "px";

    const arrowHtml = hasKids
      ? `<span class="tree-arrow" data-toggle="${node.key}">${isCollapsed ? "▸" : "▾"}</span>`
      : `<span class="tree-arrow" style="opacity:0;">·</span>`;

    row.innerHTML = `
      <span class="tree-row-left">
        ${arrowHtml}
        <svg viewBox="0 0 24 24" style="width:12px;height:12px;opacity:.85;"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
        <span class="tree-label" title="${node.key === '__ALL__' ? '全部目录' : node.key}">${node.name}</span>
      </span>
      <span class="tree-cnt">${node.count}</span>
    `;
    const arr = row.querySelector("[data-toggle]");
    if (arr) {
      arr.onclick = (e) => {
        e.stopPropagation();
        if (state.collapsedFolders.has(node.key)) state.collapsedFolders.delete(node.key);
        else state.collapsedFolders.add(node.key);
        renderFolderTree();
      };
    }
    row.onclick = () => {
      state.activeFolder = node.key;
      renderMediaPool();
    };
    list.appendChild(row);

    if (hasKids && !isCollapsed) {
      const sortedKids = Array.from(node.children.values()).sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
      for (const kid of sortedKids) renderNode(kid, depth + 1);
    }
  };

  renderNode(root, 0);
}

function renderMediaPool() {
  const grid = $("#mediaGrid");
  const presets = $("#presetList");
  const trPanel = $("#transcriptPanel");
  const treeBox = $("#folderTreeBox");
  const isSpecial = state.filter === "presets" || state.filter === "transcript";
  grid.classList.toggle("hidden", isSpecial);
  treeBox.classList.toggle("hidden", isSpecial);
  presets.classList.toggle("hidden", state.filter !== "presets");
  trPanel.classList.toggle("hidden", state.filter !== "transcript");
  if (state.filter === "presets") return;
  if (state.filter === "transcript") { renderTranscriptList(); return; }
  renderFolderTree();
  grid.innerHTML = "";

  const items = Array.from(state.media.values()).filter((m) => {
    if (state.filter !== "all" && m.kind !== state.filter) return false;
    if (state.activeFolder !== "__ALL__") {
      const f = getItemFolder(m);
      if (f !== state.activeFolder && !f.startsWith(state.activeFolder + "/")) return false;
    }
    return true;
  });
  if (!items.length) {
    grid.innerHTML = `<div style="grid-column:1/-1;color:var(--text-sub);text-align:center;padding:24px 8px;line-height:1.6;">暂无素材。<br/>输入本地路径点「扫描」或点「+ 导入」。</div>`;
    return;
  }

  for (const m of items) {
    const card = document.createElement("div");
    card.className = "media-card";
    const thumbHtml = m.thumb ? `<img src="${m.thumb}" loading="lazy" />` : `<div class="media-audio-icon">${m.kind === "audio" ? "🎵" : "🎬"}</div>`;
    const tagCls = m.kind === "video" ? "tag-video" : m.kind === "image" ? "tag-image" : "tag-audio";
    const tagLbl = m.kind === "video" ? "视频" : m.kind === "image" ? "图片" : "音频";
    const proxyBadge = m.proxyStatus === "ready"
      ? `<span class="proxy-tag" title="720p 代理就绪，预览丝滑">代理</span>`
      : m.proxyStatus === "building"
      ? `<span class="proxy-tag building" title="后台生成代理中">代理中</span>` : "";

    const dupBadge = m.isDuplicate ? `<span class="dup-tag" title="与 ${m.duplicateOf || '其他照片'} 高度相似">疑似重复</span>` : "";
    const aiBadge = m.aiTags?.length ? `<span class="ai-score-tag" title="${m.aiDesc || ''}">${m.aiTags[0]} · ${m.aiScore || 8}分</span>` : "";
    const v2Btn = m.kind !== "audio" ? `<button class="card-btn v2-btn" data-act="addV2" title="添加到 V2 画中画轨">+ V2</button>` : "";
    const bpmBtn = (m.kind === "audio" || (m.kind === "video" && m.hasAudio))
      ? `<button class="card-btn bpm-btn" data-act="bpm">${m.bpm ? m.bpm + "B" : "BPM"}</button>` : "";
    const trBtn = (m.kind === "audio" || (m.kind === "video" && m.hasAudio))
      ? `<button class="card-btn" data-act="tr" title="识别台词/高能语音段">${m.transcript?.length ? "台词" : "转字"}</button>` : "";

    card.innerHTML = `
      <div class="media-thumb">
        ${thumbHtml}
        <span class="media-kind-tag ${tagCls}">${tagLbl}</span>
        ${proxyBadge}
        ${dupBadge || aiBadge}
        <span class="media-dur">${fmtTime(m.duration)}</span>
      </div>
      <div class="media-info">
        <div class="media-name" title="${m.name}">${m.name}</div>
        <div class="media-actions">
          <button class="card-btn" data-act="addMain">${m.kind === "audio" ? "+ A1" : "+ V1"}</button>
          ${v2Btn}
          ${bpmBtn}
          ${trBtn}
        </div>
      </div>
    `;
    card.querySelector('[data-act="addMain"]').onclick = () => addMediaToTimeline(m, m.kind === "audio" ? "A1" : "V1");
    const bV2 = card.querySelector('[data-act="addV2"]');
    if (bV2) bV2.onclick = () => addMediaToTimeline(m, "V2");
    const bBpm = card.querySelector('[data-act="bpm"]');
    if (bBpm) bBpm.onclick = () => runAnalyzeBpm(m.id);
    const bTr = card.querySelector('[data-act="tr"]');
    if (bTr) bTr.onclick = () => runTranscribe(m.id);
    grid.appendChild(card);
  }
}

async function scanLocalFolder() {
  const folder = $("#folderInput").value.trim();
  if (!folder) return showToast("请先输入文件夹路径");
  $("#btnScanFolder").textContent = "扫描中...";
  $("#btnScanFolder").disabled = true;
  try {
    const res = await fetch("/api/scan-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder, recursive: true, limit: 120 }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || "扫描失败");
    const data = await res.json();
    for (const item of data.items || []) state.media.set(item.id, item);
    renderMediaPool();
    showToast(`已导入 ${data.items.length} 个素材（4K/高帧素材已自动开启后台代理）`);
  } catch (e) {
    showToast("扫描失败: " + e.message, 3500);
  } finally {
    $("#btnScanFolder").textContent = "扫描";
    $("#btnScanFolder").disabled = false;
  }
}

async function uploadFiles(fileList) {
  if (!fileList || !fileList.length) return;
  const fd = new FormData();
  for (const f of fileList) fd.append("files", f);
  showToast(`正在上传 ${fileList.length} 个文件...`);
  const res = await fetch("/api/upload", { method: "POST", body: fd });
  const data = await res.json();
  for (const item of data.items || []) state.media.set(item.id, item);
  renderMediaPool();
  showToast(`导入成功 (${data.items.length} 个)`);
}

async function runAnalyzeBpm(mediaId) {
  showToast("正在分析低频鼓点 BPM...");
  try {
    const res = await fetch(`/api/analyze-bpm/${mediaId}`, { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || "分析失败");
    const data = await res.json();
    const m = state.media.get(mediaId);
    if (m) { m.bpm = data.bpm; m.beats = data.beats; }
    state.bpm = data.bpm;
    state.beats = data.beats;
    $("#bpmBadge").classList.remove("hidden");
    $("#bpmText").textContent = `${data.bpm} BPM`;
    renderMediaPool();
    renderBeats();
    showToast(`检测到 ${data.bpm} BPM，已生成 ${data.beats.length} 条节拍吸附线`);
  } catch (e) {
    showToast("BPM 分析失败: " + e.message, 3500);
  }
}

async function runTranscribe(mediaId) {
  showToast("正在识别语音与有效台词段...");
  try {
    const res = await fetch(`/api/transcribe/${mediaId}`, { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || "识别失败");
    const data = await res.json();
    const m = state.media.get(mediaId);
    if (m) m.transcript = data.segments || [];
    renderMediaPool();
    showToast(`识别完成 (${data.segments.length} 段)，已存入「台词」标签页`);
  } catch (e) {
    showToast("识别失败: " + e.message);
  }
}

function renderTranscriptList() {
  const list = $("#transcriptList");
  const kw = ($("#transcriptSearch").value || "").trim().toLowerCase();
  list.innerHTML = "";
  const rows = [];
  for (const m of state.media.values()) {
    for (const seg of (m.transcript || [])) {
      if (!kw || seg.text.toLowerCase().includes(kw) || m.name.toLowerCase().includes(kw)) {
        rows.push({ m, seg });
      }
    }
  }
  if (!rows.length) {
    list.innerHTML = `<div style="color:var(--text-muted);text-align:center;padding:24px 10px;line-height:1.6;">暂无台词记录。<br/>先在「全部/视频」中点击素材的 <b>转字</b> 按钮。</div>`;
    return;
  }
  for (const { m, seg } of rows) {
    const div = document.createElement("div");
    div.className = "tr-item";
    div.innerHTML = `
      <div class="tr-item-top">
        <span class="tr-time">${fmtTime(seg.start)} → ${fmtTime(seg.end)}</span>
        <span class="tr-src" title="${m.name}">${m.name}</span>
        <button class="card-btn" style="flex:0 0 auto;padding:0 7px;">+ 切入</button>
      </div>
      <div class="tr-text">${seg.text}</div>
    `;
    div.querySelector("button").onclick = () => {
      pushUndo();
      const track = m.kind === "audio" ? "A1" : "V1";
      const dur = Math.max(0.5, round3(seg.end - seg.start));
      const clip = defaultClipProps({
        mediaId: m.id, track, kind: m.kind, name: seg.text.slice(0, 18),
        start: round3(findTrackEnd(track)), inPoint: round3(seg.start), duration: dur,
        maxDuration: m.duration || 30,
      });
      state.clips.push(clip);
      state.selectedIds = new Set([clip.id]);
      renderAll();
      showToast(`已精准切入 ${track}: ${fmtTime(seg.start)}–${fmtTime(seg.end)}`);
    };
    list.appendChild(div);
  }
}

let _latestMcpSnippet = "";
async function loadAgentClientsUI() {
  try {
    const res = await fetch("/api/mcp/clients");
    const data = await res.json();
    _latestMcpSnippet = data.snippet || "";
    const grid = $("#agentCardsGrid");
    grid.innerHTML = "";
    for (const c of data.clients || []) {
      const card = document.createElement("div");
      card.className = "agent-card" + (c.connected ? " connected" : "");
      const isGeneric = c.id === "deepseek_harness";
      const badge = isGeneric
        ? `<span class="agent-status">通用 / API</span>`
        : c.connected
        ? `<span class="agent-status on">已连接</span>`
        : `<span class="agent-status">${c.detected ? "已检测到" : "未连接"}</span>`;
      const btnText = isGeneric ? "复制配置 / 切 DeepSeek" : (c.connected ? "断开连接" : "一键连接");
      const btnCls = isGeneric ? "btn-subtle compact" : (c.connected ? "btn-subtle compact danger" : "btn-primary compact");

      card.innerHTML = `
        <div class="agent-card-top">
          <span class="agent-name">${c.name}</span>
          ${badge}
        </div>
        <div class="agent-note" title="${c.configPath}">${c.note}</div>
        <button class="${btnCls}" style="width:100%;">${btnText}</button>
      `;
      card.querySelector("button").onclick = async () => {
        if (isGeneric) {
          if (_latestMcpSnippet && navigator.clipboard) {
            navigator.clipboard.writeText(_latestMcpSnippet).catch(() => {});
          }
          $("#agentConnBox").classList.add("hidden");
          $("#aiCfgBox").classList.remove("hidden");
          $("#cfgBaseUrl").value = "https://api.deepseek.com/v1";
          $("#cfgModel").value = "deepseek-chat";
          showToast("已复制通用 MCP JSON，并已为你切到 DeepSeek 预设！");
          return;
        }
        const method = c.connected ? "DELETE" : "POST";
        const r = await fetch(`/api/mcp/connect/${c.id}`, { method });
        const out = await r.json();
        await loadAgentClientsUI();
        showToast(out.message || "操作完成", 3500);
      };
      grid.appendChild(card);
    }
  } catch {}
}

// ---------- AI Config, Vision Tagging & Natural-Language Director ----------
async function loadAiConfigUI() {
  try {
    const res = await fetch("/api/ai-config");
    const cfg = await res.json();
    $("#cfgBaseUrl").value = cfg.baseUrl || "";
    $("#cfgModel").value = cfg.model || "";
    $("#cfgVisionModel").value = cfg.visionModel || "";
    $("#cfgApiKey").placeholder = cfg.hasKey ? `已保存 (${cfg.apiKeyMasked})，留空保持不变` : "sk-... (Ollama 可留空)";
    $("#aiCfgStatus").textContent = cfg.hasKey || (cfg.baseUrl || "").includes("127.0.0.1")
      ? `已接入真 LLM 导演 (${cfg.model})`
      : "当前：本地规则引擎（填入 Key 即启用真 LLM 导演）";
  } catch {}
}

async function saveAiConfigUI() {
  const payload = {
    provider: "openai_compat",
    baseUrl: $("#cfgBaseUrl").value.trim(),
    apiKey: $("#cfgApiKey").value.trim(),
    model: $("#cfgModel").value.trim(),
    visionModel: $("#cfgVisionModel").value.trim(),
  };
  const res = await fetch("/api/ai-config", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  const d = await res.json();
  $("#cfgApiKey").value = "";
  await loadAiConfigUI();
  showToast(`AI 模型配置已保存 (${d.model})`);
}

async function runBatchVisionTag() {
  const visuals = Array.from(state.media.values()).filter((m) => m.kind !== "audio" && !m.aiTags?.length).slice(0, 8);
  if (!visuals.length) return showToast("当前素材已全部打标，或素材库暂无视频/图片");
  showToast(`正在调用视觉模型看片打标 (${visuals.length} 个素材)...`, 4000);
  let ok = 0;
  for (const m of visuals) {
    const res = await fetch(`/api/ai-vision-tag/${m.id}`, { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || "请先点击「模型设置」配置支持视觉的模型 API", 4500);
      return;
    }
    const d = await res.json();
    m.aiTags = d.tags; m.aiDesc = d.desc; m.aiScore = d.score;
    ok++;
    renderMediaPool();
  }
  showToast(`AI 视觉看片完成：已为 ${ok} 个素材生成语义标签与评分`);
}

function appendChatMsg(role, text, showUndoBtn = false) {
  const box = $("#chatMessages");
  if (!box) return;
  const wrap = document.createElement("div");
  wrap.className = `chat-msg ${role}`;
  wrap.innerHTML = `<div class="chat-bubble">${text.replace(/\n/g, "<br/>")}</div>`;
  if (showUndoBtn) {
    const uBtn = document.createElement("button");
    uBtn.className = "chat-undo-btn";
    uBtn.textContent = "↶ 撤销这一步";
    uBtn.onclick = undo;
    wrap.appendChild(uBtn);
  }
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
}

async function runAiPrompt(promptText, fromChat = false) {
  const prompt = (promptText ?? $("#aiPromptInput").value).trim();
  if (!prompt) return showToast("请输入剪辑指令或点击快捷模板");
  if (fromChat) appendChatMsg("user", prompt);
  showToast("AI 导演正在思考并编排时间线...", 3500);
  try {
    const res = await fetch("/api/ai-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt,
        clips: state.clips,
        selectedIds: Array.from(state.selectedIds),
        playhead: state.playhead,
        bpm: state.bpm,
        beats: state.beats,
        history: state.chatHistory.slice(-8),
      }),
    });
    const data = await res.json();
    pushUndo();
    state.clips = data.clips;
    state.chatHistory.push({ role: "user", content: prompt }, { role: "assistant", content: data.summary || "" });
    if (state.chatHistory.length > 16) state.chatHistory = state.chatHistory.slice(-16);
    renderAll();
    if (fromChat) appendChatMsg("ai", data.summary, true);
    showToast("✨ " + data.summary, 4000);
  } catch (e) {
    if (fromChat) appendChatMsg("ai", "执行失败：" + e.message);
    showToast("AI 指令执行失败: " + e.message);
  }
}

// ---------- Timeline Operations ----------
function findTrackEnd(track) {
  const list = state.clips.filter((c) => c.track === track);
  return list.length ? Math.max(...list.map((c) => c.start + c.duration)) : 0;
}

function defaultClipProps(overrides) {
  return {
    id: uid(), mediaId: null, track: "V1", kind: "video", name: "Clip",
    start: 0, duration: 4.0, inPoint: 0, maxDuration: 60, speed: 1.0,
    volume: 1.0, muted: false, fadeIn: 0, fadeOut: 0, rotation: 0,
    ignoreRotation: false, loudnorm: false,
    fitMode: "contain", layoutMode: "full", opacity: 1.0,
    zoomStart: 1.0, zoomEnd: 1.05,
    brightness: 0, contrast: 1.0, saturation: 1.0, warmth: 0, vignette: 0,
    transitionIn: "none", transitionDur: 0.4,
    maskShape: "none", maskX: 50, maskY: 50, maskW: 60, maskH: 60,
    maskFeather: 15, maskAngle: 0, maskInvert: false,
    text: "", fontSize: 54, textColor: "#ffffff", bgAlpha: 0,
    scrollText: false, textAlignSide: "center",
    volumeKeyframes: [],
    ...overrides,
  };
}

function addMediaToTimeline(m, track) {
  if (state.trackState[track]?.locked) return showToast(`轨道 ${track} 已锁定`);
  pushUndo();
  const start = track === "V2" ? state.playhead : findTrackEnd(track);
  const dur = m.kind === "image" ? 4.0 : Math.min(m.duration || 5.0, m.kind === "audio" ? m.duration : 10.0);
  const clip = defaultClipProps({
    mediaId: m.id, track, kind: m.kind, name: m.name,
    start: round3(start), duration: round3(Math.max(0.5, dur)),
    maxDuration: m.kind === "image" ? 60 : (m.duration || 10),
    volume: m.kind === "audio" ? 0.9 : 1.0,
    fadeIn: m.kind === "image" ? 0.3 : 0.0,
    fadeOut: m.kind === "image" ? 0.3 : 0.0,
    fitMode: m.height > m.width ? "blur" : "contain",
    layoutMode: track === "V2" ? "pip_br" : "full",
  });
  state.clips.push(clip);
  state.selectedIds = new Set([clip.id]);
  if (m.bpm && m.beats?.length) {
    state.bpm = m.bpm; state.beats = m.beats;
    $("#bpmBadge").classList.remove("hidden");
    $("#bpmText").textContent = `${m.bpm} BPM`;
  }
  renderAll();
  showToast(`已添加到 ${track}: ${m.name}`);
}

function addTextPreset(presetType) {
  pushUndo();
  const start = round3(state.playhead);
  const cfg = {
    title:    { name: "黑屏章节卡", text: "01 / 从零开始", dur: 3.0, size: 56, bg: 1.0, scroll: false, side: "center" },
    subtitle: { name: "电影字幕",   text: "那些起飞的瞬间。", dur: 3.5, size: 44, bg: 0.0, scroll: false, side: "center" },
    scroll:   { name: "右屏长滚字", text: "七月中旬，\n我们搬进了实验室。\n\n这一路并不完美，\n但足够真实。\n\n明年，飞得更高一点。", dur: 12.0, size: 36, bg: 0.0, scroll: true, side: "right_half" },
    endcard:  { name: "片尾落版",   text: "复旦大学 · 航空航天系\nCUADC × CADC · 2026", dur: 4.0, size: 46, bg: 1.0, scroll: false, side: "center" },
  }[presetType];
  const clip = defaultClipProps({
    track: "T1", kind: "text", name: cfg.name, start, duration: cfg.dur,
    volume: 0, muted: true, fadeIn: 0.4, fadeOut: 0.4,
    text: cfg.text, fontSize: cfg.size, bgAlpha: cfg.bg,
    scrollText: cfg.scroll, textAlignSide: cfg.side,
  });
  state.clips.push(clip);
  state.selectedIds = new Set([clip.id]);
  renderAll();
  showToast(`已添加到 T1: ${cfg.name}`);
}

function splitSelectedClip() {
  const c = primarySelected();
  if (!c) return showToast("请先选中要分割的片段");
  if (state.trackState[c.track]?.locked) return showToast(`轨道 ${c.track} 已锁定`);
  const t = state.playhead;
  if (t <= c.start + 0.1 || t >= c.start + c.duration - 0.1) return showToast("请把红线播放头移到选中片段中间再分割");
  pushUndo();
  const leftDur = round3(t - c.start);
  const rightDur = round3(c.duration - leftDur);
  const rightClip = { ...JSON.parse(JSON.stringify(c)), id: uid(), start: round3(t), duration: rightDur, inPoint: round3(c.inPoint + leftDur * c.speed) };
  c.duration = leftDur;
  state.clips.push(rightClip);
  state.selectedIds = new Set([rightClip.id]);
  renderAll();
  showToast("已分割片段");
}

function duplicateSelectedClip() {
  const c = primarySelected();
  if (!c) return showToast("请先选中片段");
  pushUndo();
  const copy = { ...JSON.parse(JSON.stringify(c)), id: uid(), start: round3(c.start + c.duration) };
  state.clips.push(copy);
  state.selectedIds = new Set([copy.id]);
  renderAll();
}

function deleteSelectedClips() {
  if (!state.selectedIds.size) return;
  const toDel = state.clips.filter((c) => state.selectedIds.has(c.id) && !state.trackState[c.track]?.locked);
  if (!toDel.length) return showToast("所选片段所在轨道已锁定");
  pushUndo();
  // Ripple edit on V1: close gap automatically!
  if (state.ripple) {
    const v1Del = toDel.filter((c) => c.track === "V1").sort((a, b) => b.start - a.start);
    for (const dc of v1Del) {
      for (const other of state.clips) {
        if (other.track === "V1" && !state.selectedIds.has(other.id) && other.start >= dc.start + dc.duration - 0.02) {
          other.start = round3(Math.max(0, other.start - dc.duration));
        }
      }
    }
  }
  state.clips = state.clips.filter((c) => !toDel.some((d) => d.id === c.id));
  state.selectedIds.clear();
  renderAll();
  showToast(state.ripple ? "已波纹删除（后续镜头已自动前移补齐）" : "已删除选中片段");
}

function autoAlignV1ToBeats() {
  runAiPrompt("按BPM踩点");
}

// ---------- Timeline Render & Drag / Multi-Select / Ripple ----------
function renderRuler() {
  const totalSec = Math.max(60, getTimelineDuration() + 20);
  const widthPx = Math.ceil(totalSec * state.pxPerSec);
  $("#timelineContent").style.width = widthPx + "px";
  const ruler = $("#rulerCanvas");
  ruler.width = widthPx; ruler.height = 26;
  const rctx = ruler.getContext("2d");
  rctx.fillStyle = "#13151d";
  rctx.fillRect(0, 0, widthPx, 26);
  const stepSec = state.pxPerSec >= 90 ? 1 : state.pxPerSec >= 45 ? 2 : 5;
  rctx.strokeStyle = "#33394d"; rctx.fillStyle = "#8f96aa"; rctx.font = "10px Consolas, monospace";
  for (let s = 0; s <= totalSec; s += stepSec) {
    const x = Math.round(s * state.pxPerSec) + 0.5;
    rctx.beginPath(); rctx.moveTo(x, 12); rctx.lineTo(x, 26); rctx.stroke();
    rctx.fillText(fmtTime(s).slice(0, 5), x + 4, 10);
  }
}

function renderBeats() {
  const ov = $("#beatOverlay");
  ov.innerHTML = "";
  if (!state.beats.length) return;
  const frag = document.createDocumentFragment();
  state.beats.forEach((b, idx) => {
    const div = document.createElement("div");
    div.className = "beat-line" + (idx % 4 === 0 ? " bar" : "");
    div.style.left = (b * state.pxPerSec) + "px";
    frag.appendChild(div);
  });
  ov.appendChild(frag);
}

function drawWaveformAndEnvelope(cvs, peaks, clip, color) {
  const w = Math.max(40, cvs.clientWidth || 120);
  const h = 22;
  cvs.width = w; cvs.height = h;
  const c = cvs.getContext("2d");
  c.clearRect(0, 0, w, h);
  if (peaks && peaks.length) {
    c.fillStyle = color;
    const bars = Math.min(peaks.length, Math.max(12, Math.floor(w / 3)));
    const bw = w / bars;
    for (let i = 0; i < bars; i++) {
      const p = peaks[Math.floor((i / bars) * peaks.length)] || 0.2;
      const bh = Math.max(2, p * (h - 2));
      c.fillRect(i * bw, h - bh, Math.max(1, bw - 1), bh);
    }
  }
  // Draw volume keyframe envelope line
  if (clip.volumeKeyframes && clip.volumeKeyframes.length) {
    const kfs = [...clip.volumeKeyframes].sort((a, b) => a.t - b.t);
    c.strokeStyle = "#fde047";
    c.lineWidth = 1.6;
    c.beginPath();
    kfs.forEach((kf, i) => {
      const x = (kf.t / Math.max(0.01, clip.duration)) * w;
      const y = h - Math.min(1, kf.v / 1.5) * (h - 3) - 1;
      if (i === 0) c.moveTo(x, y); else c.lineTo(x, y);
    });
    c.stroke();
    c.fillStyle = "#fde047";
    kfs.forEach((kf) => {
      const x = (kf.t / Math.max(0.01, clip.duration)) * w;
      const y = h - Math.min(1, kf.v / 1.5) * (h - 3) - 1;
      c.fillRect(x - 2, y - 2, 4, 4);
    });
  }
}

function renderClips() {
  $$(".track-lane").forEach((l) => (l.innerHTML = ""));
  for (const c of state.clips) {
    const lane = $(`.track-lane[data-track="${c.track}"]`);
    if (!lane) continue;
    const el = document.createElement("div");
    el.className = `clip track-${c.track}` + (state.selectedIds.has(c.id) ? " selected" : "");
    el.style.left = (c.start * state.pxPerSec) + "px";
    el.style.width = Math.max(16, c.duration * state.pxPerSec) + "px";

    const m = state.media.get(c.mediaId);
    const flags = [];
    if (c.speed !== 1.0) flags.push(`${c.speed.toFixed(1)}×`);
    if (c.transitionIn && c.transitionIn !== "none") flags.push("✨");
    if (c.layoutMode && c.layoutMode !== "full") flags.push("◧");
    if (!flags.length) flags.push(`${c.duration.toFixed(1)}s`);

    const hasWave = (m && m.peaks && m.peaks.length) || (c.volumeKeyframes && c.volumeKeyframes.length);
    el.innerHTML = `
      ${m && m.thumb ? `<div class="clip-thumb-bg" style="background-image:url('${m.thumb}')"></div>` : ""}
      <div class="clip-header">
        <span class="clip-title">${c.kind === "text" ? "T " + (c.text || c.name) : c.name}</span>
        <span class="clip-badge">${flags.join(" ")}</span>
      </div>
      ${hasWave ? `<canvas class="clip-wave"></canvas>` : ""}
      <div class="trim-handle left" data-edge="left"></div>
      <div class="trim-handle right" data-edge="right"></div>
    `;
    el.addEventListener("mousedown", (e) => onClipMouseDown(e, c));
    lane.appendChild(el);

    const wCvs = el.querySelector(".clip-wave");
    if (wCvs) {
      const col = c.track === "A1" ? "rgba(52,211,153,0.72)" : c.track === "A2" ? "rgba(251,191,36,0.72)" : "rgba(186,230,253,0.5)";
      drawWaveformAndEnvelope(wCvs, m?.peaks, c, col);
    }
  }
  $("#selCountBadge").textContent = state.selectedIds.size > 1 ? `已多选 ${state.selectedIds.size} 个片段` : "Shift+点击可多选";
}

function snapTime(t, ignoreIds) {
  if (!state.snap) return Math.max(0, round3(t));
  const thresh = 10 / state.pxPerSec;
  const points = [0, state.playhead];
  for (const c of state.clips) {
    if (ignoreIds.has(c.id)) continue;
    points.push(c.start, c.start + c.duration);
  }
  for (const b of state.beats) points.push(b);
  let best = t, bestDist = thresh;
  for (const p of points) {
    const d = Math.abs(p - t);
    if (d < bestDist) { bestDist = d; best = p; }
  }
  return Math.max(0, round3(best));
}

function onClipMouseDown(e, clip) {
  e.stopPropagation();
  if (state.trackState[clip.track]?.locked) return showToast(`轨道 ${clip.track} 已锁定`);

  if (e.shiftKey) {
    if (state.selectedIds.has(clip.id)) state.selectedIds.delete(clip.id);
    else state.selectedIds.add(clip.id);
  } else if (!state.selectedIds.has(clip.id)) {
    state.selectedIds = new Set([clip.id]);
  }
  renderClips();
  renderInspector();

  const edge = e.target.dataset.edge;
  const startX = e.clientX;
  const origSnapshot = new Map(state.clips.map((c) => [c.id, { start: c.start, dur: c.duration, inP: c.inPoint }]));
  let moved = false;
  state.isDragging = true;

  function onMove(ev) {
    const dx = ev.clientX - startX;
    if (!moved && Math.abs(dx) > 3) { pushUndo(); moved = true; }
    if (!moved) return;
    const dt = dx / state.pxPerSec;
    const orig = origSnapshot.get(clip.id);

    if (edge === "left") {
      let newStart = snapTime(orig.start + dt, new Set([clip.id]));
      newStart = Math.max(0, Math.min(orig.start + orig.dur - 0.15, newStart));
      const delta = newStart - orig.start;
      if (orig.inP + delta * clip.speed >= 0) {
        clip.start = round3(newStart);
        clip.inPoint = round3(orig.inP + delta * clip.speed);
        clip.duration = round3(orig.dur - delta);
      }
    } else if (edge === "right") {
      let newEnd = snapTime(orig.start + orig.dur + dt, new Set([clip.id]));
      let newDur = Math.max(0.15, newEnd - orig.start);
      if (clip.kind !== "image" && clip.kind !== "text") {
        newDur = Math.min(newDur, Math.max(0.15, (clip.maxDuration - clip.inPoint) / clip.speed));
      }
      const deltaDur = newDur - orig.dur;
      clip.duration = round3(newDur);
      // Ripple push following V1 clips to prevent overlap!
      if (state.ripple && clip.track === "V1") {
        for (const other of state.clips) {
          const o = origSnapshot.get(other.id);
          if (other.track === "V1" && other.id !== clip.id && o.start >= orig.start + orig.dur - 0.02) {
            other.start = round3(Math.max(0, o.start + deltaDur));
          }
        }
      }
    } else {
      // Multi-clip move!
      const anchorNew = snapTime(orig.start + dt, state.selectedIds);
      const shift = anchorNew - orig.start;
      for (const id of state.selectedIds) {
        const sc = state.clips.find((x) => x.id === id);
        const o = origSnapshot.get(id);
        if (sc && o && !state.trackState[sc.track]?.locked) {
          sc.start = round3(Math.max(0, o.start + shift));
        }
      }
    }
    renderClips();
    renderInspector();
    renderFrameAt(state.playhead);
  }

  function onUp() {
    state.isDragging = false;
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    renderRuler();
    updateTimecode();
    if (moved) pushLiveWorkspace();
  }
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

function updatePlayheadUI() {
  $("#playhead").style.left = (state.playhead * state.pxPerSec) + "px";
  updateTimecode();
}
function updateTimecode() {
  $("#tcCurrent").textContent = fmtTime(state.playhead);
  $("#tcTotal").textContent = fmtTime(getTimelineDuration());
}
function renderAll(skipLivePush = false) {
  renderRuler();
  renderBeats();
  renderClips();
  renderInspector();
  updatePlayheadUI();
  renderFrameAt(state.playhead);
  $("#emptyHint").classList.toggle("hidden", state.clips.length > 0);
  if (!skipLivePush) pushLiveWorkspace();
}

let _livePushTimer = null;
function pushLiveWorkspace() {
  clearTimeout(_livePushTimer);
  _livePushTimer = setTimeout(async () => {
    try {
      const res = await fetch("/api/workspace/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectName: $("#projectName").value.trim() || "未命名剪辑工程",
          clips: state.clips,
          bpm: state.bpm,
          beats: state.beats,
          playhead: state.playhead,
          updatedBy: "ui",
        }),
      });
      const d = await res.json();
      if (d.rev) state.liveRev = d.rev;
    } catch {}
  }, 220);
}

async function pollLiveWorkspace(isInitial = false) {
  if (state.isDragging) return;
  try {
    const res = await fetch(`/api/workspace/state?since_rev=${isInitial ? 0 : state.liveRev}`);
    const d = await res.json();
    if (d.unchanged) return;
    if (d.rev && d.rev !== state.liveRev) {
      const fromExternal = !isInitial && d.updatedBy && d.updatedBy !== "ui";
      if (fromExternal) pushUndo();
      state.liveRev = d.rev;
      if (d.projectName) $("#projectName").value = d.projectName;
      state.clips = d.clips || [];
      state.bpm = d.bpm ?? null;
      state.beats = d.beats || [];
      if (state.bpm) {
        $("#bpmBadge").classList.remove("hidden");
        $("#bpmText").textContent = `${state.bpm} BPM`;
      } else {
        $("#bpmBadge").classList.add("hidden");
      }
      renderAll(true);
      if (fromExternal) showToast(`Agent (${d.updatedBy}) 已实时同步时间线 (rev #${d.rev})`, 3200);
    }
  } catch {}
}

// ---------- Inspector ----------
function renderInspector() {
  const isChat = state.rightTab === "chat";
  const empty = $("#inspectorEmpty");
  const body = $("#inspectorBody");
  const pill = $("#inspTrackBadge");
  $("#rightChatView").classList.toggle("hidden", !isChat);
  if (isChat) {
    empty.classList.add("hidden"); body.classList.add("hidden"); pill.classList.add("hidden");
    return;
  }
  const c = primarySelected();
  if (!c) {
    empty.classList.remove("hidden"); body.classList.add("hidden"); pill.classList.add("hidden");
    $("#activeClipBadge").textContent = "未选中片段";
    return;
  }
  empty.classList.add("hidden"); body.classList.remove("hidden"); pill.classList.remove("hidden");
  pill.textContent = c.track;
  const colMap = { V1: "var(--v1)", V2: "var(--v2)", T1: "var(--t1)", A1: "var(--a1)", A2: "var(--a2)" };
  pill.style.background = colMap[c.track] || "var(--v1)";
  $("#activeClipBadge").textContent = c.name;

  $("#inspName").value = c.name;
  $("#inspStart").value = c.start;
  $("#inspIn").value = c.inPoint;
  $("#inspDur").value = c.duration;

  const isVisual = c.kind === "video" || c.kind === "image";
  const isAudio = c.kind === "audio" || c.kind === "video";
  const isText = c.kind === "text";
  $("#secVisual").classList.toggle("hidden", !isVisual);
  $("#secMask").classList.toggle("hidden", !isVisual);
  $("#secColor").classList.toggle("hidden", !isVisual);
  $("#secKenBurns").classList.toggle("hidden", c.kind !== "image");
  $("#secAudio").classList.toggle("hidden", !isAudio);
  $("#secText").classList.toggle("hidden", !isText);

  $("#inspLayout").value = c.layoutMode || "full";
  $("#inspSpeed").value = c.speed; $("#valSpeed").textContent = c.speed.toFixed(2) + "×";
  $("#inspFit").value = c.fitMode;
  $$("#rotGroup .seg-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.rot) === c.rotation));
  $("#inspIgnoreRot").checked = !!c.ignoreRotation;
  $("#inspZoom0").value = c.zoomStart; $("#inspZoom1").value = c.zoomEnd;

  const mShape = c.maskShape || "none";
  $$("#maskShapeGroup .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.mask === mShape));
  $("#maskParams").classList.toggle("hidden", mShape === "none");
  $("#inspMaskX").value = c.maskX ?? 50; $("#valMaskX").textContent = Math.round(c.maskX ?? 50) + "%";
  $("#inspMaskY").value = c.maskY ?? 50; $("#valMaskY").textContent = Math.round(c.maskY ?? 50) + "%";
  $("#inspMaskW").value = c.maskW ?? 60; $("#valMaskW").textContent = Math.round(c.maskW ?? 60) + "%";
  $("#inspMaskH").value = c.maskH ?? 60; $("#valMaskH").textContent = Math.round(c.maskH ?? 60) + "%";
  $("#inspMaskFeather").value = c.maskFeather ?? 15; $("#valMaskFeather").textContent = Math.round(c.maskFeather ?? 15) + "%";
  $("#inspMaskAngle").value = c.maskAngle ?? 0; $("#valMaskAngle").textContent = Math.round(c.maskAngle ?? 0) + "°";
  $("#inspMaskInvert").checked = !!c.maskInvert;

  $("#inspBri").value = c.brightness || 0; $("#valBri").textContent = (c.brightness || 0).toFixed(2);
  $("#inspCon").value = c.contrast ?? 1; $("#valCon").textContent = (c.contrast ?? 1).toFixed(2);
  $("#inspSat").value = c.saturation ?? 1; $("#valSat").textContent = (c.saturation ?? 1).toFixed(2);
  $("#inspWarm").value = c.warmth || 0; $("#valWarm").textContent = (c.warmth || 0).toFixed(2);
  $("#inspVig").value = c.vignette || 0; $("#valVig").textContent = Math.round((c.vignette || 0) * 100) + "%";

  $("#inspTransIn").value = c.transitionIn || "none";
  $("#inspTransDur").value = c.transitionDur ?? 0.4;
  $("#inspFadeIn").value = c.fadeIn || 0;
  $("#inspFadeOut").value = c.fadeOut || 0;

  $("#inspVol").value = c.volume; $("#valVol").textContent = Math.round(c.volume * 100) + "%";
  $("#inspMuted").checked = !!c.muted;
  $("#inspLoudnorm").checked = !!c.loudnorm;
  const kfs = c.volumeKeyframes || [];
  $("#kfListInfo").textContent = kfs.length ? `已设 ${kfs.length} 个音量关键帧` : "暂无音量关键帧";

  $("#inspText").value = c.text || "";
  $("#inspFontSize").value = c.fontSize || 54;
  $("#inspTextColor").value = c.textColor || "#ffffff";
  $("#inspBgAlpha").value = c.bgAlpha ?? 0; $("#valBgAlpha").textContent = Math.round((c.bgAlpha ?? 0) * 100) + "%";
  $("#inspScrollText").checked = !!c.scrollText;
  $("#inspTextSide").value = c.textAlignSide || "center";
}

function bindInspectorInputs() {
  const upd = (fn) => {
    const c = primarySelected();
    if (!c) return;
    fn(c);
    renderClips();
    renderFrameAt(state.playhead);
    updateTimecode();
  };
  $("#inspName").oninput = (e) => upd((c) => (c.name = e.target.value));
  $("#inspStart").onchange = (e) => upd((c) => (c.start = Math.max(0, round3(Number(e.target.value) || 0))));
  $("#inspIn").onchange = (e) => upd((c) => (c.inPoint = Math.max(0, round3(Number(e.target.value) || 0))));
  $("#inspDur").onchange = (e) => upd((c) => (c.duration = Math.max(0.1, round3(Number(e.target.value) || 0.5))));
  $("#inspLayout").onchange = (e) => upd((c) => (c.layoutMode = e.target.value));
  $("#inspSpeed").oninput = (e) => upd((c) => { c.speed = Number(e.target.value); $("#valSpeed").textContent = c.speed.toFixed(2) + "×"; });
  $("#inspFit").onchange = (e) => upd((c) => (c.fitMode = e.target.value));
  $$("#rotGroup .seg-btn").forEach((btn) => {
    btn.onclick = () => upd((c) => { c.rotation = Number(btn.dataset.rot); $$("#rotGroup .seg-btn").forEach((b) => b.classList.toggle("active", b === btn)); });
  });
  $("#inspZoom0").onchange = (e) => upd((c) => (c.zoomStart = Number(e.target.value) || 1));
  $("#inspZoom1").onchange = (e) => upd((c) => (c.zoomEnd = Number(e.target.value) || 1.05));

  // Mask controls
  $$("#maskShapeGroup .seg-btn").forEach((btn) => {
    btn.onclick = () => upd((c) => {
      c.maskShape = btn.dataset.mask;
      $$("#maskShapeGroup .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      $("#maskParams").classList.toggle("hidden", c.maskShape === "none");
    });
  });
  $("#inspMaskX").oninput = (e) => upd((c) => { c.maskX = Number(e.target.value); $("#valMaskX").textContent = c.maskX + "%"; });
  $("#inspMaskY").oninput = (e) => upd((c) => { c.maskY = Number(e.target.value); $("#valMaskY").textContent = c.maskY + "%"; });
  $("#inspMaskW").oninput = (e) => upd((c) => { c.maskW = Number(e.target.value); $("#valMaskW").textContent = c.maskW + "%"; });
  $("#inspMaskH").oninput = (e) => upd((c) => { c.maskH = Number(e.target.value); $("#valMaskH").textContent = c.maskH + "%"; });
  $("#inspMaskFeather").oninput = (e) => upd((c) => { c.maskFeather = Number(e.target.value); $("#valMaskFeather").textContent = c.maskFeather + "%"; });
  $("#inspMaskAngle").oninput = (e) => upd((c) => { c.maskAngle = Number(e.target.value); $("#valMaskAngle").textContent = c.maskAngle + "°"; });
  $("#inspMaskInvert").onchange = (e) => upd((c) => (c.maskInvert = e.target.checked));

  // Color LUT presets
  $$(".lut-btn").forEach((b) => {
    b.onclick = () => upd((c) => {
      const p = {
        reset:  { brightness: 0, contrast: 1.0, saturation: 1.0, warmth: 0, vignette: 0 },
        sunset: { brightness: 0.02, contrast: 1.12, saturation: 1.18, warmth: 0.35, vignette: 0.35 },
        cool:   { brightness: 0, contrast: 1.08, saturation: 0.85, warmth: -0.3, vignette: 0.25 },
        bw:     { brightness: 0, contrast: 1.25, saturation: 0.0, warmth: 0, vignette: 0.45 },
      }[b.dataset.lut];
      Object.assign(c, p);
      renderInspector();
    });
  });
  $("#inspBri").oninput = (e) => upd((c) => { c.brightness = Number(e.target.value); $("#valBri").textContent = c.brightness.toFixed(2); });
  $("#inspCon").oninput = (e) => upd((c) => { c.contrast = Number(e.target.value); $("#valCon").textContent = c.contrast.toFixed(2); });
  $("#inspSat").oninput = (e) => upd((c) => { c.saturation = Number(e.target.value); $("#valSat").textContent = c.saturation.toFixed(2); });
  $("#inspWarm").oninput = (e) => upd((c) => { c.warmth = Number(e.target.value); $("#valWarm").textContent = c.warmth.toFixed(2); });
  $("#inspVig").oninput = (e) => upd((c) => { c.vignette = Number(e.target.value); $("#valVig").textContent = Math.round(c.vignette * 100) + "%"; });

  $("#inspTransIn").onchange = (e) => upd((c) => (c.transitionIn = e.target.value));
  $("#inspTransDur").onchange = (e) => upd((c) => (c.transitionDur = Math.max(0.1, Number(e.target.value) || 0.4)));
  $("#inspFadeIn").onchange = (e) => upd((c) => (c.fadeIn = Math.max(0, Number(e.target.value) || 0)));
  $("#inspFadeOut").onchange = (e) => upd((c) => (c.fadeOut = Math.max(0, Number(e.target.value) || 0)));
  $("#inspVol").oninput = (e) => upd((c) => { c.volume = Number(e.target.value); $("#valVol").textContent = Math.round(c.volume * 100) + "%"; });
  $("#inspMuted").onchange = (e) => upd((c) => (c.muted = e.target.checked));
  $("#inspIgnoreRot").onchange = (e) => upd((c) => (c.ignoreRotation = e.target.checked));
  $("#inspLoudnorm").onchange = (e) => upd((c) => (c.loudnorm = e.target.checked));
  $("#btnTrimSilence").onclick = async () => {
    const c = primarySelected();
    if (!c || !c.mediaId) return;
    showToast("正在检测头尾静音...");
    const res = await fetch(`/api/trim-silence/${c.mediaId}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ inPoint: c.inPoint, duration: c.duration * c.speed }),
    });
    const d = await res.json();
    pushUndo();
    c.inPoint = d.inPoint;
    c.duration = round3(d.duration / c.speed);
    renderAll();
    showToast(`已裁去开头 ${d.trimmedLead}s、结尾 ${d.trimmedTrail}s 静音`);
  };
  $("#btnSyncAllTextStyle").onclick = () => {
    const c = primarySelected();
    if (!c || c.track !== "T1") return;
    pushUndo();
    let cnt = 0;
    for (const other of state.clips) {
      if (other.track === "T1") {
        other.fontSize = c.fontSize;
        other.textColor = c.textColor;
        cnt++;
      }
    }
    renderAll();
    showToast(`已将字号 (${c.fontSize}px) 与颜色同步至全部 ${cnt} 条 T1 字幕`);
  };

  $("#btnAddVolKf").onclick = () => upd((c) => {
    const relT = round3(Math.max(0, Math.min(c.duration, state.playhead - c.start)));
    c.volumeKeyframes = (c.volumeKeyframes || []).filter((k) => Math.abs(k.t - relT) > 0.08);
    c.volumeKeyframes.push({ t: relT, v: c.volume });
    c.volumeKeyframes.sort((a, b) => a.t - b.t);
    renderInspector();
    showToast(`已在 +${relT}s 添加音量关键帧 (${Math.round(c.volume * 100)}%)`);
  });
  $("#btnClearVolKf").onclick = () => upd((c) => { c.volumeKeyframes = []; renderInspector(); });

  $("#inspText").oninput = (e) => upd((c) => (c.text = e.target.value));
  $("#inspFontSize").onchange = (e) => upd((c) => (c.fontSize = Number(e.target.value) || 54));
  $("#inspTextColor").oninput = (e) => upd((c) => (c.textColor = e.target.value));
  $("#inspBgAlpha").oninput = (e) => upd((c) => { c.bgAlpha = Number(e.target.value); $("#valBgAlpha").textContent = Math.round(c.bgAlpha * 100) + "%"; });
  $("#inspScrollText").onchange = (e) => upd((c) => (c.scrollText = e.target.checked));
  $("#inspTextSide").onchange = (e) => upd((c) => (c.textAlignSide = e.target.value));
}

// ---------- Real-Time Compositor (Proxy + V2 + Color + Transitions + Scroll) ----------
function getOrCreateVideo(clip) {
  let v = videoCache.get(clip.id);
  if (!v) {
    v = document.createElement("video");
    v.src = `/api/stream/${clip.mediaId}?proxy=1`;
    v.preload = "auto";
    v.crossOrigin = "anonymous";
    v.playsInline = true;
    v.onloadeddata = () => renderFrameAt(state.playhead);
    v.onseeked = () => renderFrameAt(state.playhead);
    videoCache.set(clip.id, v);
  }
  return v;
}
function getOrCreateImage(mediaId) {
  let im = imageCache.get(mediaId);
  if (!im) {
    im = new Image();
    im.src = `/api/stream/${mediaId}`;
    im.onload = () => renderFrameAt(state.playhead);
    imageCache.set(mediaId, im);
  }
  return im;
}
function getOrCreateAudio(clip) {
  let a = audioCache.get(clip.id);
  if (!a) {
    a = document.createElement("audio");
    a.src = `/api/stream/${clip.mediaId}`;
    a.preload = "auto";
    audioCache.set(clip.id, a);
  }
  return a;
}

function getLayoutBox(mode, cw, ch) {
  if (mode === "left_half")  return { x: cw * 0.03, y: ch * 0.11, w: cw * 0.56, h: ch * 0.78 };
  if (mode === "right_half") return { x: cw * 0.41, y: ch * 0.11, w: cw * 0.56, h: ch * 0.78 };
  if (mode === "pip_br")     return { x: cw * 0.62, y: ch * 0.61, w: cw * 0.34, h: ch * 0.34 };
  if (mode === "pip_tr")     return { x: cw * 0.62, y: ch * 0.05, w: cw * 0.34, h: ch * 0.34 };
  return { x: 0, y: 0, w: cw, h: ch };
}

function buildCanvasColorFilter(c) {
  const bri = 1 + (c.brightness || 0);
  const con = c.contrast ?? 1;
  const sat = c.saturation ?? 1;
  const warm = c.warmth || 0;
  let f = `brightness(${bri.toFixed(2)}) contrast(${con.toFixed(2)}) saturate(${sat.toFixed(2)})`;
  if (warm > 0.02) f += ` sepia(${(warm * 0.35).toFixed(2)})`;
  else if (warm < -0.02) f += ` hue-rotate(${Math.round(warm * 22)}deg)`;
  return f;
}

const offCanvas = document.createElement("canvas");
const offCtx = offCanvas.getContext("2d");
const maskCanvas = document.createElement("canvas");
const maskCtx = maskCanvas.getContext("2d");

function drawMaskShape(mctx, c, w, h) {
  mctx.clearRect(0, 0, w, h);
  const cx = w * ((c.maskX ?? 50) / 100);
  const cy = h * ((c.maskY ?? 50) / 100);
  const mw = Math.max(4, w * ((c.maskW ?? 60) / 100));
  const mh = Math.max(4, h * ((c.maskH ?? 60) / 100));
  const featherPx = ((c.maskFeather ?? 15) / 100) * Math.min(w, h) * 0.14;

  mctx.save();
  if (featherPx > 0.5) mctx.filter = `blur(${featherPx.toFixed(1)}px)`;
  mctx.translate(cx, cy);
  if (c.maskAngle) mctx.rotate((c.maskAngle * Math.PI) / 180);
  mctx.fillStyle = "#ffffff";
  mctx.beginPath();
  if (c.maskShape === "linear") {
    mctx.rect(-w * 2, -h * 2, w * 4, h * 2);
  } else if (c.maskShape === "mirror") {
    mctx.rect(-w * 2, -mh / 2, w * 4, mh);
  } else if (c.maskShape === "circle") {
    mctx.ellipse(0, 0, mw / 2, mh / 2, 0, 0, Math.PI * 2);
  } else if (c.maskShape === "rect") {
    const r = Math.min(mw, mh) * 0.1;
    mctx.roundRect(-mw / 2, -mh / 2, mw, mh, r);
  }
  mctx.fill();
  mctx.restore();
}

function drawVisualClip(c, t, extraAlpha = 1.0) {
  const localT = t - c.start;
  let alpha = extraAlpha;
  const fIn = c.transitionIn === "fade" ? Math.max(c.fadeIn || 0, c.transitionDur || 0.4) : (c.fadeIn || 0);
  if (fIn > 0.01 && localT < fIn) alpha *= localT / fIn;
  if (c.fadeOut > 0.01 && c.duration - localT < c.fadeOut) alpha *= (c.duration - localT) / c.fadeOut;
  if (c.transitionIn === "dissolve" && localT < (c.transitionDur || 0.4)) alpha *= localT / (c.transitionDur || 0.4);
  alpha = Math.max(0, Math.min(1, alpha));

  let src = null, sw = 0, sh = 0;
  if (c.kind === "image") {
    const im = getOrCreateImage(c.mediaId);
    if (im.complete && im.naturalWidth) { src = im; sw = im.naturalWidth; sh = im.naturalHeight; }
  } else if (c.kind === "video") {
    const v = getOrCreateVideo(c);
    const targetSrcT = c.inPoint + localT * c.speed;
    if (!state.playing && Math.abs(v.currentTime - targetSrcT) > 0.08 && v.readyState >= 1) v.currentTime = targetSrcT;
    if (v.readyState >= 2 && v.videoWidth) { src = v; sw = v.videoWidth; sh = v.videoHeight; }
  }
  if (!src) return;

  const box = getLayoutBox(c.layoutMode || "full", canvas.width, canvas.height);
  const prog = localT / Math.max(0.01, c.duration);
  const hasMask = c.maskShape && c.maskShape !== "none";

  // Draw into offscreen buffer when mask is active so destination-in/out blends cleanly onto V1!
  let targetCtx = ctx;
  let drawX = box.x, drawY = box.y;
  if (hasMask) {
    const bw = Math.max(2, Math.round(box.w)), bh = Math.max(2, Math.round(box.h));
    if (offCanvas.width !== bw || offCanvas.height !== bh) { offCanvas.width = bw; offCanvas.height = bh; }
    if (maskCanvas.width !== bw || maskCanvas.height !== bh) { maskCanvas.width = bw; maskCanvas.height = bh; }
    offCtx.clearRect(0, 0, bw, bh);
    targetCtx = offCtx;
    drawX = 0; drawY = 0;
  }

  targetCtx.save();
  if (!hasMask) targetCtx.globalAlpha = alpha;
  targetCtx.beginPath();
  targetCtx.rect(drawX, drawY, box.w, box.h);
  targetCtx.clip();

  targetCtx.filter = buildCanvasColorFilter(c);
  targetCtx.translate(drawX + box.w / 2, drawY + box.h / 2);
  if (c.rotation) targetCtx.rotate((c.rotation * Math.PI) / 180);

  const rotSwap = c.rotation === 90 || c.rotation === 270;
  const effW = rotSwap ? sh : sw, effH = rotSwap ? sw : sh;
  const sContain = Math.min(box.w / effW, box.h / effH);
  const sCover = Math.max(box.w / effW, box.h / effH);
  const zoom = c.kind === "image" ? c.zoomStart + (c.zoomEnd - c.zoomStart) * prog : 1.0;

  if (c.fitMode === "blur" && (c.layoutMode || "full") === "full" && !hasMask) {
    targetCtx.save();
    targetCtx.filter = "blur(18px) brightness(0.6)";
    targetCtx.drawImage(src, (-sw * sCover * 1.06) / 2, (-sh * sCover * 1.06) / 2, sw * sCover * 1.06, sh * sCover * 1.06);
    targetCtx.restore();
    targetCtx.drawImage(src, (-sw * sContain * zoom) / 2, (-sh * sContain * zoom) / 2, sw * sContain * zoom, sh * sContain * zoom);
  } else {
    const sc = (c.fitMode === "cover" ? sCover : sContain) * zoom;
    targetCtx.drawImage(src, (-sw * sc) / 2, (-sh * sc) / 2, sw * sc, sh * sc);
  }
  targetCtx.restore();

  if (hasMask) {
    drawMaskShape(maskCtx, c, offCanvas.width, offCanvas.height);
    offCtx.save();
    offCtx.globalCompositeOperation = c.maskInvert ? "destination-out" : "destination-in";
    offCtx.drawImage(maskCanvas, 0, 0);
    offCtx.restore();
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.drawImage(offCanvas, box.x, box.y, box.w, box.h);
    ctx.restore();
  }

  // Vignette overlay
  if ((c.vignette || 0) > 0.02) {
    ctx.save();
    const cx = box.x + box.w / 2, cy = box.y + box.h / 2;
    const rad = Math.max(box.w, box.h) * 0.7;
    const g = ctx.createRadialGradient(cx, cy, rad * 0.35, cx, cy, rad);
    g.addColorStop(0, "rgba(0,0,0,0)");
    g.addColorStop(1, `rgba(0,0,0,${(c.vignette * 0.78).toFixed(2)})`);
    ctx.fillStyle = g;
    ctx.fillRect(box.x, box.y, box.w, box.h);
    ctx.restore();
  }

  // Flash-in transition overlay
  if (c.transitionIn === "flash" && localT < (c.transitionDur || 0.3)) {
    const fa = 1 - localT / (c.transitionDur || 0.3);
    ctx.save();
    ctx.fillStyle = `rgba(255,255,255,${fa.toFixed(2)})`;
    ctx.fillRect(box.x, box.y, box.w, box.h);
    ctx.restore();
  }
}

function renderFrameAt(t) {
  ctx.fillStyle = "#0e0e10";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  // V1 (with dissolve lookbehind if transitionIn === 'dissolve')
  const v1 = state.clips.find((c) => c.track === "V1" && t >= c.start && t < c.start + c.duration);
  if (v1) {
    if (v1.transitionIn === "dissolve" && t - v1.start < (v1.transitionDur || 0.4)) {
      const prev = state.clips.find((c) => c.track === "V1" && c.id !== v1.id && Math.abs(c.start + c.duration - v1.start) < 0.08);
      if (prev) drawVisualClip(prev, prev.start + prev.duration - 0.01, 1.0);
    }
    drawVisualClip(v1, t, 1.0);
  }

  // V2 overlay
  if (!state.trackState.V2.muted) {
    const v2 = state.clips.find((c) => c.track === "V2" && t >= c.start && t < c.start + c.duration);
    if (v2) drawVisualClip(v2, t, v2.opacity ?? 1.0);
  }

  // T1 text / scrolling text
  const tClips = state.clips.filter((c) => c.track === "T1" && t >= c.start && t < c.start + c.duration);
  for (const tc of tClips) {
    const localT = t - tc.start;
    let alpha = 1.0;
    if (tc.fadeIn > 0.01 && localT < tc.fadeIn) alpha = Math.min(alpha, localT / tc.fadeIn);
    if (tc.fadeOut > 0.01 && tc.duration - localT < tc.fadeOut) alpha = Math.min(alpha, (tc.duration - localT) / tc.fadeOut);
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
    if ((tc.bgAlpha || 0) > 0.01) {
      ctx.fillStyle = `rgba(14,14,16,${tc.bgAlpha})`;
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }
    const sz = Math.round((tc.fontSize || 54) * (canvas.width / 1920));
    ctx.font = `600 ${sz}px "Microsoft YaHei", "STSong", sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const lines = (tc.text || "").split("\n");
    const lh = sz * 1.5;
    const cx = tc.textAlignSide === "right_half" ? canvas.width * 0.79 : canvas.width / 2;
    let y0;
    if (tc.scrollText) {
      const totalH = lines.length * lh;
      const prog = localT / Math.max(0.1, tc.duration);
      y0 = canvas.height * 0.85 - prog * (totalH + canvas.height * 0.65);
    } else {
      const cy = (tc.bgAlpha >= 0.5 || tc.textAlignSide === "right_half") ? canvas.height / 2 : canvas.height * 0.82;
      y0 = cy - ((lines.length - 1) * lh) / 2;
    }
    lines.forEach((ln, i) => {
      ctx.fillStyle = "rgba(0,0,0,0.65)";
      ctx.fillText(ln, cx + 2, y0 + i * lh + 2);
      ctx.fillStyle = tc.textColor || "#ffffff";
      ctx.fillText(ln, cx, y0 + i * lh);
    });
    ctx.restore();
  }
}

function evalVolumeAt(clip, localT) {
  const kfs = clip.volumeKeyframes;
  if (!kfs || !kfs.length) return clip.volume;
  const s = [...kfs].sort((a, b) => a.t - b.t);
  if (localT <= s[0].t) return s[0].v;
  if (localT >= s[s.length - 1].t) return s[s.length - 1].v;
  for (let i = 0; i < s.length - 1; i++) {
    if (localT >= s[i].t && localT <= s[i + 1].t) {
      const r = (localT - s[i].t) / Math.max(0.001, s[i + 1].t - s[i].t);
      return s[i].v + (s[i + 1].v - s[i].v) * r;
    }
  }
  return clip.volume;
}

function syncMediaPlayback(t) {
  const activeV = new Set(), activeA = new Set();
  for (const c of state.clips) {
    const isActive = t >= c.start && t < c.start + c.duration;
    const trackMuted = state.trackState[c.track]?.muted;
    if (c.kind === "video") {
      const v = getOrCreateVideo(c);
      if (isActive && state.playing) {
        activeV.add(c.id);
        const localT = t - c.start;
        const target = c.inPoint + localT * c.speed;
        v.playbackRate = Math.max(0.25, Math.min(4.0, c.speed));
        v.muted = !!(c.muted || trackMuted);
        v.volume = Math.min(1, Math.max(0, evalVolumeAt(c, localT)));
        if (Math.abs(v.currentTime - target) > 0.25) v.currentTime = target;
        if (v.paused) v.play().catch(() => {});
      } else if (!v.paused) v.pause();
    } else if (c.kind === "audio") {
      const a = getOrCreateAudio(c);
      if (isActive && state.playing && !c.muted && !trackMuted) {
        activeA.add(c.id);
        const localT = t - c.start;
        const target = c.inPoint + localT * c.speed;
        a.playbackRate = Math.max(0.5, Math.min(2.0, c.speed));
        a.volume = Math.min(1, Math.max(0, evalVolumeAt(c, localT)));
        if (Math.abs(a.currentTime - target) > 0.25) a.currentTime = target;
        if (a.paused) a.play().catch(() => {});
      } else if (!a.paused) a.pause();
    }
  }
  for (const [id, v] of videoCache) if (!activeV.has(id) && !v.paused) v.pause();
  for (const [id, a] of audioCache) if (!activeA.has(id) && !a.paused) a.pause();
}

function togglePlay() {
  const total = getTimelineDuration();
  if (!total) return showToast("时间线上还没有片段");
  const playSvg = `<polygon points="7 5 19 12 7 19 7 5"/>`;
  const pauseSvg = `<rect x="6" y="5" width="4" height="14"/><rect x="14" y="5" width="4" height="14"/>`;
  if (state.playing) {
    state.playing = false;
    $("#playIcon").innerHTML = playSvg;
    $("#monitorStatus").textContent = "已暂停";
    syncMediaPlayback(state.playhead);
    cancelAnimationFrame(rafId);
  } else {
    if (state.playhead >= total - 0.05) state.playhead = 0;
    state.playing = true;
    $("#playIcon").innerHTML = pauseSvg;
    $("#monitorStatus").textContent = "播放中";
    lastFrameTs = performance.now();
    const tick = (now) => {
      if (!state.playing) return;
      state.playhead += (now - lastFrameTs) / 1000;
      lastFrameTs = now;
      if (state.playhead >= total) {
        state.playhead = total;
        togglePlay();
        updatePlayheadUI();
        renderFrameAt(state.playhead);
        return;
      }
      syncMediaPlayback(state.playhead);
      updatePlayheadUI();
      renderFrameAt(state.playhead);
      rafId = requestAnimationFrame(tick);
    };
    syncMediaPlayback(state.playhead);
    rafId = requestAnimationFrame(tick);
  }
}

function seekTo(sec) {
  state.playhead = Math.max(0, round3(sec));
  updatePlayheadUI();
  syncMediaPlayback(state.playhead);
  renderFrameAt(state.playhead);
}

// ---------- Export Modal & Render ----------
async function startExport() {
  if (!state.clips.length) return showToast("请先在时间线上放入片段");
  if (state.playing) togglePlay();

  const [w, h] = $("#expRes").value.split("x").map(Number);
  const fps = Number($("#expFps").value);
  const quality = $("#expQuality").value;
  const useGpu = $("#expUseGpu").checked;

  $("#exportProgressBox").classList.remove("hidden");
  $("#btnStartExport").disabled = true;
  $("#btnDownloadExport").classList.add("hidden");
  $("#exportBar").style.width = "6%";
  $("#exportStage").textContent = "正在提交 FFmpeg 渲染任务...";
  $("#exportMeta").textContent = "";

  const res = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      projectName: $("#projectName").value.trim() || "Unseen_Export",
      width: w, height: h, fps, quality, useGpu,
      clips: state.clips,
    }),
  });
  const { jobId } = await res.json();

  const poll = setInterval(async () => {
    const r = await fetch(`/api/export/${jobId}`);
    const job = await r.json();
    $("#exportBar").style.width = (job.progress || 0) + "%";
    $("#exportStage").textContent = job.stage || "渲染中...";
    if (job.status === "done") {
      clearInterval(poll);
      $("#btnStartExport").disabled = false;
      $("#exportMeta").textContent = `时长: ${fmtTime(job.duration)} ｜ 体积: ${job.sizeMB} MB ｜ ${job.outputPath}`;
      const dl = $("#btnDownloadExport");
      dl.href = `/api/export/${jobId}/download`;
      dl.classList.remove("hidden");
      showToast("导出完成！");
    } else if (job.status === "error") {
      clearInterval(poll);
      $("#btnStartExport").disabled = false;
      $("#exportMeta").textContent = job.error || "渲染失败";
    }
  }, 500);
}

async function saveProject() {
  const name = $("#projectName").value.trim() || "未命名工程";
  await fetch("/api/projects/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, data: { projectName: name, clips: state.clips, bpm: state.bpm, beats: state.beats } }),
  });
  showToast(`工程已保存: ${name}`);
}

async function loadProjectPrompt() {
  const res = await fetch("/api/projects");
  const { projects } = await res.json();
  if (!projects.length) return showToast("暂无已保存工程");
  const pick = prompt("输入工程名：\n" + projects.map((p) => p.name).join("\n"), projects[0].name);
  if (!pick) return;
  const r = await fetch(`/api/projects/${encodeURIComponent(pick)}`);
  if (!r.ok) return showToast("工程不存在");
  const data = await r.json();
  pushUndo();
  $("#projectName").value = data.projectName || pick;
  state.clips = data.clips || [];
  state.bpm = data.bpm || null; state.beats = data.beats || [];
  if (state.bpm) { $("#bpmBadge").classList.remove("hidden"); $("#bpmText").textContent = `${state.bpm} BPM`; }
  state.selectedIds.clear();
  renderAll();
  showToast(`已打开工程: ${pick}`);
}

// ---------- Init ----------
function init() {
  bindInspectorInputs();
  loadCapabilities();
  loadMediaList();
  pollLiveWorkspace(true);

  // Live bidirectional sync with external MCP / Coding Agents (1s lightweight poll)
  setInterval(() => pollLiveWorkspace(false), 1000);

  // Periodic proxy status refresh (every 4s while any proxy is building)
  setInterval(async () => {
    const building = Array.from(state.media.values()).some((m) => m.proxyStatus === "building");
    if (building) await loadMediaList();
  }, 4000);

  $("#btnScanFolder").onclick = scanLocalFolder;
  $("#folderInput").onkeydown = (e) => { if (e.key === "Enter") scanLocalFolder(); };
  $("#fileUpload").onchange = (e) => uploadFiles(e.target.files);
  $("#transcriptSearch").oninput = renderTranscriptList;
  $("#btnToggleTree").onclick = () => {
    const box = $("#folderTreeBox");
    box.classList.toggle("collapsed");
    $("#treeChevron").textContent = box.classList.contains("collapsed") ? "▸" : "▾";
  };

  // AI Command Palette (Ctrl+K) + LLM Config
  loadAiConfigUI();
  const openAi = () => { $("#aiModal").classList.remove("hidden"); setTimeout(() => $("#aiPromptInput").focus(), 30); };
  const closeAi = () => $("#aiModal").classList.add("hidden");
  $("#btnOpenAi").onclick = openAi;
  $("#aiModal").onclick = (e) => { if (e.target.id === "aiModal") closeAi(); };
  $("#btnRunAi").onclick = () => { runAiPrompt(); closeAi(); };
  // Right Panel Dual-Tab (Inspector | AI Chat)
  $$("#rightPanelTabs .rp-tab").forEach((t) => {
    t.onclick = () => {
      $$("#rightPanelTabs .rp-tab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      state.rightTab = t.dataset.rtab;
      renderInspector();
      if (state.rightTab === "chat") setTimeout(() => $("#chatInput").focus(), 30);
    };
  });
  const sendChat = () => {
    const txt = $("#chatInput").value.trim();
    if (!txt) return;
    $("#chatInput").value = "";
    runAiPrompt(txt, true);
  };
  $("#btnChatSend").onclick = sendChat;
  $("#chatInput").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat(); }
  };
  $$(".chat-pill").forEach((p) => (p.onclick = () => runAiPrompt(p.dataset.cmd, true)));
  $("#btnChatCfg").onclick = () => {
    openAi();
    $("#aiCfgBox").classList.add("hidden");
    $("#agentConnBox").classList.remove("hidden");
    loadAgentClientsUI();
  };

  $("#btnToggleAgents").onclick = () => {
    $("#aiCfgBox").classList.add("hidden");
    $("#agentConnBox").classList.toggle("hidden");
    if (!$("#agentConnBox").classList.contains("hidden")) loadAgentClientsUI();
  };
  $("#btnToggleAiCfg").onclick = () => {
    $("#agentConnBox").classList.add("hidden");
    $("#aiCfgBox").classList.toggle("hidden");
  };
  $("#btnCopyMcpJson").onclick = () => {
    if (_latestMcpSnippet && navigator.clipboard) {
      navigator.clipboard.writeText(_latestMcpSnippet).then(() => showToast("已复制标准 MCP JSON 到剪贴板"));
    }
  };
  $("#btnSaveAiCfg").onclick = saveAiConfigUI;
  $("#btnBatchVisionTag").onclick = () => { closeAi(); runBatchVisionTag(); };
  $$(".ai-preset-btn").forEach((b) => {
    b.onclick = () => {
      $("#cfgBaseUrl").value = b.dataset.url;
      $("#cfgModel").value = b.dataset.m;
      $("#cfgVisionModel").value = b.dataset.vm;
    };
  });
  $("#aiPromptInput").onkeydown = (e) => {
    if (e.key === "Enter") { runAiPrompt(); closeAi(); }
    else if (e.key === "Escape") closeAi();
  };
  $$(".ai-chip").forEach((b) => (b.onclick = () => { runAiPrompt(b.dataset.cmd); closeAi(); }));

  // Draggable Timeline Resizer
  const resizer = $("#tlResizer");
  resizer.addEventListener("mousedown", (e) => {
    const startY = e.clientY;
    const startH = $("#timelinePanel").offsetHeight;
    const onM = (ev) => {
      const nh = Math.max(180, Math.min(window.innerHeight * 0.62, startH - (ev.clientY - startY)));
      $("#timelinePanel").style.height = nh + "px";
    };
    const onU = () => { window.removeEventListener("mousemove", onM); window.removeEventListener("mouseup", onU); };
    window.addEventListener("mousemove", onM);
    window.addEventListener("mouseup", onU);
  });

  // Ctrl+Wheel timeline zoom (prevent browser page zoom!)
  $("#timelineScroll").addEventListener("wheel", (e) => {
    if (e.ctrlKey) {
      e.preventDefault();
      state.pxPerSec = Math.max(20, Math.min(200, state.pxPerSec + (e.deltaY < 0 ? 10 : -10)));
      $("#zoomSlider").value = state.pxPerSec;
      $("#zoomVal").textContent = state.pxPerSec + " px/s";
      renderRuler(); renderBeats(); renderClips(); updatePlayheadUI();
    }
  }, { passive: false });

  $("#aspectSelect").onchange = (e) => {
    state.aspect = e.target.value;
    if (state.aspect === "9:16") { canvas.width = 405; canvas.height = 720; $("#expRes").value = "1080x1920"; }
    else { canvas.width = 960; canvas.height = 540; $("#expRes").value = "1920x1080"; }
    renderFrameAt(state.playhead);
  };

  $$("#mediaTabs .seg-tab").forEach((t) => {
    t.onclick = () => {
      $$("#mediaTabs .seg-tab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      state.filter = t.dataset.filter;
      renderMediaPool();
    };
  });
  $$(".preset-card").forEach((c) => (c.onclick = () => addTextPreset(c.dataset.preset)));

  // Track mute/lock buttons
  $$(".track-header").forEach((hdr) => {
    const tr = hdr.dataset.track;
    hdr.querySelectorAll(".th-act").forEach((btn) => {
      btn.onclick = () => {
        const act = btn.dataset.act;
        if (act === "lock") {
          state.trackState[tr].locked = !state.trackState[tr].locked;
          btn.classList.toggle("on", state.trackState[tr].locked);
          hdr.classList.toggle("locked", state.trackState[tr].locked);
        } else if (act === "mute") {
          state.trackState[tr].muted = !state.trackState[tr].muted;
          btn.classList.toggle("on", state.trackState[tr].muted);
          hdr.classList.toggle("muted", state.trackState[tr].muted);
          syncMediaPlayback(state.playhead);
          renderFrameAt(state.playhead);
        }
      };
    });
  });

  $("#btnPlay").onclick = togglePlay;
  $("#btnJumpStart").onclick = () => seekTo(0);
  $("#btnJumpEnd").onclick = () => seekTo(getTimelineDuration());
  $("#btnStepBack").onclick = () => seekTo(state.playhead - 1 / 24);
  $("#btnStepFwd").onclick = () => seekTo(state.playhead + 1 / 24);

  $("#toolSplit").onclick = splitSelectedClip;
  $("#toolDup").onclick = duplicateSelectedClip;
  $("#toolDelete").onclick = deleteSelectedClips;
  $("#toolAutoBeat").onclick = autoAlignV1ToBeats;
  $("#toolSnap").onclick = () => {
    state.snap = !state.snap;
    $("#toolSnap").classList.toggle("active", state.snap);
  };
  $("#toolRipple").onclick = () => {
    state.ripple = !state.ripple;
    $("#toolRipple").classList.toggle("active", state.ripple);
  };
  $("#zoomSlider").oninput = (e) => {
    state.pxPerSec = Number(e.target.value);
    $("#zoomVal").textContent = state.pxPerSec + " px/s";
    renderRuler(); renderBeats(); renderClips(); updatePlayheadUI();
  };

  const scrubAt = (e) => {
    const rect = $("#timelineContent").getBoundingClientRect();
    seekTo(Math.max(0, e.clientX - rect.left) / state.pxPerSec);
  };
  $("#rulerCanvas").addEventListener("mousedown", (e) => {
    scrubAt(e);
    const onM = (ev) => scrubAt(ev);
    const onU = () => { window.removeEventListener("mousemove", onM); window.removeEventListener("mouseup", onU); };
    window.addEventListener("mousemove", onM);
    window.addEventListener("mouseup", onU);
  });

  $("#btnUndo").onclick = undo;
  $("#btnRedo").onclick = redo;
  $("#btnSaveProj").onclick = saveProject;
  $("#btnLoadProj").onclick = loadProjectPrompt;
  $("#btnOpenExport").onclick = () => { $("#exportModal").classList.remove("hidden"); $("#exportProgressBox").classList.add("hidden"); $("#btnDownloadExport").classList.add("hidden"); };
  $("#btnStartExport").onclick = startExport;
  $("#btnCloseExport").onclick = () => $("#exportModal").classList.add("hidden");
  $("#btnClearBeats").onclick = () => { state.bpm = null; state.beats = []; $("#bpmBadge").classList.add("hidden"); renderBeats(); };
  $("#btnShortcuts").onclick = () => alert(
    "Unseen 快捷键：\n\n" +
    "Space : 播放 / 暂停\n← / → : 逐帧步进\nB : 播放头处分割\nDelete : 删除（波纹开时自动前移补齐）\n" +
    "Shift + 点击 : 多选多个片段一起拖动\nCtrl+D : 复制\nCtrl+Z / Ctrl+Y : 撤销 / 重做\nS : 磁吸开关 | R : 波纹开关"
  );

  window.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    if (e.code === "Space") { e.preventDefault(); togglePlay(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); seekTo(state.playhead - 1 / 24); }
    else if (e.key === "ArrowRight") { e.preventDefault(); seekTo(state.playhead + 1 / 24); }
    else if (e.key === "Home") seekTo(0);
    else if (e.key === "End") seekTo(getTimelineDuration());
    else if (e.key.toLowerCase() === "b") splitSelectedClip();
    else if (e.key.toLowerCase() === "s" && !e.ctrlKey) $("#toolSnap").click();
    else if (e.key.toLowerCase() === "r" && !e.ctrlKey) $("#toolRipple").click();
    else if (e.key === "Delete" || e.key === "Backspace") deleteSelectedClips();
    else if (e.ctrlKey && e.key.toLowerCase() === "k") { e.preventDefault(); $("#btnOpenAi").click(); }
    else if (e.ctrlKey && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
    else if (e.ctrlKey && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); }
    else if (e.ctrlKey && e.key.toLowerCase() === "d") { e.preventDefault(); duplicateSelectedClip(); }
  });

  renderAll();
}

init();
